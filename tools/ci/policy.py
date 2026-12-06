"""Plan the required and advisory jobs for the current Actions revision."""

import json
import os
from pathlib import Path
import subprocess
import sys

_BROWSER_SUITES = (
    "application", "research-history", "research-execution",
    "research-substituted-live", "research-benchmark-lifecycle",
)
_PYTHON_SHARDS = {"general": 6, "rsi": 7}
_REQUIRED_JOBS = ("python", "python_types", "web_build", "browser_e2e", "docker_smoke")
_EDITORIAL = {
    "presentation/judge-folio/DIRECTION.md", "presentation/judge-folio/PANEL_REVIEW.md",
    "presentation/judge-folio/README.md", "presentation/product-demo/README.md",
    "presentation/product-demo/STORYBOARD.md",
    "research/poster/CAPTIONS.md", "research/poster/COVERAGE.md",
    "research/poster/PATTERN_MAPPING.md", "research/poster/README.md",
    "research/poster/REVIEW.md", "research/poster/SCREENSHOTS.md",
}
_APP_BACKEND = {
    "private_client_graph/api/auth.py",
    "private_client_graph/api/matter_proposals.py",
    "private_client_graph/api/proposal_upload.py",
    "private_client_graph/application/matter_confirmation.py",
    "private_client_graph/application/matter_proposals.py",
    "private_client_graph/application/matters.py",
    "private_client_graph/application/pdf_acquisition.py",
    "private_client_graph/application/proposal_sources.py",
}
_APP_WEB_PREFIXES = (
    "web/src/features/matter-proposals/", "web/src/features/matters/",
)
_SCIENCE_PREFIXES = (
    "benchmark_v1/", "benchmark_v3/", "private_client_graph/rsi/", "tests/rsi/",
)


def plan(event: str, mode: str, paths: list[str] | None) -> dict:
    """Unknown paths and all non-PR events require the full matrix."""
    if event != "pull_request" or mode != "fast":
        return _full_plan("Full verification for this event or policy mode")
    if not paths:
        return _full_plan("A complete, nonempty PR diff could not be verified")

    components = {_component(path) for path in paths}
    if components == {"editorial"}:
        return _selection("Allowlisted presentation prose only", (), (), (), docker=False)
    if components <= {"app-web", "app-backend"}:
        return _selection(
            "Practitioner application paths and related browser security checks",
            ("general",), ("application-security",), ("application-other",),
            docker="app-backend" in components,
        )
    if components == {"science"}:
        required = ("research-substituted-live", "research-benchmark-lifecycle")
        return _selection(
            "Benchmark or RSI paths require both Python suites, research admission and lifecycle",
            ("general", "rsi"), required,
            tuple(suite for suite in _BROWSER_SUITES if suite not in required),
            docker=True,
        )
    return _full_plan("Shared, mixed or unclassified paths require full verification")


def gate_failures(expected: dict, results: dict) -> list[str]:
    """Only explicit success satisfies a selected check."""
    if set(expected) != set(_REQUIRED_JOBS) or any(type(value) is not bool for value in expected.values()):
        return ["Invalid or incomplete required-job plan"]
    if results.get("plan", {}).get("result") != "success":
        return ["CI planning did not succeed"]
    failures = []
    for job, selected in expected.items():
        status = "success" if selected else "skipped"
        actual = results.get(job, {}).get("result", "missing")
        if actual != status:
            failures.append(f"{job}: expected {status}, received {actual}")
    return failures


def _component(path: str) -> str:
    if path in _EDITORIAL:
        return "editorial"
    if path in _APP_BACKEND:
        return "app-backend"
    candidate = Path(path)
    if {"fixture", "fixtures", "schema", "schemas", "config", "configuration"}.intersection(candidate.parts):
        return "unknown"
    if ".config." in candidate.name or candidate.stem in {"config", "configuration", "schema"}:
        return "unknown"
    if path.startswith(_APP_WEB_PREFIXES) and candidate.suffix in {".ts", ".tsx", ".css"}:
        return "app-web"
    if path.startswith(_SCIENCE_PREFIXES) and candidate.suffix == ".py":
        return "science"
    return "unknown"


def _full_plan(reason: str) -> dict:
    return _selection(reason, tuple(_PYTHON_SHARDS), _BROWSER_SUITES, (), docker=True)


def _selection(reason: str, python: tuple[str, ...], browser: tuple[str, ...],
               advisory: tuple[str, ...], *, docker: bool) -> dict:
    include = [
        {"suite": suite, "shard": shard, "total": _PYTHON_SHARDS[suite]}
        for suite in python for shard in range(_PYTHON_SHARDS[suite])
    ]
    return {
        "reason": reason,
        "python_matrix": {"include": include},
        "blocking_browser": browser,
        "advisory_browser": advisory,
        "required": {
            "python": bool(python),
            "python_types": bool(python),
            "web_build": bool(browser or advisory),
            "browser_e2e": bool(browser),
            "docker_smoke": docker,
        },
    }


def _changed_paths(base: str, revision: str) -> list[str] | None:
    try:
        head, parent = subprocess.check_output(
            ["git", "rev-parse", "HEAD", "HEAD^1"], text=True,
        ).splitlines()
        if (head, parent) != (revision, base):
            return None
        diff = subprocess.check_output(
            ["git", "diff", "--name-only", "--no-renames", "-z", parent, head, "--"],
        )
        if diff and not diff.endswith(b"\0"):
            return None
        return diff.decode("utf-8").split("\0")[:-1]
    except (subprocess.CalledProcessError, ValueError):
        return None


def _write_plan() -> None:
    mode = Path(__file__).with_name("mode").read_text().strip()
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    paths = None
    if event == "pull_request" and mode == "fast":
        paths = _changed_paths(os.environ.get("BASE_SHA", ""), os.environ.get("GITHUB_SHA", ""))
    selection = plan(event, mode, paths)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        for key in ("python_matrix", "blocking_browser", "advisory_browser", "required"):
            print(f"{key}={json.dumps(selection[key], separators=(',', ':'))}", file=output)
    required = [job for job, selected in selection["required"].items() if selected]
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print("## CI selection\n", file=summary)
        print(selection["reason"] + ".\n", file=summary)
        print(f"- Blocking jobs · {', '.join(required) or 'classification only'}", file=summary)
        print(f"- Blocking Python shards · {len(selection['python_matrix']['include'])}", file=summary)
        print(f"- Blocking browser suites · {', '.join(selection['blocking_browser']) or 'none'}", file=summary)
        print(f"- Advisory browser suites · {', '.join(selection['advisory_browser']) or 'none'}", file=summary)


if __name__ == "__main__":
    if sys.argv[1:] == ["verify"]:
        failures = gate_failures(json.loads(os.environ["EXPECTED"]), json.loads(os.environ["RESULTS"]))
        if failures:
            sys.exit("\n".join(failures))
    elif sys.argv[1:] == ["verify-shards"]:
        from tools.ci.verify_shards import verify_reports

        matrix = json.loads(os.environ["PYTHON_MATRIX"])["include"]
        suites = {row["suite"]: _PYTHON_SHARDS[row["suite"]] for row in matrix}
        if not suites:
            sys.exit("Missing suite selection for the required Python shard check")
        verify_reports(Path("ci-shards"), suites)
    elif sys.argv[1:] == ["plan"]:
        _write_plan()
    else:
        sys.exit("Use plan, verify or verify-shards")
