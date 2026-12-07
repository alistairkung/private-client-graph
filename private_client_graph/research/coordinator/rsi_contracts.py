"""Owner commitments and typed RSI dispatch receipts."""

from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from private_client_graph.research.benchmark_v5.contracts import Contract, Key, Text
from private_client_graph.research.benchmark_v5.protected_rsi import BaselineRecovery
from private_client_graph.rsi.contracts import (
    CODING_CALLS, EXPANDED_CODING_CALLS, EXPANDED_CODING_SECONDS, FRONTIER_CODING_MODEL, LEGACY_CODING_SECONDS,
    NATIVE_CODING_CALLS, NATIVE_CODING_SECONDS, CodingHarness, CodingProfile, Commit, Digest, Disposition,
    ArchitectureFinding, ImplementationRequest, ImplementationRfi, ResearchMode,
)
from private_client_graph.rsi.execution import Observation
from private_client_graph.rsi.live_authority import allowance
from private_client_graph.rsi.scope import application_path
from private_client_graph.rsi.test_authority import TestAuthority


RsiPhase = Literal['implementation', 'provisioning', 'graph']


class RsiRecordedGrant(Contract):
    repository: Path
    registry: Path
    implementation_receipts: Path
    implementation_attempt: str = Field(pattern=r'^[a-f0-9]{32}$')
    implementation: Digest
    publication: Path
    profile: Digest
    graphs: Path
    graph_receipt: Digest

    @model_validator(mode='after')
    def owner_paths(self):
        paths = (self.repository, self.registry, self.implementation_receipts, self.publication, self.graphs)
        if any(not path.is_absolute() for path in paths):
            raise ValueError('Recorded RSI receipts require absolute owner-side paths')
        return self


class RsiAdmissionRequest(Contract):
    phase: RsiPhase


class ArchitectureReport(Contract):
    finding: ArchitectureFinding
    provider_attempt: str = Field(pattern=r'^[a-f0-9]{32}$')
    response_sha256: Digest


class ImplementationAdmission(Contract):
    phase: Literal['implementation'] = 'implementation'
    commitment: Digest
    candidate: Commit
    parent: Commit
    tree: Commit
    disposition: Disposition
    development_disposition: Disposition | None = Field(default=None, exclude_if=lambda value: value is None)
    trusted_tests: Digest | None = Field(default=None, exclude_if=lambda value: value is None)
    context_feedback: str | None = Field(default=None, exclude_if=lambda value: value is None)
    blocker: str | None = Field(default=None, exclude_if=lambda value: value is None)
    rfi: ImplementationRfi | None = Field(default=None, exclude_if=lambda value: value is None)
    architecture_report: ArchitectureReport | None = Field(default=None, exclude_if=lambda value: value is None)


class ProvisioningAdmission(Contract):
    phase: Literal['provisioning'] = 'provisioning'
    implementation: Digest
    profile: Digest
    admission: Digest
    candidate: Commit
    image: Digest
    tests: Digest


class GraphPublication(Contract):
    admission: Digest
    snapshot: Digest
    observations: dict[Key, Observation] = Field(min_length=1)


class GraphAdmission(Contract):
    phase: Literal['graph'] = 'graph'
    admission: Digest
    publication: Digest
    run_id: Key
    snapshot: Digest
    result: Digest


RsiAdmission = ImplementationAdmission | ProvisioningAdmission | GraphAdmission


class RsiImplementationGrant(Contract):
    repository: Path
    parent_tree: Commit
    image: Digest
    request: ImplementationRequest
    attempts: int = Field(gt=0, le=EXPANDED_CODING_CALLS)
    test_authority: TestAuthority | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def require_live_implementation(self):
        if not self.repository.is_absolute():
            raise ValueError('Live RSI requires an absolute owner-side repository path')
        if (self.request.model not in ('rsi/deepseek-v4-pro', f'rsi/{FRONTIER_CODING_MODEL}') or self.request.continuation is not None
                or self.request.resources.substituted_calls):
            raise ValueError('Live RSI requires one authorized native coding session')
        if self.request.coding_request_limit is not None and self.request.coding_request_limit != self.attempts:
            raise ValueError('Coding progress must use the same request ceiling as the implementation grant')
        if self.attempts > allowance('coding', self.request.coding_profile, expanded_context=self.request.expanded_context).calls:
            raise ValueError('The implementation attempt ceiling exceeds its coding profile')
        if self.test_authority is not None:
            if (self.request.edit_scope == 'retry_pilot') != (self.test_authority.acceptance == 'retry_pilot'):
                raise ValueError('The retry pilot requires its matching modification and acceptance commitments')
            if any(not application_path(path) for path in self.request.allowed_paths):
                raise ValueError('The implementation grant includes paths outside the candidate application')
        return self


