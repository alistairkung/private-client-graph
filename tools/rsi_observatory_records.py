"""Read canonical RSI Evaluations and project only public research aggregates."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import re

from private_client_graph.api.observatory_contract import (
    Disposition, Implementation, PublicCampaign, PublicCommitment, PublicEvaluation, PublicRound, Review,
)
from private_client_graph.research.retained_inputs import value_digest


def public_id(namespace: str, identity: str) -> str:
    return value_digest([f"observatory:{namespace}", identity])[:16]


class CampaignRecords:
    def __init__(self, root: Path, journal: Path, now: datetime):
        self.root = root
        self.journal = journal
        self.now = now

    def read(self, path: Path) -> tuple[datetime, dict] | None:
        """Read only sealed, already-visible records in original study custody."""
        if not path.is_file() or path.resolve(strict=True) != path or not path.is_relative_to(self.root):
            return None
        at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        return (at, json.loads(path.read_bytes())) if at <= self.now else None

    def data(self, path: Path) -> dict:
        found = self.read(path)
        return found[1] if found else {}

    def settlements(self) -> list[tuple[datetime, Decimal]]:
        charges = []
        for path in self.journal.glob("settled/*.json"):
            if sealed := self.read(path):
                at, row = sealed
                charges.append((at, Decimal(row["usd"])))
        return charges

    def fixed_evaluations(self, settlements: list[tuple[datetime, Decimal]]) -> dict[str, "_Evaluation"]:
        entries = {}
        for receipt in sorted(self.journal.glob("fixed-evaluations/*/run.json")):
            run = self.data(receipt)
            architecture = receipt.parent.name
            if not run or not re.fullmatch(r"[a-f0-9]{40}", architecture):
                continue
            if entry := self._evaluation(run, architecture, settlements):
                entries[entry.run_id] = entry
        return entries

    def _evaluation(self, run: dict, architecture: str, settlements: list[tuple[datetime, Decimal]]):
        identity, publication_id = run["run_id"], run["publication"]
        if not (re.fullmatch(r"[a-f0-9]{32}", identity) and re.fullmatch(r"[a-f0-9]{64}", publication_id)):
            return None
        bundle = self.root / identity
        sealed = self.read(bundle / "v5-report.json")
        if sealed is None:
            return None
        at, report = sealed
        binding = self.data(bundle / "v5-binding.json")
        publication = self.data(self.root / "v5-rsi-graphs" / f"{publication_id}.json")
        live = publication.get("live") or {}
        if (report["run_id"] != identity or not binding or value_digest(binding) != run["plan_digest"]
                or binding["request"]["protected_rsi_graph"] != publication_id
                or report["snapshot"] != binding["request"]["snapshot"]
                or not publication or value_digest(publication) != publication_id
                or publication["snapshot"] != report["snapshot"]
                or (live and live["runtime"]["candidate"] != architecture)):
            return None
        retained = self.data(self.journal / "fixed-evaluations" / architecture / "result.json")
        if retained and retained != report:
            return None

        complete_graph = report["graph_state"] == "complete"
        public = PublicEvaluation(
            id=public_id("evaluation", identity), benchmark=public_id("v5-benchmark", report["snapshot"]),
            cases=len(report["cases"]), completed_at=at,
            graph_f1=report["graph_f1"] if complete_graph else None,
            evidence_adjusted_f1=report["evidence_adjusted_f1"] if complete_graph else None,
            proof_completion=report["proof_completion"] if complete_graph else None,
            application_usd=_application_cost(publication, report) if complete_graph else None,
            research_ledger_usd=float(sum((cost for written, cost in settlements if written <= at), Decimal(0))),
        )
        return _Evaluation(identity, architecture, live.get("round_id"), run.get("comparison"), public)

    def rounds(self, entries: dict[str, "_Evaluation"], promoted: set[str]) -> list[PublicRound]:
        results = {data["round"]: data for path in sorted(self.journal.glob("campaign/*/result.json"))
                   if (data := self.data(path)) and data.get("round")}
        by_round = {entry.round_id: entry for entry in entries.values() if entry.round_id}
        rounds = []
        for path in sorted(self.journal.glob("rounds/*/plan.json")):
            if found := self.read(path):
                rounds.append(self._round(path.parent, *found, by_round, entries, results, promoted))
        return sorted(rounds, key=lambda row: (row.committed_at, row.id))

    def _round(self, directory: Path, at: datetime, record: dict, by_round: dict[str, "_Evaluation"],
               entries: dict[str, "_Evaluation"], results: dict[str, dict], promoted: set[str]) -> PublicRound:
        plan = record["plan"]
        key = plan["round_id"]
        base_job = f"rsi-live-implementation-{key}"
        repair_job = f"rsi-live-implementation-repair-{key}"
        selected = self.data(directory / "campaign-measurement.json") or self.data(directory / "campaign-admission.json")
        review_file = "recovery-review.json" if selected.get("job") == repair_job else "initial-review.json"
        if not selected and self.data(directory / "recovery-review.json"):
            review_file = "recovery-review.json"
        review: Review = self.data(directory / review_file).get("verdict", "pending")
        result = self.data(directory / "result.json")
        treatment = self.data(directory / "treatment-run.json")
        entry = entries.get(treatment.get("run_id", "")) or by_round.get(key)
        comparator = self._comparator(directory, entry, entries) if entry else None
        comparison = result.get("comparison") or {}
        same_pair = (entry is not None and comparator is not None
                     and comparison.get("left", {}).get("run_id") == comparator.run_id
                     and comparison.get("right", {}).get("run_id") == entry.run_id
                     and comparator.public.benchmark == entry.public.benchmark)
        deltas = {metric: delta for metric, delta in comparison.get("deltas", {}).items()
                  if metric in _METRICS and delta is not None} if same_pair else {}
        disposition: Disposition | None = results.get(key, {}).get("hypothesis_disposition")
        if disposition is None and result.get("measurement_classification") != "awaiting_fidelity_review":
            disposition = result.get("hypothesis_disposition")
        attempts = [state for job in (base_job, repair_job) if (state := self._attempt(job))]
        return PublicRound(
            id=public_id("round", record["digest"]), committed_at=at,
            topic="extract_canonicalize" if key == "r1-extract-canonicalize" else None,
            hypothesis=PublicCommitment.model_validate(plan["outcome"]),
            exploratory=plan["exploratory"] or review in {"unfaithful", "uncertain"},
            attempts=attempts, review=review, disposition=disposition if disposition in _DISPOSITIONS else None,
            promotion=key in promoted, evaluation=entry.public.id if entry else None,
            comparator=comparator.public.id if comparator else None, deltas=deltas,
        )

    def _comparator(self, directory: Path, entry: "_Evaluation", entries: dict[str, "_Evaluation"]):
        if entry.comparison and re.fullmatch(r"[a-f0-9]{64}", entry.comparison):
            plan = self.data(self.root / "v5-comparisons" / f"{entry.comparison}.json")
            if plan and value_digest(plan) == entry.comparison:
                return entries.get(plan["incumbent"])
        return entries.get(self.data(directory / "baseline-run.json").get("run_id", ""))

    def _attempt(self, job: str) -> Implementation | None:
        directory = self.journal / job
        result = self.data(directory / "result.json")
        if result:
            return ("eligible_for_evaluation" if (result.get("implementation") or {}).get("disposition") == "passed"
                    else "failed")
        if self.data(directory / "seal.json"):
            return "sealed"
        return "started" if self.data(directory / "request.json") else None


@dataclass(frozen=True)
class _Evaluation:
    run_id: str
    architecture: str
    round_id: str | None
    comparison: str | None
    public: PublicEvaluation


_METRICS = {"graph_f1", "evidence_adjusted_f1", "proof_completion", "evidence_support", "multi_source_coverage"}
_DISPOSITIONS = {"untested", "disconfirmed", "inconclusive", "supported"}


def _application_cost(publication: dict, report: dict) -> float | None:
    if publication.get("baseline_recovery") or publication.get("retained_baseline"):
        return None
    observations = list(publication["observations"].values())
    if any(row["outcome"] != "scored" for row in observations):
        return None
    # Protected graph receipts can have model attempts without reported prices. The native
    # Evaluation's architecture total may omit that external graph execution entirely.
    if any(row.get("expenditure_usd") is None and (row["paid_calls"] or row.get("provider_attempts"))
           for row in observations):
        return None
    if publication.get("live"):
        return float(sum(Decimal(str(row.get("expenditure_usd") or 0)) for row in observations))
    return report["operations"].get("architecture_usd")


def project_campaign(records: CampaignRecords, *, grant: str, baseline: str, started: datetime,
                     settlements: list[tuple[datetime, Decimal]]) -> PublicCampaign:
    entries = records.fixed_evaluations(settlements)
    by_architecture = {entry.architecture: entry.public.id for entry in entries.values()}
    current = baseline
    promoted = set()
    for path in sorted(records.journal.glob("promotions/*.json")):
        event = records.data(path)
        if event and event["from"] == current and event["to"] in by_architecture:
            current = event["to"]
            promoted.add(event["round_id"])
    return PublicCampaign(
        id=public_id("campaign", grant), started_at=started, baseline=by_architecture.get(baseline),
        incumbent=by_architecture.get(current), rounds=records.rounds(entries, promoted),
        evaluations=sorted((entry.public for entry in entries.values()), key=lambda item: (item.completed_at, item.id)),
    )
