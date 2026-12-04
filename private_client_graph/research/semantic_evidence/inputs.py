"""Freeze approved routes and verified attachments from a completed Benchmark v4 Run."""
import json
from collections.abc import Sequence
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from benchmark_v3.replay_evidence import EvidencePair, _attached_evidence
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.models.source import Source
from private_client_graph.research.artifacts import (
    Bundle, benchmark_v4_scoring_digest, benchmark_v4_scoring_identity, checksum,
)
from private_client_graph.research.benchmark_v4 import BenchmarkWorkload
from private_client_graph.research.benchmark_v4_run import VerifiedV4Run, evaluate_retained_run
from private_client_graph.research.evidence_quality import (
    EvidenceQuality, ProofMatch, match_proof_routes, report_evidence_quality,
)
from private_client_graph.research.evidence_stage import (
    EvidenceContract, LEGACY_EVIDENCE_CONTRACT, PAIR_EVIDENCE_CONTRACT,
)
from private_client_graph.research.live_accounting import retained_run_attempts

from .judging import JudgePacket, Quotation, exact_matches, make_packet
from .source_context import Contract, QuotationOccurrence, quotation_occurrences

VERSION = LEGACY_EVIDENCE_CONTRACT
EXPECTED_TARGETS = 71
EXPECTED_MULTI_SOURCE = 30
ExactOutcome = Literal['complete', 'incomplete', 'missing_relationship', 'unavailable_graph']


class Baseline(Contract):
    exact_outcome: ExactOutcome
    best_exact_pair_coverage: float
    joint_only: bool


class Item(Contract):
    id: str = Field(pattern=r'^[a-f0-9]{64}$')
    edge: SemanticEdge
    family: str
    condition: str
    baseline: Baseline
    source_ids: dict[str, str]
    source_commitments: dict[str, Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]] = Field(
        default_factory=dict, exclude_if=lambda value: not value)
    members: tuple[Quotation, ...]
    quotations: tuple[Quotation, ...]
    alternatives: tuple[tuple[str, ...], ...]
    occurrences: dict[str, tuple[QuotationOccurrence, ...]]
    multi_source_qualification: Literal['qualified', 'single_source_alternative', 'check_incomplete'] | None = Field(
        default=None, exclude_if=lambda value: value is None)

    @property
    def packet(self) -> JudgePacket | None:
        return make_packet(self.edge, self.members, self.quotations, self.occurrences)

    @property
    def exact(self) -> dict[str, str]:
        return exact_matches(self.members, self.quotations)

    @model_validator(mode='after')
    def validate_evidence(self) -> Self:
        members = {member.id: member for member in self.members}
        if (not self.alternatives or any(not route or len(set(route)) != len(route) for route in self.alternatives)
                or {identity for route in self.alternatives for identity in route} != members.keys()):
            raise ValueError('Approved alternatives must cover the frozen required evidence members')
        for quotes in (self.members, self.quotations):
            if (len({quote.id for quote in quotes}) != len(quotes)
                    or len({(quote.source, quote.text) for quote in quotes}) != len(quotes)
                    or any(not quote.text.strip() for quote in quotes)):
                raise ValueError('Evidence IDs and Source–quotation pairs must be distinct and nonblank')
        if ({quote.source for quote in (*self.members, *self.quotations)} != self.source_ids.keys()
                or len(set(self.source_ids.values())) != len(self.source_ids)):
            raise ValueError('Quotation Source mapping must be complete and one-to-one')
        if self.source_commitments and self.source_commitments.keys() != self.source_ids.keys():
            raise ValueError('Frozen Source commitments must cover all attributed Sources')
        approved_sources = {member.source for member in self.members}
        expected_contexts = {quote.id for quote in self.quotations if quote.source in approved_sources}
        if self.occurrences.keys() != expected_contexts or any(
                not _ordered_occurrences(identity, group) for identity, group in self.occurrences.items()):
            raise ValueError('Frozen occurrences must cover the Source-matched attachments')
        exact = set(self.exact)
        coverage = max(Fraction(len(exact.intersection(route)), len(route)) for route in self.alternatives)
        multi_source = all(len({members[identity].source for identity in route}) > 1 for route in self.alternatives)
        if self.multi_source_qualification is not None:
            if self.multi_source_qualification == 'qualified' and not multi_source:
                raise ValueError('A qualified Multi-Source target cannot have a single-Source alternative')
            multi_source = self.multi_source_qualification == 'qualified'
        outcome = self.baseline.exact_outcome
        if (float(coverage) != self.baseline.best_exact_pair_coverage or self.baseline.joint_only != multi_source
                or (outcome == 'complete') != (coverage == 1)
                or bool(self.quotations) != (outcome in ('complete', 'incomplete'))):
            raise ValueError('Frozen exact matches differ from the deterministic baseline')
        return self


