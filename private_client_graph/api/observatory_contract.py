"""Bounded public Observatory data. Private record identifiers and text stay on the owner host."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

EventCode = Literal[
    "baseline", "finding", "proposal", "inquiry", "inquiry_result", "revision", "clarification",
    "rfi", "rfi_resolved", "rfi_unresolved", "commitment", "coding_started", "coding_sealed",
    "admitted", "rejected", "paired", "recovery", "blocked", "untested", "disconfirmed",
    "inconclusive", "supported", "promoted", "closed",
    "request_timed_out", "request_timed_out_recovery", "request_unavailable", "request_unavailable_recovery",
    "handoff_recovering", "handoff_completed", "recovery_exhausted",
]
Count = Annotated[int, Field(ge=0, le=10_000_000)]
Dollars = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)]
Score = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Delta = Annotated[float, Field(ge=-1, le=1, allow_inf_nan=False)]
PublicId = Annotated[str, Field(pattern=r"^[a-f0-9]{16}$")]
Metric = Literal["graph_f1", "evidence_adjusted_f1", "proof_completion", "evidence_support", "multi_source_coverage"]
Review = Literal["pending", "faithful", "unfaithful", "uncertain"]
Disposition = Literal["untested", "disconfirmed", "inconclusive", "supported"]
Implementation = Literal["started", "sealed", "failed", "eligible_for_evaluation"]


class PublicRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PublicEvent(PublicRecord):
    code: EventCode
    at: AwareDatetime


class PublicResources(PublicRecord):
    elapsed_seconds: Count
    requests: Count | None = None
    remaining_requests: Count | None = None
    remaining_usd: Dollars | None = None
    ledger_usd: Dollars | None = None
    receipt_usd: Dollars | None = None


class PublicEvaluation(PublicRecord):
    id: PublicId
    benchmark: PublicId
    cases: Count
    completed_at: AwareDatetime
    graph_f1: Score | None
    evidence_adjusted_f1: Score | None
    proof_completion: Score | None
    application_usd: Dollars | None
    research_ledger_usd: Dollars


class PublicCommitment(PublicRecord):
    metric: Metric
    support_at_least: Delta
    disconfirm_at_most: Delta
    direction: Literal["increase", "decrease"] = "increase"


class PublicRound(PublicRecord):
    id: PublicId
    committed_at: AwareDatetime
    hypothesis: PublicCommitment
    topic: Literal["extract_canonicalize"] | None = None
    exploratory: bool
    attempts: list[Implementation] = Field(max_length=2)
    review: Review = "pending"
    disposition: Disposition | None = None
    promotion: bool = False
    evaluation: PublicId | None = None
    comparator: PublicId | None = None
    deltas: dict[Metric, Delta] = Field(default_factory=dict)


class PublicCampaign(PublicRecord):
    id: PublicId
    started_at: AwareDatetime
    baseline: PublicId | None = None
    incumbent: PublicId | None = None
    rounds: list[PublicRound] = Field(max_length=500)
    evaluations: list[PublicEvaluation] = Field(max_length=1000)

    @model_validator(mode="after")
    def consistent_references(self):
        evaluations = {item.id: item for item in self.evaluations}
        if len(evaluations) != len(self.evaluations) or len({row.id for row in self.rounds}) != len(self.rounds):
            raise ValueError("Duplicate Observatory identity")
        referenced = [self.baseline, self.incumbent]
        for row in self.rounds:
            referenced.extend((row.evaluation, row.comparator))
            if row.deltas:
                first, second = evaluations.get(row.comparator or ""), evaluations.get(row.evaluation or "")
                if first is None or second is None or first.benchmark != second.benchmark:
                    raise ValueError("Deltas require a compatible published pair")
        if any(identity is not None and identity not in evaluations for identity in referenced):
            raise ValueError("Unpublished Evaluation reference")
        return self


Activity = Literal["recovering_handoff", "handoff_completed", "recovery_exhausted"]


class PublicExecution(PublicRecord):
    activity: Activity | None = None
    request_in_flight: bool = False


class PublicTelemetry(PublicRecord):
    observed_at: AwareDatetime
    state: Literal["open", "closed"]
    events: list[PublicEvent] = Field(max_length=100)
    resources: PublicResources
    campaign: PublicCampaign | None = None
    execution: PublicExecution | None = None


class PublicArchiveEntry(PublicRecord):
    id: PublicId
    started_at: AwareDatetime
