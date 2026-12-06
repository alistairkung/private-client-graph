"""Project the retained authoring cohorts and verified RSI replays into public poster data."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from math import isclose
from pathlib import Path

from other_populations import benchmark_v5
from quantitative_studies import authoring
from sources import Sources, select

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
R2 = "r2_emit_all_evidence"
R4 = "r4_revert_r2_prompt_and_delivery_guard"
PRIMARY = "evidence_adjusted_f1"
METRICS = (PRIMARY, "graph_f1", "proof_completion")


def authoring_projection(sources):
    studies, retained, _, _ = benchmark_v5(sources)
    attempts = authoring({"qualification": retained}, sources)
    commissioned = sum(study["commissioned"] for study in studies)
    admitted = [case for case in attempts if case["admitted"]]
    counts = [commissioned, sum(case["generated_frozen_case"] for case in attempts),
              sum(case["reached_review_panel"] for case in attempts), len(admitted)]
    if len(attempts) != commissioned or counts != sorted(counts, reverse=True):
        raise ValueError("Authoring milestones disagree with the registered Case roster.")
    return {
        "cohorts": len(studies),
        "milestones": counts,
        "admitted_formal_targets": sorted(case["formal_proofs"] for case in admitted),
    }


def scored_round(round_result, baseline):
    comparison = round_result["comparison"]
    left, right = comparison["left"], comparison["right"]
    ids = [case["case_id"] for case in baseline["cases"]]
    for report in (left, right):
        if (report["snapshot"] != baseline["snapshot"]
                or [case["case_id"] for case in report["cases"]] != ids):
            raise ValueError("RSI comparisons must use the same fixed roster.")
    if any(left[metric] != baseline[metric] for metric in METRICS):
        raise ValueError("RSI comparator changed.")
    deltas = {metric: comparison["deltas"][metric] for metric in METRICS}
    if any(not isclose(deltas[metric], right[metric] - left[metric], abs_tol=1e-12) for metric in METRICS):
        raise ValueError("RSI score arithmetic differs from the retained reports.")
    bounds = round_result["bounds"]
    if not bounds["lower"] <= deltas[PRIMARY] <= bounds["upper"]:
        raise ValueError("RSI score delta lies outside the recorded paired bounds.")
    return {
        "deltas": deltas, "evidence_adjusted_f1_bounds": bounds,
        "candidate_evidence_adjusted_f1": right[PRIMARY],
        "available_graphs": sum(case["outcome"] == "scored" for case in right["cases"]),
        "hypothesis_disposition": round_result["hypothesis_disposition"],
        "failed_guardrails": sorted(key for key, state in round_result["guardrails"].items() if state == "fail"),
    }


def rsi_projection(sources):
    r2_path = select(sources.runs / "rsi-coding-recovery", "*/live-study-replay-confirmation.json")
    blocked_path = select(sources.runs / "rsi-research-progress-continuation", "*/live-study-replay-confirmation.json")
    stopped_path = select(sources.runs / "rsi-confirmed-follow-on", "*/authorized-experiment/live-study-report-evidence.json")
    recovery = sources.runs / "rsi-confirmed-follow-on/recovery-120m"
    r4_path = select(recovery, "*/live-study-verified.json")
    r2, blocked, stopped, r4 = (sources.read(path) for path in (r2_path, blocked_path, stopped_path, r4_path))
    baseline = r2["fixed_baseline"]
    for side in ("left", "right"):
        expected = r4["rounds"][R4]["comparison"][side]
        if sources.read(recovery / "study" / expected["run_id"] / "v5-report.json") != expected:
            raise ValueError("Replay differs from a retained follow-on arm.")
    if any(round_result.get("comparison") for round_result in blocked["rounds"].values()):
        raise ValueError("A previously blocked proposal now has paired evidence.")
    if len(blocked["rounds"]) != 3 or any(replay["promotions"] for replay in (blocked, r2, r4)):
        raise ValueError("RSI trajectory or incumbent decision has changed.")
    if stopped["comparison"] is not None or stopped["implementation"] is not None:
        raise ValueError("Review the stopped grant before joining its retry to the trajectory.")
    r4_round = r4["rounds"][R4]
    return {
        "conditions": len(baseline["cases"]),
        "incumbent_evidence_adjusted_f1": baseline[PRIMARY],
        "incumbent_graph_f1": baseline["graph_f1"],
        "incumbent_available_graphs": sum(case["outcome"] == "scored" for case in baseline["cases"]),
        "blocked": len(blocked["rounds"]),
        "r2": scored_round(r2["rounds"][R2], baseline),
        "r4": scored_round(r4_round, baseline) | {"primary_metric_verdict": r4_round["primary_metric_verdict"]},
        "promotions": len(r4["promotions"]),
        "replays": {sources.label(path): sources.digests[sources.label(path)] for path in (blocked_path, r2_path, r4_path)},
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=REPO / "runs")
    args = parser.parse_args()
    sources = Sources(args.runs)
    cohorts = authoring_projection(sources)
    research = rsi_projection(sources)
    custody_digest = sha256(json.dumps(sources.digests, sort_keys=True).encode()).hexdigest()
    print(json.dumps({"authoring": cohorts, "rsi": research, "custody_digest": custody_digest}, indent=2))


if __name__ == "__main__":
    main()