def _ordered_occurrences(quote_id: str, occurrences: tuple[QuotationOccurrence, ...]) -> bool:
    starts = [occurrence.start for occurrence in occurrences]
    return bool(starts) and starts == sorted(set(starts)) and all(
        occurrence.id == f'{quote_id}.{number}' for number, occurrence in enumerate(occurrences, 1))


class SnapshotPopulation(Contract):
    scoring_contract: Literal['pcg-v5-scoring-v1']
    formal_targets: int = Field(ge=0)
    multi_source_targets: int = Field(ge=0)
    expected_relationships: int = Field(ge=0)


class AssessmentInputs(Contract):
    extractor_run: str = Field(pattern=r'^[a-f0-9]{32}$')
    extractor_manifest_sha256: str
    evidence_quality: EvidenceQuality
    targets: tuple[Item, ...]
    population: SnapshotPopulation | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def dispatchable(self) -> tuple[Item, ...]:
        return tuple(sorted((item for item in self.targets if item.packet is not None), key=lambda item: item.id))


def extract_inputs(run_directory: Path, workload: BenchmarkWorkload, *,
                   version: EvidenceContract = PAIR_EVIDENCE_CONTRACT, execution_locked: bool = False) -> AssessmentInputs:
    """Verify the committed Run before freezing its qualified formal targets."""
    from private_client_graph.research.retained_graph_plan import RetainedGraphPlan

    bundle = Bundle.open(run_directory)
    if isinstance(bundle.plan, RetainedGraphPlan) and bundle.plan.evidence_stage:
        from private_client_graph.research.hybrid_benchmark_v4 import replay_evaluation
        return replay_evaluation(bundle, workload, execution_locked=execution_locked).child_evidence
    if getattr(bundle.plan, 'run_id', None) != run_directory.name:
        raise ValueError('Expected the original identified Benchmark v4 Run directory')
    attempts, authority_reasons = retained_run_attempts(bundle)
    if authority_reasons:
        raise ValueError('Retained Run attempt authority could not be verified')
    retained = evaluate_retained_run(bundle, workload, attempts=attempts, execution_locked=execution_locked)
    return verified_assessment_inputs(run_directory, workload, retained, version=version)


def verified_assessment_inputs(run_directory: Path, workload: BenchmarkWorkload, retained: VerifiedV4Run, *,
                               version: EvidenceContract = PAIR_EVIDENCE_CONTRACT) -> AssessmentInputs:
    """Apply the canonical pair input projection after graph replay and verification."""
    if retained.evaluation.summary.state != 'complete':
        raise ValueError('Semantic Evidence requires a complete Benchmark v4 Run')
    return AssessmentInputs(
        extractor_run=run_directory.name, extractor_manifest_sha256=checksum((run_directory / 'manifest.json').read_bytes()),
        evidence_quality=report_evidence_quality(retained.evaluation.qualified, workload.qualified, retained.results,
            mixed=retained.evaluation.summary).quality,
        targets=tuple(_retained_targets(workload, retained, version)),
    )


def verify_run_manifest(run_directory: Path, inputs: AssessmentInputs) -> None:
    raw = (run_directory / 'manifest.json').read_bytes()
    plan = json.loads(raw)['plan']
    identity = run_directory.name if plan.get('plan_version') == 5 and plan.get('evidence_stage') else plan.get('run_id')
    if (checksum(raw) != inputs.extractor_manifest_sha256 or inputs.extractor_run != run_directory.name
            or identity != inputs.extractor_run):
        raise ValueError('Semantic Evidence is bound to a different Benchmark v4 Run manifest')


