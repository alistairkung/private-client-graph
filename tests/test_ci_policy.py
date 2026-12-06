from pathlib import Path
import subprocess

import pytest
import yaml

from tools.ci.policy import _changed_paths, gate_failures, plan


_POSTER = "research/poster/CAPTIONS.md"
_APP = "web/src/features/matters/MatterPage.tsx"
_RSI = "private_client_graph/rsi/contracts.py"


@pytest.mark.parametrize(("event", "mode", "paths"), [
    ("push", "fast", [_POSTER]),
    ("merge_group", "fast", [_POSTER]),
    ("workflow_dispatch", "fast", [_POSTER]),
    ("pull_request", "full", [_POSTER]),
    ("pull_request", "unknown", [_POSTER]),
    ("pull_request", "fast", None),
    ("pull_request", "fast", []),
    ("pull_request", "fast", [_APP, _RSI]),
    ("pull_request", "fast", [_APP, _POSTER]),
    ("pull_request", "fast", [_RSI, _POSTER]),
    ("pull_request", "fast", ["uv.lock", _POSTER]),
    ("pull_request", "fast", ["web/src/features/review/GraphDrawing.tsx"]),
    ("pull_request", "fast", ["research/poster/assembly/final/scientific-verification.json"]),
    ("pull_request", "fast", [".github/workflows/tests.yml"]),
    ("pull_request", "fast", ["private_client_graph/api/discovery.py"]),
    ("pull_request", "fast", ["web/src/features/matters/package-lock.json"]),
    ("pull_request", "fast", ["private_client_graph/rsi/schema.json"]),
    ("pull_request", "fast", ["benchmark_v3/fixtures/ground_truth.py"]),
    ("unsupported_event", "fast", [_POSTER]),
])
def test_unclassified_and_full_verification_require_every_job(event, mode, paths):
    selection = plan(event, mode, paths)

    assert all(selection["required"].values())
    assert len(selection["blocking_browser"]) == 5
    assert len(selection["python_matrix"]["include"]) == 13
    assert selection["advisory_browser"] == ()


def test_editorial_plan_requires_only_classification():
    selection = plan("pull_request", "fast", [_POSTER, "presentation/product-demo/STORYBOARD.md"])

    assert not any(selection["required"].values())
    assert selection["reason"] == "Allowlisted presentation prose only"


@pytest.mark.parametrize(("path", "docker"), [
    (_APP, False),
    ("private_client_graph/api/auth.py", True),
])
def test_application_keeps_security_and_general_python_required(path, docker):
    selection = plan("pull_request", "fast", [path])

    assert set(row["suite"] for row in selection["python_matrix"]["include"]) == {"general"}
    assert selection["blocking_browser"] == ("application-security",)
    assert selection["advisory_browser"] == ("application-other",)
    assert selection["required"]["docker_smoke"] is docker


def test_rsi_keeps_full_python_and_research_admission_required():
    selection = plan("pull_request", "fast", [_RSI])

    assert len(selection["python_matrix"]["include"]) == 13
    assert set(selection["blocking_browser"]) == {
        "research-substituted-live", "research-benchmark-lifecycle",
    }
    assert all(selection["required"].values())


def test_policy_detects_moves_out_of_protected_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    git("init", "-q")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "CI Test")
    old = Path(_RSI)
    old.parent.mkdir(parents=True)
    old.write_text("protected\n")
    git("add", ".")
    git("commit", "-qm", "Base")
    base = git("rev-parse", "HEAD")
    new = Path(_POSTER)
    new.parent.mkdir(parents=True)
    git("mv", str(old), str(new))
    git("commit", "-qm", "Move file")
    revision = git("rev-parse", "HEAD")

    paths = _changed_paths(base, revision)

    assert set(paths) == {_RSI, _POSTER}
    assert all(plan("pull_request", "fast", paths)["required"].values())
    assert _changed_paths(revision, revision) is None
    assert _changed_paths(base, base) is None


@pytest.mark.parametrize("result", [None, "cancelled", "skipped", "failure", "neutral"])
@pytest.mark.parametrize("job", ["python", "python_types", "web_build", "browser_e2e", "docker_smoke"])
def test_selected_job_must_explicitly_succeed(job, result):
    expected = plan("pull_request", "fast", [_RSI])["required"]
    results = {name: {"result": "success"} for name in (*expected, "plan")}
    if result is None:
        del results[job]
    else:
        results[job]["result"] = result

    assert gate_failures(expected, results) == [f"{job}: expected success, received {result or 'missing'}"]


def test_policy_rejects_missing_plan_and_protected_gate_failure():
    expected = plan("pull_request", "fast", [_POSTER])["required"]
    results = {name: {"result": "skipped"} for name in expected}

    assert gate_failures(expected, results) == ["CI planning did not succeed"]
    assert gate_failures({}, results) == ["Invalid or incomplete required-job plan"]


def test_advisory_failure_stays_visible_outside_required_workflow_dependencies():
    expected = plan("pull_request", "fast", [_APP])["required"]
    results = {
        name: {"result": "success" if required else "skipped"}
        for name, required in expected.items()
    }
    results.update(plan={"result": "success"}, browser_advisory={"result": "failure"})

    assert gate_failures(expected, results) == []
    workflow = yaml.safe_load(Path(".github/workflows/tests.yml").read_text())
    jobs = workflow["jobs"]
    assert set(jobs["tests"]["needs"]) == {"plan", *expected}
    assert jobs["tests"]["if"] == "always()"
    assert "continue-on-error" not in jobs["browser_advisory"]
    browser = yaml.safe_load(Path(jobs["browser_advisory"]["uses"]).read_text())
    assert "continue-on-error" not in browser["jobs"]["playwright"]
    assert all("continue-on-error" not in step for step in browser["jobs"]["playwright"]["steps"])


def test_incomplete_diff_falls_back_to_full(monkeypatch):
    answers = iter(["revision\nbase\n", b"research/poster/CAPTIONS.md\0incomplete"])
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: next(answers))

    assert _changed_paths("base", "revision") is None


def test_required_browser_subset_rejects_a_missing_security_spec(tmp_path):
    workflow = yaml.safe_load(Path(".github/workflows/browser-tests.yml").read_text())
    step = next(s for s in workflow["jobs"]["playwright"]["steps"] if s.get("name", "").endswith("journey"))
    (tmp_path / "e2e").mkdir()
    (tmp_path / "e2e/api-contract.spec.ts").touch()
    (tmp_path / "e2e/public-access.spec.ts").touch()
    runner = tmp_path / "npx"
    runner.write_text("#!/bin/sh\nexit 0\n")
    runner.chmod(0o755)
    result = subprocess.run(
        ["bash", "-e", "-c", step["run"]], cwd=tmp_path, capture_output=True, text=True,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "PLAYWRIGHT_SUITE": "application-security"},
    )

    assert result.returncode != 0
    assert "practitioner.spec.ts" in result.stderr