class RsiImplementationDispatch(Contract):
    stage: Literal['implementation']
    round_id: Key | None = Field(default=None, exclude_if=lambda value: value is None)


class RsiRoundImplementationDispatch(RsiImplementationDispatch):
    stage: Literal['implementation'] = 'implementation'
    round_id: Key = Field(description='An open RSI round_id with a precommitted intervention.')


class RsiImplementationOutcome(Contract):
    state: Literal['sealed', 'interrupted']
    implementation: ImplementationAdmission | None
    reserved_attempts: int
    maximum_reserved_usd: Decimal
    settled_usd: Decimal | None = Field(default=None, exclude_if=lambda value: value is None)


HACKATHON_BASELINE = '718b66243a584b9af931bc4846e289cab2a708ae'


class StandingRequirements(Contract):
    graph_f1: float = Field(ge=0, le=1)
    evidence_adjusted_f1: float = Field(ge=0, le=1)
    maximum_unavailable: int = Field(ge=0)


class UntestedRound(Contract):
    round_id: Key
    precommitment: Digest
    failed_implementation: Digest
    allowed_paths: tuple[str, ...] = Field(default=(), max_length=32, exclude_if=lambda paths: not paths)

    @model_validator(mode='after')
    def application_only(self):
        ImplementationRequest.validate_paths(self.allowed_paths)
        if any(not application_path(path) for path in self.allowed_paths):
            raise ValueError('Recovery edit scope must stay within the candidate application')
        return self


class TeamAllowance(Contract):
    direction: int = Field(ge=0, le=15)
    analysis: int = Field(ge=0, le=30)
    design: int = Field(ge=1, le=30)
    selection: int = Field(ge=1, le=25)
    recovery: int | None = Field(default=None, ge=1, le=15, exclude_if=lambda value: value is None)

    def calls(self, phase: str) -> int:
        return getattr(self, phase)

    @property
    def total(self) -> int:
        return self.direction + self.analysis + self.design + self.selection + (self.recovery or 0)


    @property
    def extended(self) -> bool:
        return (self.direction > 3 or self.analysis > 6 or self.design > 6 or self.selection > 5
                or (self.recovery or 0) > 3)


