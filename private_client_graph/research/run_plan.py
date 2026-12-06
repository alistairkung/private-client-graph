"""Single-configuration execution matrices, additive to historical study plans."""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from private_client_graph.extraction import ExtractorVersion
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, WorkerRole

from .agent_designs import (
    EVIDENCE_COMPLETENESS, EVIDENCE_RECOVERY, HYBRID_RECONCILIATION, PARALLEL_DISCOVERY, PARALLEL_DISCOVERY_ATTEMPT_LIMIT,
    DENSE_HYBRID_RECONCILIATION, LEXICAL_DENSE_HYBRID_RECONCILIATION, PARALLEL_DISCOVERY_REFLECTOR,
    RETRIEVED_RECONCILIATION_DESIGNS,
    AgentDesign, AgentDesignCommitment, get_agent_design, legacy_agent_design,
)
from .plan import FiniteExperimentPlan
from .case_metadata import CaseMetadata
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, EvidenceStage, EvaluationMode, flash_peak_pricing
from .dense_contracts import FrozenDenseRetrievalPlan
from .lexical_dense_contracts import FrozenLexicalDenseRetrievalPlan
from .retrieval_contracts import FrozenRetrievalPlan
from .recovery_inputs import RetainedRecoveryLineage, ordered_source_digest
from .retained_inputs import RetainedCompletenessLineage, RetainedDiscoveryLineage, RetainedInputLineage, input_digests


