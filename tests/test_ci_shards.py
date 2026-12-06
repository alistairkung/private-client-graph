import json
import subprocess
import sys

import pytest

from tools.ci.pytest_shard import assign_shards


def test_duration_balancing_preserves_every_item_and_shard_order():
    node_ids = ["slow", "a", "b", "c", "d"]
    durations = {"slow": 4, "a": 2, "b": 2, "obsolete": 100}

    assert assign_shards(node_ids, durations, 2, 1) == [
        ["slow", "c"],
        ["a", "b", "d"],
    ]


@pytest.mark.parametrize("nodes,count", [(["a", "a"], 2), (["a"], 2), (["a"], 0)])
def test_invalid_partitions_fail(nodes, count):
    with pytest.raises(ValueError):
        assign_shards(nodes, {}, count, 1)


def test_pytest_shard_uses_complete_parametrized_collection(tmp_path):
    test_file = tmp_path / "test_sample.py"
    test_file.write_text(
        'import pytest\n@pytest.mark.parametrize("value", range(6))\n'
        'def test_value(value):\n    assert value >= 0\n'
    )
    command = [sys.executable, "-m", "pytest", "-p", "tools.ci.pytest_shard", str(test_file)]
    selected = []
    for index in range(2):
        report = tmp_path / f"shard-{index}.json"
        result = subprocess.run(
            [*command, f"--ci-shard=general:{index}:2", f"--ci-collection={report}"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        data = json.loads(report.read_text())
        assert len(data["collected"]) == 6
        selected.extend(data["selected"])

    assert sorted(selected) == sorted(data["collected"])


def test_gate_rejects_missing_or_disagreeing_collections(tmp_path):
    from tools.ci.verify_shards import verify_reports

    reports = {
        0: {"collected": ["a", "b"], "selected": ["a"]},
        1: {"collected": ["a", "b"], "selected": ["b"]},
    }
    for index, report in reports.items():
        (tmp_path / f"general-{index}.json").write_text(json.dumps(report))
    verify_reports(tmp_path, {"general": 2})

    path = tmp_path / "general-1.json"
    path.write_text(json.dumps({"collected": ["a", "c"], "selected": ["c"]}))
    with pytest.raises(ValueError, match="different collections"):
        verify_reports(tmp_path, {"general": 2})

    path.write_text(json.dumps({"collected": ["a", "b"], "selected": ["a"]}))
    with pytest.raises(ValueError, match="exactly once"):
        verify_reports(tmp_path, {"general": 2})

    path.unlink()
    with pytest.raises(ValueError, match="Missing or unexpected"):
        verify_reports(tmp_path, {"general": 2})