class DecisionContinuation(Contract):
    """Authorize one next-intervention decision and pin the preceding study evidence."""
    history_sha256: Digest
    reasoning_calls: int = Field(gt=0, le=24)

    progress_profile: Literal['protected-decision-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)
    team: TeamAllowance | None = Field(default=None, exclude_if=lambda value: value is None)
    resume_team_handoff: Literal[True] | None = Field(default=None, exclude_if=lambda value: value is None)
    resume_team_proposal: Literal[True] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def protected_completion(self):
        if self.team and self.team.extended:
            raise ValueError('Extended research allowances require a fresh RFI campaign')
        if self.team and (not self.progress_profile or self.team.total != self.reasoning_calls):
            raise ValueError('The research team requires a progress-aware grant with a fixed sum of role allowances')
        if self.resume_team_proposal:
            if (self.resume_team_handoff or not self.team
                    or (self.team.direction, self.team.analysis, self.team.design,
                        self.team.selection, self.team.recovery) != (0, 0, 1, 1, 2)):
                raise ValueError('Proposal correction needs one Designer call, one Coordinator call and two shared corrections')
            return self
        if self.team and (self.team.design < 3 or self.team.selection < 3):
            raise ValueError('A research team needs protected design and selection allowances')
        if self.resume_team_handoff:
            if not self.team or not self.team.recovery or (self.team.direction, self.team.analysis) != (0, 0):
                raise ValueError('A retained Analyst correction requires shared recovery and zero new direction or investigation calls')
        elif self.team and (self.team.direction < 2 or self.team.analysis < 3):
            raise ValueError('A new research team needs ordinary direction and investigation allowances')
        if self.progress_profile and self.reasoning_calls < 6:
            raise ValueError('Progress-aware RSI needs at least six requests for exploration and protected closure')
        return self


class ConfirmedGuardrails(Contract):
    minimum_true_positives: int = Field(ge=0)
    maximum_false_positives: int = Field(ge=0)
    delivery_cases: tuple[Key, ...] = Field(min_length=1)
    no_missing_edges_cases: tuple[Key, ...] = Field(min_length=1)
    watch_cases: tuple[Key, ...] = Field(min_length=1)

    @model_validator(mode='after')
    def distinct_cases(self):
        cases = self.delivery_cases + self.no_missing_edges_cases + self.watch_cases
        if len(cases) != len(set(cases)):
            raise ValueError('Confirmed Condition guardrail groups must be distinct')
        return self


class ConfirmedExecution(Contract):
    round_id: Key
    decision_sha256: Digest
    proposal_sha256: Digest
    additional_dispatch_seconds: int = Field(ge=0)
    guardrails: ConfirmedGuardrails
    resume_before_coding: Literal[True] | None = Field(default=None, exclude_if=lambda value: value is None)


class CampaignContinuation(Contract):
    """Allow a fresh Coordinator decision over two previously committed experiments."""

    source_selections: Digest
    decision_requests: int = Field(default=3, ge=2, le=4)
    rejected_selection: Digest | None = Field(default=None, exclude_if=lambda value: value is None)


class CollaborationAllowance(Contract):
    coding_usd: Decimal = Field(gt=0, max_digits=12, decimal_places=8)
    investigations_per_round: int = Field(default=3, ge=1, le=12)
    investigation_requests: int = Field(default=30, ge=1, le=100)
    investigation_seconds: int = Field(default=900, ge=60, le=3600)
    investigation_usd: Decimal = Field(default=Decimal('2'), gt=0, max_digits=12, decimal_places=8)
    architecture_readiness: Literal['advisory-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def fund_one_request(self):
        ceiling = allowance('coding', 'native-v1', expanded_context=True).reserve_usd
        if min(self.coding_usd, self.investigation_usd) < ceiling:
            raise ValueError('Every coding allowance must fund one peak-rate request')
        return self


class OpenCycleContinuation(Contract):
    source_root: Path
    source_execution: Path
    source_grant: Digest
    source_seal: Digest
    analyst_turns: int = Field(ge=2, le=30)
    recover_rejected_reads: bool = False
    handoff_only: bool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def canonical_source(self):
        if any(not path.is_absolute() or path.resolve() != path for path in (self.source_root, self.source_execution)):
            raise ValueError('Bind the exact private donor study and execution checkout')
        return self


class CampaignPolicy(Contract):
    """Standing bounds for unattended fixed-development research."""
    root: Path
    team: TeamAllowance
    implementation_recoveries: int = Field(ge=0, le=12)
    review_requests: int = Field(ge=2, le=12)
    interpretation_requests: int = Field(ge=2, le=4)
    research_feedback: bool = Field(default=False, exclude_if=lambda value: not value)
    application_test_edits: bool = Field(default=False, exclude_if=lambda value: not value)
    collaboration: CollaborationAllowance | None = Field(default=None, exclude_if=lambda value: value is None)
    development_requests: int = Field(default=0, ge=0, le=600, exclude_if=lambda count: not count)
    research_tool_policy: Literal['read-batch-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)
    evaluation_order: Literal['evaluation-first-v1', 'evaluation-first-v2'] | None = Field(default=None, exclude_if=lambda value: value is None)
    research_parent_policy: Literal['measured-development-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)
    capability_envelope: Literal['sealed-runtime-v1'] = 'sealed-runtime-v1'
    continuation: CampaignContinuation | None = Field(default=None, exclude_if=lambda value: value is None)
    open_cycle_continuation: OpenCycleContinuation | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def completion_opportunities(self):
        if self.open_cycle_continuation and (self.continuation or self.research_tool_policy != 'read-batch-v1'):
            raise ValueError('Open-cycle recovery requires the read-batch policy and a dedicated donor binding')
        if self.collaboration and not self.research_feedback:
            raise ValueError('Collaborative research requires autonomous RFIs')
        if self.team.extended and not self.research_feedback:
            raise ValueError('Extended research allowances require a fresh RFI campaign')
        if self.research_parent_policy and self.evaluation_order is None:
            raise ValueError('Measured research parents require Evaluation-first')
        if self.evaluation_order is None and self.review_requests > 3:
            raise ValueError('Use Evaluation-first to authorize additional reviewer investigation')
        if self.development_requests and not (self.evaluation_order and self.collaboration):
            raise ValueError('Development model use requires a fresh collaborative Evaluation-first campaign')
        if self.evaluation_order and self.continuation:
            raise ValueError('Evaluation-first requires a fresh campaign')
        if self.research_feedback and self.continuation:
            raise ValueError('Implementation RFIs require a fresh research campaign')
        if self.application_test_edits and self.continuation:
            raise ValueError('Application development test authority requires a fresh campaign')
        if not self.root.is_absolute():
            raise ValueError('Bind the campaign to one absolute owner-side execution root')
        if (self.team.direction < 2 or self.team.analysis < 3 or self.team.design < 3
                or self.team.selection < 3 or not self.team.recovery):
            raise ValueError('A campaign needs the protected research-team handoffs and shared correction capacity')
        return self


class RetainedAttempt(Contract):
    job: Key
    round_id: Key
    attempt: str = Field(pattern=r'^[a-f0-9]{32}$')
    candidate: Commit
    parent: Commit
    tree: Commit
    comparator: Commit
    implementation: Digest
    commitment: Digest
    lineage: Digest
    trusted_tests: Digest
    repository: Path
    acceptance_recheck: Digest | None = Field(default=None, exclude_if=lambda value: value is None)


class RetainedMeasurements(Contract):
    source_root: Path
    source_grant: Digest
    source_terminal: Digest | None = Field(default=None, exclude_if=lambda value: value is None)
    source_round_closure: Digest | None = Field(default=None, exclude_if=lambda value: value is None)
    source_baseline: Key
    source_publication: Digest
    destination_root: Path
    attempts: tuple[RetainedAttempt, ...] = Field(min_length=1, max_length=12)
    review_requests: int = Field(ge=1, le=12)

    @model_validator(mode='after')
    def distinct_custody(self):
        paths = (self.source_root, self.destination_root, *(item.repository for item in self.attempts))
        if any(not p.is_absolute() or p != p.resolve() for p in paths) or len(set(paths)) != len(paths):
            raise ValueError('Retained measurement requires distinct canonical custody paths')
        for field in ('job', 'attempt', 'candidate'):
            if len({getattr(item, field) for item in self.attempts}) != len(self.attempts):
                raise ValueError(f'Retained measurements must have distinct {field} identities')
        if self.source_round_closure is None:
            if self.source_terminal is None or any(item.acceptance_recheck for item in self.attempts):
                raise ValueError('Historical retained measurement requires the original terminal campaign')
        elif (self.source_terminal is not None or len(self.attempts) != 2
              or len({item.round_id for item in self.attempts}) != 1
              or not all(item.acceptance_recheck for item in self.attempts)):
            raise ValueError('Acceptance recovery binds both rechecked attempts from one closed round')
        return self

    def by_job(self, job: str) -> RetainedAttempt:
        for attempt in self.attempts:
            if attempt.job == job:
                return attempt
        raise ValueError('Candidate measurement is outside the exact owner inventory')


class LiveFixedPolicy(Contract):
    acceptance_file: Path
    acceptance_sha256: Digest
    judge_calls_per_architecture: int = Field(gt=0, le=512)
    evaluation_seconds: int = Field(ge=30, le=3600)
    max_rounds: int = Field(gt=0, le=12)
    baseline_recovery: BaselineRecovery | None = Field(default=None, exclude_if=lambda value: value is None)
    retry_untested_round: UntestedRound | None = Field(default=None, exclude_if=lambda value: value is None)
    decision_continuation: DecisionContinuation | None = Field(default=None, exclude_if=lambda value: value is None)

    confirmed_execution: ConfirmedExecution | None = Field(default=None, exclude_if=lambda value: value is None)
    campaign: CampaignPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    retained_measurements: RetainedMeasurements | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def evaluates_before_review(self) -> bool:
        return bool(self.campaign and self.campaign.evaluation_order)

    @property
    def measures_failed_diagnostics(self) -> bool:
        return bool(self.campaign and self.campaign.evaluation_order == 'evaluation-first-v2')

    def allows_measurement(self, seal: ImplementationAdmission) -> bool:
        return bool(seal.trusted_tests and (
            seal.disposition == 'passed' or self.measures_failed_diagnostics
            and seal.disposition in ('tests_failed', 'timed_out', 'harness_failed', 'specification_unresolved')
        ))

    @model_validator(mode='after')
    def absolute_acceptance(self):
        if self.retained_measurements and (self.campaign or self.baseline_recovery or self.retry_untested_round
                                          or self.confirmed_execution or self.decision_continuation):
            raise ValueError('Retained measurement is separate from research, continuation and implementation')
        if self.campaign and (self.retry_untested_round or self.decision_continuation or self.confirmed_execution):
            raise ValueError('A campaign uses its own research and execution authority')
        if self.campaign:
            if bool(self.baseline_recovery) != bool(self.campaign.continuation):
                raise ValueError('Only a retained campaign continuation can adopt a baseline')
            if self.campaign.continuation and (self.max_rounds != 1 or not self.baseline_recovery
                                               or not self.baseline_recovery.settled):
                raise ValueError('Campaign continuation authorizes one retained contrast and a settled baseline')
        if self.campaign and self.campaign.implementation_recoveries > self.max_rounds:
            raise ValueError('At most one coding recovery per scientific round may be authorized')
        if not self.acceptance_file.is_absolute():
            raise ValueError('Live intervention acceptance requires a private absolute manifest path')
        if self.retry_untested_round and (self.max_rounds != 1 or not self.baseline_recovery
                                          or not self.baseline_recovery.settled):
            raise ValueError('An implementation recovery grant requires one retained round and a settled baseline')
        if self.decision_continuation and (self.retry_untested_round or self.max_rounds != 1
                                           or not self.baseline_recovery or not self.baseline_recovery.settled):
            raise ValueError('A decision continuation needs one next choice and a settled baseline')
        if self.confirmed_execution and (self.decision_continuation or self.retry_untested_round
                                         or self.max_rounds != 1 or not self.baseline_recovery
                                         or not self.baseline_recovery.settled):
            raise ValueError('Confirmed execution requires one separately approved experiment and a settled baseline')
        return self


class RsiStudyPolicy(Contract):
    mode: Literal['fixed', 'generated']
    repository: Path
    baseline: Commit = HACKATHON_BASELINE
    baseline_tree: Commit
    starting_architecture: Literal['owner-sealed-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)
    research_mode: ResearchMode | None = Field(default=None, exclude_if=lambda value: value is None)
    image: Digest
    regression_tests: int = Field(ge=1)
    standing: StandingRequirements
    stopping_condition: Text | None = None
    implementation_attempts: int = Field(gt=0, le=EXPANDED_CODING_CALLS)
    coding_profile: CodingProfile | None = Field(default=None, exclude_if=lambda value: value is None)
    coding_harness: CodingHarness = Field(default='opencode', exclude_if=lambda value: value == 'opencode')
    coding_model: Literal['deepseek-v4-pro', 'anthropic/claude-opus-5.5'] | None = Field(default=None, exclude_if=lambda value: value is None)
    implementation_seconds: int = Field(default=120, ge=1, le=EXPANDED_CODING_SECONDS)
    graph_calls_per_case: int = Field(default=4, ge=1, le=12)
    fixed_snapshot: Digest | None = None
    fixture: bool = False
    live: LiveFixedPolicy | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def validate_custody(self):
        if not self.repository.is_absolute():
            raise ValueError('RSI requires an absolute owner-side candidate repository')
        if (self.implementation_attempts > CODING_CALLS or self.implementation_seconds > LEGACY_CODING_SECONDS):
            if not (self.live and self.live.campaign and self.live.campaign.research_feedback
                    and self.coding_profile == 'native-v1'):
                raise ValueError('Extended implementation allowances require a fresh native-v1 RFI campaign')
        if self.uses_frontier_coding and (self.collaboration is None or self.coding_harness != 'opencode'
                                          or self.coding_profile != 'native-v1'):
            raise ValueError('Frontier coding requires a collaborative OpenCode native-v1 campaign')
        if self.uses_frontier_coding and self.collaboration:
            peak = allowance('coding', self.coding_profile, expanded_context=True, coding_model=FRONTIER_CODING_MODEL)
            if self.collaboration.coding_usd < peak.reserve_usd:
                raise ValueError('The coding allocation must cover one full frontier reservation')
        if self.coding_harness == 'deep-agents' and self.coding_profile != 'native-v1':
            raise ValueError('Deep Agents requires the native-v1 accounting envelope')
        if self.allows_application_test_edits and self.coding_profile != 'native-v1':
            raise ValueError('Application development test authority requires native-v1 coding')
        if self.coding_profile == 'progress-v2' and self.implementation_attempts < 4:
            raise ValueError('Progress v2 needs four protected coding request opportunities')
        if self.collaboration is None and self.implementation_seconds > NATIVE_CODING_SECONDS:
            raise ValueError('The expanded coding window requires collaborative research')
        if self.implementation_attempts > allowance('coding', self.coding_profile,
                                                    expanded_context=self.collaboration is not None).calls:
            raise ValueError('The implementation attempt ceiling exceeds its coding profile')
        if self.is_architecture_discovery and (not self.starting_architecture or not self.collaboration
                or self.collaboration.architecture_readiness != 'advisory-v1'):
            raise ValueError('Architecture discovery requires a fresh owner-sealed collaborative campaign with advisory inquiry')
        if self.baseline != HACKATHON_BASELINE and not (self.fixture or self.starting_architecture):
            raise ValueError('A genuine RSI study must start at the sealed Hackathon Baseline or an owner-authorized seal')
        if self.starting_architecture and (self.fixture or not self.live or (not self.live.campaign and not self.live.retained_measurements)
                or self.live.baseline_recovery or (self.live.campaign and self.live.campaign.continuation)):
            raise ValueError('An owner-sealed starting architecture requires a fresh fixed-development campaign')
        if (self.mode == 'fixed') != bool(self.fixed_snapshot):
            raise ValueError('Only fixed mode requires one owner-pinned development snapshot')
        if self.live is not None and (self.fixture or self.mode != 'fixed'):
            raise ValueError('Live fixed authority requires the genuine sealed fixed-benchmark study')
        return self

    @property
    def is_architecture_discovery(self) -> bool:
        return self.research_mode == 'architecture-discovery-v1'

    @property
    def uses_frontier_coding(self) -> bool:
        return self.coding_model == FRONTIER_CODING_MODEL

    @property
    def implementation_model(self) -> str:
        return f"rsi/{self.coding_model or 'deepseek-v4-pro'}"

    @property
    def collaboration(self) -> CollaborationAllowance | None:
        return self.live.campaign.collaboration if self.live and self.live.campaign else None

    @property
    def allows_application_test_edits(self) -> bool:
        return bool(self.live and self.live.campaign and self.live.campaign.application_test_edits)


class _InterventionCommitments(Contract):
    specification: Text
    acceptance: tuple[Text, ...] = Field(min_length=1, max_length=12)
    parent_rationale: Text = Field(description='Explain why to use this admitted parent or why to branch.')
    comparator: Literal['parent', 'incumbent'] = Field(default='parent',
        description='Compare against the resolved implementation parent or the incumbent at precommitment.')
    uncertainty: Text


class Intervention(_InterventionCommitments):
    parent: Commit | None = None
    additional_ancestry: tuple[Commit, ...] = ()


ArchitectureReference = Annotated[str, Field(pattern=r'^(incumbent|baseline|candidate:[a-zA-Z0-9_-]{1,80})$')]


class RsiInterventionArguments(_InterventionCommitments):
    parent: ArchitectureReference = Field(default='incumbent',
        description='Implementation parent. Use incumbent (the default), baseline, or an advertised candidate identifier.')
    additional_ancestry: tuple[ArchitectureReference, ...] = Field(default=(),
        description='Additional advertised architecture identifiers. Each must resolve to a distinct commit other than the parent.')


class PromoteCandidate(Contract):
    round_id: Key
    rationale: Text


class FixedCase(Contract):
    case_id: Key
    source_id: str = ''
    offset: int = Field(default=0, ge=0)


class CapabilityQuery(Contract):
    name: Key
