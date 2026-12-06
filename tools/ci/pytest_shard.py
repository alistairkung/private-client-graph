"""Select an isolated CI shard from the full pytest collection."""

import hashlib
import json
from pathlib import Path

import pytest

# Includes unreported tests and collection-independent suite overhead.
_DEFAULT_SECONDS = {"general": 0.30, "rsi": 2.50}


def assign_shards(node_ids: list[str], seconds: dict[str, float], count: int,
                  default: float) -> list[list[str]]:
    """Balance descending duration estimates, then keep collection order in each shard."""
    if count < 1 or count > len(node_ids) or len(set(node_ids)) != len(node_ids):
        raise ValueError("Expected unique tests and a valid, nonempty shard count")
    total = [0.0] * count
    owner = {}
    for node_id in sorted(node_ids, key=lambda node: (-seconds.get(node, default), node)):
        shard = min(range(count), key=lambda index: (total[index], index))
        owner[node_id] = shard
        total[shard] += seconds.get(node_id, default)
    shards: list[list[str]] = [[] for _ in total]
    for node_id in node_ids:
        shards[owner[node_id]].append(node_id)
    return shards


def pytest_addoption(parser):
    parser.addoption("--ci-shard", help="Suite, zero-based shard, total (for example general:0:6)")
    parser.addoption("--ci-collection", help="Write the complete and selected node IDs to this file")


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems(config, items):
    yield
    option = config.getoption("--ci-shard")
    report = config.getoption("--ci-collection")
    if not option and not report:
        return
    node_ids = [item.nodeid for item in items]
    selected = node_ids
    if option:
        selected = select_shard(node_ids, option)
        selected_ids = set(selected)
        config.hook.pytest_deselected(items=[item for item in items if item.nodeid not in selected_ids])
        items[:] = [item for item in items if item.nodeid in selected_ids]
        config.pluginmanager.register(ExecutionAudit(selected))
    if report:
        Path(report).write_text(json.dumps({"collected": node_ids, "selected": selected}) + "\n")
    digest = hashlib.sha256("\n".join(node_ids).encode()).hexdigest()
    print(f"\nCI collection {digest}. Selected {len(selected)}/{len(node_ids)} tests.")


def select_shard(node_ids: list[str], option: str) -> list[str]:
    try:
        suite, index, count = option.split(":")
        shard_index, shard_count = int(index), int(count)
        if not 0 <= shard_index < shard_count:
            raise ValueError("Shard index outside its matrix")
        durations = json.loads(Path(__file__).with_name("pytest-durations.json").read_text())
        return assign_shards(node_ids, durations, shard_count, _DEFAULT_SECONDS[suite])[shard_index]
    except (KeyError, ValueError) as exc:
        raise pytest.UsageError(f"Invalid CI shard {option!r}: {exc}") from exc


class ExecutionAudit:
    def __init__(self, selected: list[str]):
        self.expected = set(selected)
        self.executed: set[str] = set()

    def pytest_runtest_logreport(self, report):
        self.executed.add(report.nodeid)

    def pytest_sessionfinish(self, session, exitstatus):
        if not session.config.option.collectonly and exitstatus == 0 and self.executed != self.expected:
            print("CI shard did not execute every selected test")
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