class ObservationSlot(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    observation_id: str
    sample_id: str
    case_id: str
    configuration: Literal['noop', 'generative_full_source']
    repetition: int
    extraction_attempt_id: str | None = None
    worker_attempt_ids: dict[WorkerRole, str] | None = Field(default=None, exclude_if=lambda value: value is None)
    reconciliation_attempt_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    completeness_selection_attempt_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    completeness_attempt_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    reflection_attempt_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


class RunPlan(FiniteExperimentPlan):
    """Freeze planned membership before execution, including extraction failures."""
    plan_version: Literal[2, 3, 4] = 4
    experiment_id: str | None = None
    run_id: str | None = None
    draft_revision: int | None = None
    max_calls: int = Field(default=0, ge=0, le=10000)
    invocation_cap: int = Field(default=0, ge=0, le=PARALLEL_DISCOVERY_ATTEMPT_LIMIT)
    repetitions: int = Field(default=1, ge=1, le=3)
    planned_slots: list[ObservationSlot] = Field(default_factory=list)
    case_metadata: dict[str, CaseMetadata] = Field(default_factory=dict)
    retained_input_lineage: RetainedInputLineage | None = None
    retained_discovery_lineage: RetainedDiscoveryLineage | None = Field(
        default=None, exclude_if=lambda value: value is None)
    retained_recovery_lineage: RetainedRecoveryLineage | None = Field(
        default=None, exclude_if=lambda value: value is None)
    retained_completeness_lineage: RetainedCompletenessLineage | None = Field(
        default=None, exclude_if=lambda value: value is None)
    retrieval: FrozenLexicalDenseRetrievalPlan | FrozenDenseRetrievalPlan | FrozenRetrievalPlan | None = Field(
        default=None, exclude_if=lambda value: value is None)
    benchmark_v4_sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$', exclude_if=lambda value: value is None)
    benchmark_v5_sha256: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$', exclude_if=lambda value: value is None)
    protected_rsi_graph: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$', exclude_if=lambda value: value is None)
    stop_on_unavailable: bool = Field(default=False, exclude_if=lambda value: not value)
    v5_evidence_calls: int = Field(default=0, ge=0, exclude_if=lambda value: value == 0)
    extractor_version: ExtractorVersion = 'v1'
    agent_design: AgentDesignCommitment | None = Field(default=None, exclude_if=lambda value: value is None)
    evaluation_mode: EvaluationMode | None = Field(default=None, exclude_if=lambda value: value is None)
    evidence_stage: EvidenceStage | None = Field(default=None, exclude_if=lambda value: value is None)
    evaluator_version: str = 'semantic_edges_v1'
    aggregate_version: Literal['observation_micro_f1_v1'] = 'observation_micro_f1_v1'

    @model_validator(mode='after')
    def validate_scope(self) -> 'RunPlan':
        if not self.inputs or len({sample.sample_id for sample in self.inputs}) != len(self.inputs):
            raise ValueError('Select distinct frozen inputs')
        if any(sample.extraction is None or sample.cohort == 'fresh' for sample in self.inputs):
            raise ValueError('Templates require repository-owned frozen inputs')
        if self.retained_input_lineage is not None and not self.benchmark_v4_sha256:
            origin = self.retained_input_lineage
            if self.input_mode != 'saved' or (self.experiment_id and origin.experiment_id != self.experiment_id):
                raise ValueError('Retained inputs must remain saved in the original Experiment')
            if set(origin.samples) != {sample.sample_id for sample in self.inputs}:
                raise ValueError('Retained lineage must cover every saved input')
            for sample in self.inputs:
                retained = origin.samples[sample.sample_id]
                if sample.cohort != 'historical' or retained.original_sample_id != sample.sample_id:
                    raise ValueError('Retained saved input identity mismatch')
                if any(getattr(retained, key) != digest for key, digest in input_digests(sample).items()):
                    raise ValueError('Retained saved input digest mismatch')
        if self.experiment_id or self.case_metadata:
            self._validate_case_metadata()
        if self.pricing is not None and self.pricing.model != (self.effective_model or self.settings.model):
            raise ValueError('Pricing must identify the effective model')
        return self

    def _validate_case_metadata(self) -> None:
        if set(self.case_metadata) != {sample.sample_id for sample in self.inputs}:
            raise ValueError('Runs require frozen case metadata for every input')
        for sample in self.inputs:
            metadata = self.case_metadata[sample.sample_id]
            if metadata.id != sample.sample_id or metadata.case_id != sample.case_id:
                raise ValueError('Frozen case metadata must match input identities')

    @model_validator(mode='after')
    def validate_finite_matrix(self) -> 'RunPlan':
        if self.plan_version != 4:
            raise ValueError('Single-configuration Runs require plan version 4')
        live = self.execution_mode == 'live'
        if live != (self.kind == 'live_experiment'):
            raise ValueError('Live execution requires an explicit live plan')
        zero_cost_diagnostic = self.evaluation_mode == 'exact_only' and self.max_calls == 0
        zero_review_matrix = (self.is_reflection or self.is_evidence_recovery or self.is_completeness
                              or self.is_retrieved_reconciliation
                              or bool(self.benchmark_v5_sha256 and self.is_hybrid_reconciliation)
                              or self.protected_rsi_graph is not None)
        if live and not zero_cost_diagnostic and (not self.task_call_cap or (
                not self.maximum_attempts and not zero_review_matrix)):
            raise ValueError('Live execution requires a paid matrix and explicit task cap')
        if not live and self.task_call_cap:
            raise ValueError('Offline plans cannot authorize paid calls')
        if bool(self.retained_discovery_lineage) != (self.is_reconciliation or self.is_reflection):
            raise ValueError('Retained review requires its own verified Parallel Discovery parent')
        if self.stop_on_unavailable and not (live and self.benchmark_v5_sha256 and self.is_reflection):
            raise ValueError('Unavailable-Condition stopping requires a live Benchmark v5 Reflector')
        if bool(self.retrieval) != self.is_retrieved_reconciliation:
            raise ValueError('A retrieved reconciliation Run requires its frozen retrieval plan')
        if self.is_dense_reconciliation != isinstance(self.retrieval, FrozenDenseRetrievalPlan):
            raise ValueError('Dense reconciliation requires its registered dense retrieval binding')
        if self.is_lexical_dense_reconciliation != isinstance(self.retrieval, FrozenLexicalDenseRetrievalPlan):
            raise ValueError('Lexical–dense reconciliation requires its registered combined retrieval binding')
        if self.is_dense_reconciliation or self.is_lexical_dense_reconciliation:
            from .semantic_evidence.judging import BENCHMARK_COMPARISON_PROMPT_SHA256

            if (self.evaluation_mode != 'semantic' or self.evidence_stage is None
                    or self.evidence_stage.derivation_version is None
                    or self.evidence_stage.prompt_sha256 != BENCHMARK_COMPARISON_PROMPT_SHA256):
                raise ValueError('Local embedding retrieval requires the unified sealed comparison judge')

        if bool(self.retained_recovery_lineage) != self.is_evidence_recovery:
            raise ValueError('Evidence Recovery requires retained Exact-Edge lineage')
        if bool(self.retained_completeness_lineage) != self.is_completeness:
            raise ValueError('Evidence Completeness requires its own verified Reflector parent')
        if self.protected_rsi_graph is not None and (
                not self.benchmark_v5_sha256 or not self.evidence_stage or not self.evidence_stage.judge_calls):
            raise ValueError('Protected RSI graphs require an independently bounded v5 Evidence stage')
        if self.benchmark_v5_sha256:
            self._validate_benchmark_v5_matrix()
        elif self.benchmark_v4_sha256:
            self._validate_benchmark_v4_matrix()
        elif self.agent_design or self.extractor_version == 'v2':
            raise ValueError('Versioned Agent Designs require Benchmark v4')
        if self.input_mode == 'fresh':
            if not self.fresh_extractions or any(sample.cohort != 'authored' for sample in self.inputs):
                raise ValueError('Fresh extraction requires authored source templates and a sample count')
        elif self.fresh_extractions:
            raise ValueError('Saved inputs cannot request fresh extractions')
        if self.execution_mode == 'replay' and (self.resolver != 'none' or self.input_mode != 'saved'):
            raise ValueError('Replay requires saved extractions and no resolution')
        if self.resolver == 'none' and self.repetitions != 1:
            raise ValueError('No resolution has one deterministic observation per input')
        if self.invocation_cap > 38 and not (self.is_parallel_discovery or self.is_evidence_recovery or self.is_completeness):
            raise ValueError('Invocation cap exceeds the existing limit of 38')
        if self.invocation_cap > self.maximum_attempts or (self.maximum_attempts and not self.invocation_cap):
            raise ValueError('Invocation bound must fit the frozen matrix')
        if self.evaluation_mode is not None:
            if (not self.benchmark_v4_sha256 or not live
                    or (self.evaluation_mode == 'semantic') != (self.evidence_stage is not None)):
                raise ValueError('Evaluation mode differs from the frozen Benchmark v4 lifecycle')
            if self.evidence_stage and self.evidence_stage.derivation_version and (
                    self.evidence_stage.reference_sha256 != self.benchmark_v4_sha256
                    or self.evidence_stage.agent_peak_pricing != flash_peak_pricing(self.pricing)):
                raise ValueError('Evaluation authority differs from the frozen graph contract')
        if self.evidence_stage:
            snapshot_stage = self.evidence_stage.reference_kind == 'snapshot'
            reference = self.benchmark_v5_sha256 if snapshot_stage else self.benchmark_v4_sha256
            if (not reference or reference != self.evidence_stage.reference_sha256 or not live
                    or self.invocation_cap != self.maximum_attempts or self.task_call_cap < self.max_calls
                    or self.v5_evidence_calls):
                raise ValueError('Unified evaluation requires a fully bounded live Run and matching reference')
        if self.v5_evidence_calls and not self.benchmark_v5_sha256:
            raise ValueError('V5 Evidence attempts require a v5 snapshot')
        judge_calls = self.evidence_stage.judge_calls if self.evidence_stage else self.v5_evidence_calls
        if self.max_calls != self.maximum_attempts + judge_calls:
            raise ValueError('The frozen call maximum must match the finite matrix')
        slots = self.observation_matrix()
        if 'planned_slots' in self.model_fields_set and self.planned_slots != slots:
            raise ValueError('Frozen observation slots do not match the selected configuration')
        self.planned_slots = slots
        return self

    def _validate_benchmark_v5_matrix(self) -> None:
        if self.benchmark_v4_sha256 or self.resolver != 'none' or self.retained_input_lineage:
            raise ValueError('Benchmark v5 requires a Source-only plan')
        if any(template.sources is None or template.truth.relationships or template.truth.entities
               for template in self.inputs):
            raise ValueError('Benchmark v5 candidate inputs must be Source-only')
        if self.protected_rsi_graph is not None:
            if (self.agent_design is not None or self.input_mode != 'saved' or self.fresh_extractions
                    or self.pricing is not None or self.effective_model is not None):
                raise ValueError('Protected RSI Evaluation uses only the committed graphs')
            return
        if self.agent_design is None:
            raise ValueError('Benchmark v5 requires a registered Source-only Agent Design')
        design = self.benchmark_design()
        if (not design.matches_commitment(self.agent_design) or self.input_mode != design.input_mode
                or self.fresh_extractions != (1 if self.input_mode == 'fresh' else 0)
                or self.extractor_version != design.extractor_version or self.effective_model is not None
                or self.settings.model != design.model or self.execution_mode not in design.execution_modes):
            raise ValueError('Benchmark v5 Run differs from its registered Agent Design')
        if self.retained_discovery_lineage is not None:
            if not (self.is_hybrid_reconciliation or (self.is_reflection and design.label.version == 2)):
                raise ValueError('Benchmark v5 supports Hybrid Reconciliation v1 and Exact-Edge Reflector v2')
            self._validate_retained_discovery_matrix(design)
        elif self.input_mode != 'fresh':
            raise ValueError('Benchmark v5 retained input requires verified Parallel Discovery lineage')
        if self.is_parallel_discovery and self.settings != design.default_settings():
            raise ValueError('Parallel Discovery requires the registered settings')

    def _validate_benchmark_v4_matrix(self) -> None:
        design = self.benchmark_design()
        if self.agent_design is not None and not design.matches_commitment(self.agent_design):
            raise ValueError('Frozen Agent Design commitment does not match its registry entry')
        if (self.extractor_version, self.resolver, self.input_mode) != (
                design.extractor_version, design.resolver, design.input_mode):
            raise ValueError('Run stages do not match the frozen Agent Design')
        if self.execution_mode not in design.execution_modes:
            raise ValueError('Execution mode is unsupported by the Agent Design')
        if self.settings.model != design.model or self.effective_model is not None:
            raise ValueError('Benchmark v4 requires the Agent Design model')
        if self.is_parallel_discovery and self.settings != design.default_settings():
            raise ValueError('Parallel Discovery requires the baseline model settings')
        if len(self.inputs) != 35 or any(sample.sources is None for sample in self.inputs):
            raise ValueError('Benchmark v4 requires all 35 Source-aware frozen inputs')
        if self.retained_completeness_lineage is not None:
            self._validate_completeness_matrix(design)
            return
        if self.retained_discovery_lineage is not None:
            self._validate_retained_discovery_matrix(design)
            return
        if self.retained_recovery_lineage is not None:
            self._validate_recovery_matrix(design)
            return
        origin = self.retained_input_lineage
        if origin is None:
            if self.input_mode != 'fresh' or self.resolver != 'none' or self.fresh_extractions != 1:
                raise ValueError('Benchmark v4 requires one Source-aware extraction per frozen input')
            return
        if (self.input_mode != 'saved' or self.resolver != 'generative' or self.repetitions != 1
                or self.execution_mode != 'live' or (self.experiment_id and self.experiment_id != origin.experiment_id)
                or self.run_id == origin.run_id):
            raise ValueError('Benchmark v4 resolution requires one verified extraction origin in this Experiment')

    def _validate_completeness_matrix(self, design: AgentDesign) -> None:
        origin = self.retained_completeness_lineage
        assert origin is not None
        if (self.retained_input_lineage is not None or (self.evidence_stage is not None and self.evaluation_mode is None)
                or self.settings != design.default_settings() or self.pricing is None
                or self.invocation_cap != self.maximum_attempts or self.task_call_cap < self.maximum_attempts
                or (self.experiment_id is not None and origin.experiment_id != self.experiment_id)
                or self.run_id == origin.run_id):
            raise ValueError('Completeness requires frozen settings, pricing and a verified parent in this Experiment')
        if set(origin.conditions) != {sample.sample_id for sample in self.inputs}:
            raise ValueError('Completeness lineage must cover every frozen Condition')
        if any(origin.conditions[sample.sample_id].source_digest != input_digests(sample)['source_digest']
               for sample in self.inputs):
            raise ValueError('Completeness lineage differs from frozen Sources')

    def _validate_retained_discovery_matrix(self, design: AgentDesign) -> None:
        origin = self.retained_discovery_lineage
        assert origin is not None
        if (self.retained_input_lineage is not None or (self.evaluation_mode is None
                and (self.evidence_stage is None) != self.is_retrieved_reconciliation)
                or self.settings != design.default_settings()
                or (self.experiment_id and self.experiment_id != origin.experiment_id)
                or self.run_id == origin.run_id):
            raise ValueError('Reconciliation requires its frozen settings and a verified parent in this Experiment')
        if set(origin.conditions) != {sample.sample_id for sample in self.inputs}:
            raise ValueError('Parallel Discovery lineage must cover every frozen Condition')
        if self.retrieval is not None:
            self._validate_retrieval_plan(origin)
        for sample in self.inputs:
            retained = origin.conditions[sample.sample_id]
            if (retained.source_digest != input_digests(sample)['source_digest']
                    or set(retained.receipt_digests) != set(WORKER_ROLES)):
                raise ValueError('Retained worker lineage differs from the frozen Sources or roles')
            if self.is_reflection:
                if (retained.parent_outcome is None
                        or (retained.parent_outcome == 'scored') != (retained.packet_digest is not None)
                        or (retained.parent_graph_digest is not None) != (retained.packet_digest is not None)
                        or (retained.request_digest is not None) != (retained.packet_digest is not None)):
                    raise ValueError('Reflection lineage requires verified parent publication and request commitments')
            elif any((retained.parent_outcome, retained.parent_graph_digest, retained.request_digest)):
                raise ValueError('Only reflection lineage binds parent graph publication')

    def _validate_retrieval_plan(self, origin: RetainedDiscoveryLineage) -> None:
        assert self.retrieval is not None
        if (not self.run_id or set(self.retrieval.conditions) != set(origin.conditions) or self.pricing is None
                or self.invocation_cap != self.maximum_attempts or self.task_call_cap < self.maximum_attempts):
            raise ValueError('Retrieved reconciliation requires a run identity, the complete roster and graph-only budget')
        binding_digest = self.retrieval.binding.digest
        for condition_id, frozen in self.retrieval.conditions.items():
            row = frozen.receipt
            lineage = origin.conditions[condition_id]
            unavailable = row.disposition == 'upstream_unavailable'
            if (row.run_id != self.run_id or row.condition_id != condition_id or row.binding_sha256 != binding_digest
                    or row.source_digest != lineage.source_digest or row.packet_digest != lineage.packet_digest
                    or unavailable != (lineage.packet_digest is None)
                    or row.admits_attempt == (unavailable or row.disposition == 'request_envelope_overflow')
                    or row.digest != frozen.receipt_sha256):
                raise ValueError('Retrieval receipt differs from its frozen Condition or disposition')

    def _validate_recovery_matrix(self, design: AgentDesign) -> None:
        origin = self.retained_recovery_lineage
        assert origin is not None
        if (self.retained_input_lineage is not None or self.settings != design.default_settings()
                or self.experiment_id != origin.experiment_id or self.run_id == origin.run_id
                or (self.execution_mode == 'live' and (self.task_call_cap < self.max_calls or self.pricing is None))):
            raise ValueError('Recovery requires its frozen settings, budget and a verified origin in this Experiment')
        if set(origin.conditions) != {sample.sample_id for sample in self.inputs}:
            raise ValueError('Reflector lineage must cover every frozen Condition')
        for sample in self.inputs:
            assert sample.sources is not None
            condition = origin.conditions[sample.sample_id]
            if condition.source_digest != ordered_source_digest(sample.sources):
                raise ValueError('Retained Reflector lineage differs from the frozen Sources')

    def benchmark_design(self) -> AgentDesign:
        if self.agent_design is not None:
            return get_agent_design(self.agent_design.id, version=self.agent_design.version)
        return legacy_agent_design(self.extractor_version, self.resolver)

    @property
    def is_parallel_discovery(self) -> bool:
        return self.agent_design is not None and self.agent_design.id == PARALLEL_DISCOVERY

    @property
    def is_reconciliation(self) -> bool:
        return self.agent_design is not None and self.benchmark_design().reconciles_retained_workers

    @property
    def is_hybrid_reconciliation(self) -> bool:
        return self.agent_design is not None and self.agent_design.id == HYBRID_RECONCILIATION

    @property
    def is_retrieved_reconciliation(self) -> bool:
        return self.agent_design is not None and self.agent_design.id in RETRIEVED_RECONCILIATION_DESIGNS

    @property
    def is_dense_reconciliation(self) -> bool:
        return self.agent_design is not None and self.agent_design.id == DENSE_HYBRID_RECONCILIATION

    @property
    def is_lexical_dense_reconciliation(self) -> bool:
        return self.agent_design is not None and self.agent_design.id == LEXICAL_DENSE_HYBRID_RECONCILIATION

    @property
    def graph_output_tokens(self) -> int:
        if self.is_evidence_recovery:
            from .provider import RECOVERY_OUTPUT_LIMIT
            return RECOVERY_OUTPUT_LIMIT
        if self.is_completeness:
            from private_client_graph.extraction.evidence_completeness import COMPLETENESS_OUTPUT_LIMIT
            return COMPLETENESS_OUTPUT_LIMIT
        return AGENT_OUTPUT_LIMIT

    @property
    def reconciliation_usd_ceiling(self) -> Decimal:
        if not self.is_retrieved_reconciliation or self.pricing is None:
            raise ValueError('Provider context spending applies to retrieved reconciliation')
        return self.pricing.maximum_context_usd(AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, self.maximum_attempts)

    @property
    def uses_final_supported_response(self) -> bool:
        return self.is_hybrid_reconciliation or self.is_retrieved_reconciliation

    @property
    def is_reflection(self) -> bool:
        return self.agent_design is not None and self.agent_design.id == PARALLEL_DISCOVERY_REFLECTOR

    @property
    def is_evidence_recovery(self) -> bool:
        return self.agent_design is not None and self.agent_design.id == EVIDENCE_RECOVERY

    @property
    def is_completeness(self) -> bool:
        return self.agent_design is not None and self.agent_design.id == EVIDENCE_COMPLETENESS

    @property
    def unified_benchmark_execution(self) -> bool:
        return (self.evaluation_mode is not None or self.evidence_stage is not None or self.is_evidence_recovery or self.is_completeness
                or self.is_retrieved_reconciliation)

    @property
    def maximum_attempts(self) -> int:
        if self.retrieval is not None:
            return self.retrieval.maximum_attempts
        if self.retained_completeness_lineage is not None:
            return self.retained_completeness_lineage.maximum_attempts
        if self.retained_recovery_lineage is not None:
            return self.retained_recovery_lineage.flag_count * 2
        if self.retained_discovery_lineage is not None:
            return self.retained_discovery_lineage.eligible_count
        extractions = len(self.inputs) * self.fresh_extractions if self.input_mode == 'fresh' else 0
        samples = extractions if self.input_mode == 'fresh' else len(self.inputs)
        workers = self.benchmark_design().workers_per_extraction if self.benchmark_v4_sha256 or self.benchmark_v5_sha256 else 1
        return extractions * workers + samples * self.resolution_repetitions

    def observation_matrix(self) -> list[ObservationSlot]:
        slots = []
        for template in self.inputs:
            eligible = (self.retained_discovery_lineage is not None
                        and self.retained_discovery_lineage.conditions[template.sample_id].packet_digest is not None)
            if self.retrieval is not None:
                eligible = self.retrieval.conditions[template.sample_id].receipt.admits_attempt
            completeness = (self.retained_completeness_lineage is not None
                            and self.retained_completeness_lineage.conditions[template.sample_id].request_digest is not None)
            if self.retained_discovery_lineage or (self.benchmark_v4_sha256 and (
                    self.retained_input_lineage or self.retained_recovery_lineage or self.retained_completeness_lineage)):
                sample_ids = [f'{template.sample_id}_fresh_01']
            elif self.input_mode == 'fresh':
                sample_ids = [f'{template.sample_id}_fresh_{index:02d}' for index in range(1, self.fresh_extractions + 1)]
            else:
                sample_ids = [template.sample_id]
            for sample_id in sample_ids:
                repetitions = range(1, self.repetitions + 1) if self.resolver == 'generative' else [0]
                for repetition in repetitions:
                    suffix = f'resolve-{repetition}' if self.resolver == 'generative' else 'noop'
                    slots.append(ObservationSlot(observation_id=f'{sample_id}-{suffix}',
                        sample_id=sample_id, case_id=template.case_id,
                        configuration='generative_full_source' if self.resolver == 'generative' else 'noop',
                        repetition=repetition,
                        extraction_attempt_id=(f'{sample_id}-extraction'
                            if self.input_mode == 'fresh' and not self.is_parallel_discovery else None),
                        worker_attempt_ids=({role: f'{sample_id}-{role}' for role in WORKER_ROLES}
                            if self.is_parallel_discovery else None),
                        reconciliation_attempt_id=(f'{sample_id}-reconciliation'
                            if self.is_reconciliation and eligible else None),
                        reflection_attempt_id=(f'{sample_id}-reflection' if self.is_reflection and eligible else None),
                        completeness_attempt_id=(f'{sample_id}-completeness' if completeness else None),
                        completeness_selection_attempt_id=(f'{sample_id}-completeness-selection'
                            if completeness and self.retained_completeness_lineage is not None
                            and self.retained_completeness_lineage.mode == 'search' else None)))
        return slots