def archived_inputs(inputs: AssessmentInputs, workload: BenchmarkWorkload) -> AssessmentInputs:
    """Add Source commitments to sealed, independently replayed historical graph inputs."""
    quality = inputs.evidence_quality
    if (quality.scope_sha256 != workload.roster.sha256
            or quality.qualified_reference_sha256 != workload.roster.definition.qualified.private_register_sha256
            or quality.scoring_sha256 != benchmark_v4_scoring_identity(benchmark_v4_scoring_digest())):
        raise ValueError('Historical assessment differs from the active frozen Benchmark v4 scoring scope')
    items = {(item.condition, item.edge): item for item in inputs.targets}
    checked = []
    for condition in workload.qualified:
        saved = condition.frozen.saved
        for proof in match_proof_routes(saved, None):
            item = items.pop((saved.condition, proof.edge), None)
            if item is None:
                raise ValueError('Historical assessment is missing a frozen formal target')
            actual = {(item.source_ids[quote.source], quote.text) for quote in item.quotations}
            proof = replace(proof, routes=tuple(
                replace(route, matched=frozenset(actual.intersection(route.required))) for route in proof.routes))
            restored = build_assessment_item(condition.family, saved.condition,
                actual if item.quotations else None, condition.frozen.sources, proof,
                has_graph=item.baseline.exact_outcome != 'unavailable_graph', include_commitments=True)
            if restored != item.model_copy(update={'source_commitments': restored.source_commitments}):
                raise ValueError('Historical target, Source occurrences or approved routes differ from custody')
            checked.append(restored)
    if items:
        raise ValueError('Historical assessment includes unexpected formal targets')
    return inputs.model_copy(update={'targets': tuple(checked)})


def _retained_targets(workload: BenchmarkWorkload, retained: VerifiedV4Run, version: EvidenceContract) -> list[Item]:
    targets = []
    for condition in workload.qualified:
        saved = condition.frozen.saved
        row = retained.evaluation.qualified.conditions[saved.condition]
        result = retained.results.get(saved.condition)
        state = result.state if result is not None else None
        if (state is not None) != (row.graph is not None):
            raise ValueError('Retained graph availability differs from the verified proof result')
        attached = _attached_evidence(state) if state is not None else {}
        for proof in match_proof_routes(saved, state):
            targets.append(build_assessment_item(condition.family, saved.condition, attached.get(proof.edge),
                           condition.frozen.sources, proof, has_graph=state is not None,
                           include_commitments=version == PAIR_EVIDENCE_CONTRACT))
    return targets


def build_assessment_item(family: str, condition: str, pairs: set[EvidencePair] | None,
                   sources: Sequence[Source], proof: ProofMatch, *, has_graph: bool,
                   include_commitments: bool = False,
                   multi_source_qualification: Literal[
                       'qualified', 'single_source_alternative', 'check_incomplete'] | None = None) -> Item:
    required = {pair for route in proof.routes for pair in route.required}
    actual = pairs if pairs is not None else set()
    source_texts = _verify_quotations(required | actual, sources)
    labels = {source: f'S{index}' for index, source in enumerate(sorted({source for source, _ in required | actual}), 1)}
    members = _quotations(required, labels, 'M')
    quotations = _quotations(actual, labels, 'Q')
    source_ids = {label: source for source, label in labels.items()}
    approved_sources = {member.source for member in members}
    member_ids = {pair: member.id for pair, member in zip(sorted(required), members, strict=True)}
    outcome: ExactOutcome
    if pairs is None:
        outcome = 'missing_relationship' if has_graph else 'unavailable_graph'
    else:
        outcome = 'complete' if proof.coverage == 1 else 'incomplete'
    return Item(
        id=checksum(json.dumps((condition, proof.edge), ensure_ascii=False, separators=(',', ':')).encode()),
        edge=proof.edge, family=family, condition=condition,
        multi_source_qualification=multi_source_qualification,
        baseline=Baseline(exact_outcome=outcome, best_exact_pair_coverage=float(proof.coverage),
                          joint_only=proof.joint_only),
        source_ids=source_ids,
        source_commitments={labels[source.id]: checksum(source.model_dump_json().encode())
                            for source in sources if source.id in labels} if include_commitments else {},
        members=members, quotations=quotations,
        occurrences={quote.id: quotation_occurrences(source_texts[source_ids[quote.source]], quote.id, quote.text)
                     for quote in quotations if quote.source in approved_sources},
        alternatives=tuple(tuple(member_ids[pair] for pair in route.required) for route in proof.routes),
    )


def _verify_quotations(pairs: set[EvidencePair], sources: Sequence[Source]) -> dict[str, str]:
    sources_by_id = {source.id: source.text for source in sources}
    if any(not text.strip() or text not in sources_by_id.get(source, '') for source, text in pairs):
        raise ValueError('An evidence quotation does not occur verbatim in its attributed Source')
    return sources_by_id


def _quotations(pairs: set[EvidencePair], labels: dict[str, str], prefix: str) -> tuple[Quotation, ...]:
    return tuple(Quotation(id=f'{prefix}{index}', source=labels[source], text=text)
                 for index, (source, text) in enumerate(sorted(pairs), 1))
