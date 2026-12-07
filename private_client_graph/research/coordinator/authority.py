"""Owner grant and resource commitments on the existing research task ledger."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Literal

from pydantic import AwareDatetime, Field, TypeAdapter, model_validator

from private_client_graph.research.benchmark_v5.case import CasePlan, preflight_case, verified_case_usage
from private_client_graph.research.benchmark_v5.contracts import CaseRequest, CaseResult, Contract, Key, Limits, Text
from private_client_graph.research.benchmark_v5.providers import (
    FrontierProfile, ModelRoute, Packet, ProviderResponse, _verify_observation, construction_route,
)
from private_client_graph.research.benchmark_v5.storage import (
    CaseCapacity, Journal, JournalIntegrityError, LiveAuthority, private_root, put_record, read_record,
)
from private_client_graph.research.benchmark_v5.workflow import planned_capacity, require_path_capacity
from private_client_graph.research.artifacts import checksum
from private_client_graph.research.evidence_stage import (
    AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, AGENT_PEAK_PRICING, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT,
    JUDGE_PRICING, _maximum,
)
from private_client_graph.research.live_accounting import (
    benchmark_stage_grant, initialize_task, is_graph_attempt, read_task, task_lock, task_state,
)
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.provider_funding import WalletPolicy
from private_client_graph.rsi.contracts import CODING_CALLS, LEGACY_CODING_SECONDS, CodingProfile
from private_client_graph.rsi.live_authority import allowance, runtime_commitments

from .deepseek_reasoning import DIRECT_PROFILE, DIRECT_PROVIDER, DIRECT_ROUTE, DirectReasoningProfile, direct_reasoning_cost
from .history import inspect_retained_history
from .overnight_review import AUTHOR_ATTEMPTS, REVIEW_ATTEMPTS, REVIEW_ROUTE, reasoning_directory
from .rsi_contracts import RsiImplementationGrant, RsiRecordedGrant, RsiStudyPolicy
from .standalone_execution import StandaloneExecution, retained_round, reviewed_round


if TYPE_CHECKING:
    from .contracts import RoundPlan


REPOSITORY = Path(__file__).resolve().parents[3]
CHECKPOINT_JUDGMENTS_PER_ARM = 12


class Budget(Contract):
    attempts: int = Field(default=0, ge=0)
    usd: Decimal = Field(default=Decimal(0), ge=0)

    def __add__(self, other: 'Budget') -> 'Budget':
        return Budget(attempts=self.attempts + other.attempts, usd=self.usd + other.usd)

    def fits(self, limit: 'Budget') -> bool:
        return self.attempts <= limit.attempts and self.usd <= limit.usd


ProviderName = Literal['deepseek', 'openrouter']


class ProviderLimits(Contract):
    """USD ceilings or balances, separated by billing provider."""
    deepseek: Decimal = Field(default=Decimal(0), ge=0)
    openrouter: Decimal = Field(default=Decimal(0), ge=0)

    def fits(self, limit: 'ProviderLimits') -> bool:
        return self.deepseek <= limit.deepseek and self.openrouter <= limit.openrouter


class Design(Contract):
    id: Text
    version: int = Field(gt=0)


REGISTERED_DESIGNS = (
    Design(id='parallel-discovery', version=1), Design(id='parallel-discovery-reflector', version=2),
    Design(id='hybrid-reconciliation', version=1),
    Design(id='extractor-v1', version=1), Design(id='extractor-v2', version=2),
)


class HistoricalRun(Contract):
    label: Key
    root: Path
    experiment_id: Key
    run_id: Key
    scope: str = Field(pattern=r'^[a-f0-9]{64}$')
    revision: str = Field(pattern=r'^[a-f0-9]{40}$')
    artifact: str = Field(pattern=r'^[a-f0-9]{64}$')
    custody: Path | None = None


class PrecommitmentPolicy(Contract):
    profile: Literal['pcg-arh-expanded-precommitment-v1'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    planning_case: Budget
    planning_budget: Budget


class OvernightDelegation(Contract):
    root: Path
    grant: str = Field(pattern=r'^[a-f0-9]{64}$')
    phase: Literal['checkpoint', 'execution']


class RsiReasoning(Contract):
    timeout_seconds: int = Field(default=240, ge=240, le=3600)
    analyst_effort: Literal['high', 'low'] = 'high'
    compact_analyst_handoff: bool = False
    rolling_campaign_window: bool = False


class StudySpec(Contract):
    overnight: OvernightDelegation | None = Field(default=None, exclude_if=lambda value: value is None)
    objective: Text
    desired_cases: int = Field(gt=0, le=100)
    attempts: int = Field(gt=0, le=10_000)
    max_usd: Decimal = Field(gt=0)
    deadline: AwareDatetime | None = None
    dispatch_window_seconds: int | None = Field(default=None, gt=0)
    case_policy: CaseRequest | None = Field(default=None, exclude_if=lambda value: value is None)
    reasoning_profile: FrontierProfile | DirectReasoningProfile | None = Field(default=None, exclude_if=lambda value: value is None)
    extended_case_limits: Limits | None = None
    approved_history: tuple[HistoricalRun, ...] = ()
    max_active_children: int = Field(default=1, ge=1, le=1)
    interpretation_turns: int = Field(default=2, ge=1)
    require_preservation: bool = False
    rsi_recorded: RsiRecordedGrant | None = Field(default=None, exclude_if=lambda value: value is None)
    rsi_implementation: RsiImplementationGrant | None = Field(default=None, exclude_if=lambda value: value is None)
    coding_only_root: Path | None = Field(default=None, exclude_if=lambda value: value is None)
    rsi_study: RsiStudyPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    rsi_reasoning: RsiReasoning | None = Field(default=None, exclude_if=lambda value: value is None)
    provider_limits: ProviderLimits | None = Field(default=None, exclude_if=lambda value: value is None)
    staged_case_capacity: bool = Field(default=False, exclude_if=lambda value: not value)
    rolling_funding: WalletPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    permitted_designs: tuple[Design, ...] = REGISTERED_DESIGNS
    rsi_runner: Literal['native', 'langgraph'] = Field(default='native', exclude_if=lambda value: value == 'native')
    arh_runner: Literal['native', 'langgraph'] = Field(default='native', exclude_if=lambda value: value == 'native')
    standalone_execution: StandaloneExecution | None = Field(default=None, exclude_if=lambda value: value is None)
    standalone_tools: Literal['state-aware-v1'] | None = Field(default=None, exclude_if=lambda value: value is None)
    precommitment: PrecommitmentPolicy | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def check_window(self):
        if self.rsi_runner == 'langgraph' and (self.rsi_study is None or self.rsi_study.live is None):
            raise ValueError('The LangGraph runner requires a fixed-development RSI grant')
        if self.arh_runner == 'langgraph' and (
            not (self.precommitment or self.standalone_execution)
            or self.rsi_study or self.rsi_recorded or self.rsi_implementation or self.rsi_runner == 'langgraph'
        ):
            raise ValueError('The ARH LangGraph runner requires a standalone precommitment or retained execution grant')
        policy = self.rsi_study
        if (policy and policy.live and policy.live.campaign and policy.live.campaign.open_cycle_continuation
                and (self.rsi_runner != 'langgraph' or policy.live.baseline_recovery or policy.live.decision_continuation
                     or policy.live.confirmed_execution or policy.live.retained_measurements)):
            raise ValueError('An open-cycle continuation requires an otherwise original LangGraph campaign')
        if self.rsi_reasoning is not None:
            live = policy.live if policy else None
            retained = live.retained_measurements if live else None
            campaign = live and live.campaign and self.rsi_runner == 'langgraph'
            round_recovery = retained and retained.source_round_closure is not None
            if self.reasoning_profile != DIRECT_PROFILE or not (campaign or round_recovery):
                raise ValueError('Research reasoning settings require a direct DeepSeek campaign or acceptance recovery')
        if policy and policy.live and policy.live.evaluates_before_review and self.rsi_runner != 'langgraph':
            raise ValueError('Evaluation-first requires the LangGraph campaign runner')
        if policy and policy.live and policy.live.campaign and policy.live.campaign.research_feedback:
            if self.rsi_runner != 'langgraph' or policy.coding_profile != 'native-v1':
                raise ValueError('Implementation RFIs require a native-v1 LangGraph campaign')
        if self.rsi_study and self.rsi_study.coding_harness == 'deep-agents' and self.rsi_runner != 'langgraph':
            raise ValueError('Deep Agents research requires the LangGraph runner')
        if self.coding_only_root and (self.rsi_implementation is None or self.rsi_study or self.rsi_recorded
                                    or self.approved_history or self.case_policy or self.extended_case_limits
                                    or self.standalone_execution or self.standalone_tools or self.precommitment
                                    or self.provider_limits != ProviderLimits(deepseek=self.max_usd)):
            raise ValueError('Coding-only authority requires a single implementation and DeepSeek-only limits')
        if self.rsi_implementation and self.rsi_implementation.request.expanded_context:
            raise ValueError('Expanded coding is authorized only inside a collaborative campaign')
        if self.rsi_implementation and not self.coding_only_root and (
                self.rsi_implementation.attempts > CODING_CALLS
                or self.rsi_implementation.request.resources.seconds > LEGACY_CODING_SECONDS):
            raise ValueError('Expanded coding capacity requires a coding-only grant')
        if self.coding_only_root and self.coding_only_root != self.coding_only_root.resolve():
            raise ValueError('Freeze an absolute, canonical root for each coding-only grant')
        if (self.deadline is None) == (self.dispatch_window_seconds is None):
            raise ValueError('Choose one absolute deadline or an authorization-relative dispatch window')
        if (self.reasoning_profile == DIRECT_PROFILE
                and (self.rsi_study is None or self.rsi_study.mode != 'fixed')):
            raise ValueError('Direct DeepSeek reasoning requires a fixed-benchmark RSI study')
        if self.standalone_tools and (self.rsi_study or self.rsi_recorded or self.rsi_implementation
                                     or self.standalone_execution):
            raise ValueError('The state-aware interface cannot be combined with RSI or retained execution policies')
        if self.overnight and (
                self.arh_runner != 'langgraph'
                or (self.overnight.phase == 'checkpoint' and not self.precommitment)
                or (self.overnight.phase == 'execution'
                    and not (self.standalone_execution and self.standalone_execution.prospective))):
            raise ValueError('Overnight authority delegates only the frozen checkpoint and prospective execution')
        if self.precommitment:
            self._check_precommitment()
        return self

    @property
    def uses_langgraph(self) -> bool:
        return self.rsi_runner == 'langgraph' or self.arh_runner == 'langgraph'

    def _check_precommitment(self) -> None:
        if (not self.standalone_tools or self.case_policy or self.extended_case_limits or self.staged_case_capacity
                or self.standalone_execution
                or self.reasoning_profile not in ('deepseek-v4-pro', 'gpt-5.5')
                or self.desired_cases != 4 or not self.require_preservation
                or self.permitted_designs != (Design(id='parallel-discovery', version=1),
                                              Design(id='parallel-discovery-reflector', version=2))):
            raise ValueError('The checkpoint requires the standalone four-history Reflector contrast and reasoning-only authority')
        assert self.precommitment is not None
        route = _reasoning_route(self.reasoning_profile)
        expanded = self.precommitment.profile is not None
        if expanded and (self.arh_runner != 'langgraph' or self.reasoning_profile != 'gpt-5.5'):
            raise ValueError('The expanded checkpoint requires LangGraph and GPT-5.5')
        attempts, final_turns, seconds = (30, 5, 9000) if expanded else (12, 2, 3600)
        if self.overnight:
            attempts += REVIEW_ATTEMPTS
        ceiling = attempts * route.reservation if not self.overnight else (
            AUTHOR_ATTEMPTS * route.reservation + REVIEW_ATTEMPTS * REVIEW_ROUTE.reservation)
        if self.overnight and (not expanded or self.attempts != attempts or self.max_usd != ceiling):
            raise ValueError('The overnight checkpoint requires the exact author and independent review envelopes')
        if (self.dispatch_window_seconds is None or self.dispatch_window_seconds > seconds
                or not final_turns < self.attempts <= attempts or self.interpretation_turns != final_turns
                or self.max_usd > ceiling or self.provider_limits != ProviderLimits(openrouter=self.max_usd)):
            raise ValueError(f'The checkpoint allows at most {attempts} reasoning attempts, USD {ceiling}, '
                             f'{seconds} seconds and {final_turns} final turns')
        required_seconds = (AUTHOR_ATTEMPTS * route.timeout_seconds + REVIEW_ATTEMPTS * REVIEW_ROUTE.timeout_seconds
                            if self.overnight else self.attempts * route.timeout_seconds)
        if expanded and self.dispatch_window_seconds <= required_seconds:
            raise ValueError('The expanded checkpoint window must cover all reserved reasoning attempts')
        case = self.precommitment.planning_case
        if not case.attempts or not case.usd or not case.fits(self.precommitment.planning_budget):
            raise ValueError('Supply a bounded hypothetical Case path and downstream planning capacity')

    def commissioning_policy(self) -> CaseRequest:
        if self.case_policy is None or (self.rsi_study is not None and self.rsi_study.mode == 'fixed'):
            raise ValueError('This study has no Case Generation authority')
        return self.case_policy

    @property
    def budget(self) -> Budget:
        return Budget(attempts=self.attempts, usd=self.max_usd)


class CasePathCapacity(Budget):
    input_tokens: int
    output_tokens: int


class StudyPlan(Contract):
    protocol: str = 'pcg-research-coordinator-v1'
    spec: StudySpec
    revision: str
    code: dict[str, str]
    case_policy_digest: str | None = Field(default=None, exclude_if=lambda value: value is None)
    case_path: CasePathCapacity
    extended_case_policy_digest: str | None = None
    extended_case_path: CasePathCapacity | None = None
    route: ModelRoute
    rsi_runtime: tuple[str, str] | None = Field(default=None, exclude_if=lambda value: value is None)
    admitted_round: dict | None = Field(default=None, exclude_if=lambda value: value is None)
    operations: tuple[str, ...] = ('development_commission', 'paired_evaluation', 'coordinator_reasoning')

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))

    def standalone_round(self) -> 'RoundPlan':
        from .contracts import RoundPlan

        profile = self.spec.standalone_execution
        if profile is None:
            raise ValueError('The study has no standalone execution grant')
        if profile.prospective is None:
            return retained_round()
        if self.admitted_round is None or value_digest(self.admitted_round) != profile.precommitment:
            raise JournalIntegrityError('The admitted scientific plan differs from its checkpoint commitment')
        return RoundPlan.model_validate(self.admitted_round)

    @property
    def interpretation(self) -> Budget:
        policy = self.spec.rsi_study
        if self.spec.coding_only_root or (policy and policy.live
                                          and (policy.live.confirmed_execution or policy.live.retained_measurements)):
            return Budget()
        if policy and policy.live and policy.live.campaign:
            count = policy.live.campaign.interpretation_requests
            return Budget(attempts=count, usd=count * self.route.reservation)
        count = self.spec.interpretation_turns
        return Budget(attempts=count, usd=count * self.route.reservation)


    @property
    def reasoning_provider(self) -> ProviderName:
        return 'deepseek' if self.route.provider == DIRECT_PROVIDER else 'openrouter'

    def provider_capacity(self, *, deepseek: Budget = Budget(), openrouter: Budget = Budget(),
                          reasoning: Budget = Budget()) -> ProviderLimits:
        amounts = {'deepseek': deepseek.usd, 'openrouter': openrouter.usd}
        amounts[self.reasoning_provider] += reasoning.usd
        return ProviderLimits(**amounts)


def _reasoning_route(profile: FrontierProfile | DirectReasoningProfile | None, *,
                     standalone: StandaloneExecution | None = None) -> ModelRoute:
    if profile == DIRECT_PROFILE:
        return DIRECT_ROUTE
    route = construction_route(profile or 'gpt-5.5')
    if standalone and standalone.decision_context == 'pcg-standalone-decision-context-v2':
        return route.model_copy(update={'wire_byte_limit': 131072, 'input_limit': 131072})
    return route.model_copy(update={'input_limit': 65536})


def preview_study(spec: StudySpec) -> StudyPlan:
    if any(not run.root.is_absolute() or (run.custody is not None and not run.custody.is_absolute())
           for run in spec.approved_history):
        raise ValueError('Approved historical Run roots must be absolute')
    if len({run.label for run in spec.approved_history}) != len(spec.approved_history):
        raise ValueError('Approved historical Run labels must be unique')
    if spec.rsi_study:
        spec = _rsi_study_spec(spec)
    fixed = spec.rsi_study is not None and spec.rsi_study.mode == 'fixed'
    standard, extended = (None, None) if fixed or spec.precommitment or spec.coding_only_root else _commissioning_plans(spec)
    if standard is not None:
        spec = spec.model_copy(update={'case_policy': standard.request})
    for reference in spec.approved_history:
        inspect_retained_history(reference)
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPOSITORY, text=True).strip()
    files = sorted(Path(__file__).parent.glob('*.py'))
    case_path = (_case_path_capacity(standard, staged=spec.staged_case_capacity) if standard
                 else CasePathCapacity(input_tokens=0, output_tokens=0))
    plan = StudyPlan(spec=spec, revision=revision,
                     code={path.name: checksum(path.read_bytes()) for path in files},
                     case_policy_digest=standard.digest if standard else None, case_path=case_path,
                     extended_case_policy_digest=extended.digest if extended else None,
                     extended_case_path=_case_path_capacity(extended, staged=spec.staged_case_capacity) if extended else None,
                     route=_reasoning_route(spec.reasoning_profile, standalone=spec.standalone_execution).model_copy(
                         update={'timeout_seconds': spec.rsi_reasoning.timeout_seconds} if spec.rsi_reasoning else {}))
    if spec.precommitment:
        plan = plan.model_copy(update={'operations': ('coordinator_reasoning',)})
        needed = plan.route.reservation * spec.attempts if spec.overnight is None else (
            AUTHOR_ATTEMPTS * plan.route.reservation + REVIEW_ATTEMPTS * REVIEW_ROUTE.reservation)
        if needed > spec.max_usd:
            raise ValueError('The checkpoint must fund every authorized reasoning attempt at the committed rate')
    if spec.rsi_recorded:
        plan = plan.model_copy(update={'operations': (*plan.operations, 'recorded_rsi_admission')})
    if spec.rsi_implementation:
        if spec.rsi_implementation.test_authority is None:
            raise ValueError('Native RSI implementation requires precommitted trusted test authority')
        implementation = implementation_budget(spec.rsi_implementation.attempts, spec.rsi_implementation.request.coding_profile)
        operations = ('rsi_live_implementation',) if spec.coding_only_root else (*plan.operations, 'rsi_live_implementation')
        plan = plan.model_copy(update={'operations': operations, 'rsi_runtime': runtime_commitments()})
        if spec.coding_only_root:
            if spec.budget != implementation:
                raise ValueError('Coding-only authority must exactly fund its approved request envelope')
            return plan
        selection = Budget(attempts=1, usd=plan.route.reservation)
        if not (implementation + selection + plan.interpretation).fits(spec.budget):
            raise ValueError('Study capacity must cover the RSI implementation, tool selection and protected interpretation')
    if spec.rsi_study:
        operations = tuple(operation for operation in plan.operations
                           if not fixed or operation != 'development_commission')
        live = spec.rsi_study.live
        if live is not None and live.retained_measurements:
            operations = ('paired_evaluation', 'coordinator_reasoning')
        elif live is not None and live.decision_continuation:
            operations = ('coordinator_reasoning',)
        elif live is not None and live.confirmed_execution:
            operations = ('rsi_live_implementation', 'paired_evaluation')
        else:
            operations = (*operations, 'rsi_live_implementation')
        plan = plan.model_copy(update={'operations': operations, 'rsi_runtime': runtime_commitments()})
        _verify_rsi_study_budget(plan)
    if spec.standalone_execution:
        round_plan = reviewed_round(spec.standalone_execution)
        if spec.standalone_execution.prospective is not None:
            plan = plan.model_copy(update={'admitted_round': round_plan.model_dump(mode='json')})
        _verify_standalone_study(plan, round_plan)
    if spec.provider_limits and not plan.provider_capacity(reasoning=plan.interpretation).fits(spec.provider_limits):
        raise ValueError('The Coordinator provider capacity must cover the protected interpretation')
    if not plan.interpretation.fits(spec.budget) or spec.attempts <= spec.interpretation_turns:
        raise ValueError('The grant must cover interpretation and at least one research action')
    return plan


def _verify_standalone_study(plan: StudyPlan, round_plan: 'RoundPlan') -> None:
    from .prospective_continuation import ProspectiveRosterContinuation
    from .study import _arm_budget

    spec, profile = plan.spec, plan.spec.standalone_execution
    assert profile is not None
    if profile.decision_context and not profile.state_aware_cases:
        raise ValueError('Standalone decision context requires state-aware Case actions')
    if profile.continuation is not None:
        profile.continuation.carried(profile.precommitment)
        donor, _ = open_grant(profile.continuation.source_root)
        prior = donor.spec.standalone_execution
        before, after = donor.spec.commissioning_policy(), spec.commissioning_policy()
        qualification = before.qualification
        if isinstance(profile.continuation, ProspectiveRosterContinuation):
            qualification = qualification.model_copy(update={'adjudication_contract': 'pcg-v5-passage-contributions-v1'})
            reflection = after.coordination.reflection if after.coordination else None
            if (prior is None or prior.matching != profile.matching
                    or reflection is None or reflection.version != 'pcg-v5-construction-reflection-v4'
                    or after.coordination is None or after.coordination.allow_source_extension
                    or after.coordination.allow_documentary_reauthoring):
                raise ValueError('Roster continuation preserves the parent gate and requires scoped construction recovery')
        if (prior is None or prior.prospective != profile.prospective or prior.independent_review != profile.independent_review
                or spec.arh_runner != 'langgraph' or after.qualification != qualification
                or after.criteria != before.criteria or after.visibility != before.visibility or after.reflection_draft):
            raise ValueError('Continuation must reuse the original scientific review and independent qualification')
    elif profile.completion is not None:
        profile.completion.verify()
        donor, _ = open_grant(profile.completion.source_root)
        before, after = donor.spec.commissioning_policy(), spec.commissioning_policy()
        reflection = after.coordination.reflection if after.coordination else None
        if (after.visibility != 'development' or after.criteria != before.criteria
                or after.qualification != before.qualification or after.reflection_draft is not None
                or reflection is None or reflection.version != 'pcg-v5-construction-reflection-v2'):
            raise ValueError('Roster completion preserves independent qualification and uses the bounded expanded profile')
    elif profile.retained_case is not None:
        if not profile.state_aware_cases:
            raise ValueError('A retained Case requires the state-aware eligibility interface')
        profile.retained_case.verify()
    elif profile.maximum_commissions < 4:
        raise ValueError('A fresh standalone study requires capacity for all four histories')
    baseline, treatment = round_plan.baseline, round_plan.treatment
    assert baseline is not None and treatment is not None
    if profile.prospective and (baseline, treatment) != REGISTERED_DESIGNS[:2]:
        raise ValueError('Prospective admission requires the exact Parallel Discovery parent and Reflector child')
    if (spec.rsi_study or spec.rsi_implementation or spec.rsi_recorded or spec.extended_case_limits
            or spec.desired_cases != 4 or not spec.require_preservation
            or spec.reasoning_profile != 'gpt-5.5' or spec.interpretation_turns < 2
            or set(spec.permitted_designs) != {baseline, treatment}):
        raise ValueError('The retained experiment requires its standalone roster, architectures and protected GPT-5.5 allocation')
    case = spec.commissioning_policy()
    if (case.coordination is None or case.coordination.version != 'pcg-v5-objective-v2'
            or case.qualification.designer.family != 'deepseek' or case.qualification.author.family != 'deepseek'):
        raise ValueError('The retained execution requires native construction completion and its DeepSeek construction roles')
    construction = Budget(attempts=case.limits.attempts * profile.maximum_commissions,
                          usd=case.limits.max_usd * profile.maximum_commissions)
    reasoning = Budget(attempts=profile.reasoning_attempts, usd=profile.reasoning_attempts * plan.route.reservation)
    evaluation = _arm_budget(baseline, 4, round_plan.judge_calls) + _arm_budget(treatment, 4, round_plan.judge_calls)
    required = plan.provider_capacity(openrouter=construction, deepseek=evaluation, reasoning=reasoning)
    if profile.prospective and spec.interpretation_turns >= profile.reasoning_attempts:
        raise ValueError('Standalone execution needs discretionary reasoning before protected interpretation')
    if (not (construction + evaluation + reasoning).fits(spec.budget)
            or spec.provider_limits is None or not required.fits(spec.provider_limits)):
        raise ValueError('Fund every permitted Case, both Evaluation arms and the full reasoning allowance')
    work_seconds = (profile.maximum_commissions * case.limits.seconds + 2 * round_plan.run_seconds
                    + profile.reasoning_attempts * plan.route.timeout_seconds)
    if spec.dispatch_window_seconds is None or spec.dispatch_window_seconds <= work_seconds:
        raise ValueError('The standalone dispatch window must protect Cases, both arms and interpretation')


def _rsi_study_spec(spec: StudySpec) -> StudySpec:
    assert spec.rsi_study is not None
    if spec.rsi_recorded or spec.rsi_implementation or spec.approved_history or (
            'permitted_designs' in spec.model_fields_set and spec.permitted_designs):
        raise ValueError('RSI study requires its own intervention and development authority')
    if spec.rsi_study.mode == 'fixed' and (spec.extended_case_limits is not None or spec.staged_case_capacity):
        raise ValueError('Fixed RSI study cannot authorize Case Generation')
    if spec.provider_limits is None:
        raise ValueError('RSI study requires owner-approved DeepSeek and OpenRouter ceilings')
    updates: dict = {'permitted_designs': ()}
    if spec.rsi_study.mode == 'fixed':
        updates['case_policy'] = None
    return spec.model_copy(update=updates)


def _commissioning_plans(spec: StudySpec) -> tuple[CasePlan, CasePlan | None]:
    policy = spec.commissioning_policy()
    if policy.visibility != 'development':
        raise ValueError('A Coordinator grant is limited to development Cases and results')
    if spec.staged_case_capacity and spec.provider_limits is None:
        raise ValueError('Staged Case capacity requires a provider-capped development grant')
    # Native defaults depend on whether a route field was supplied. Freeze the resolved policy.
    standard = preflight_case(policy)
    if spec.extended_case_limits is None:
        return standard, None
    _verify_extended_limits(standard.request.limits, spec.extended_case_limits)
    extended = standard.request.model_copy(update={'limits': spec.extended_case_limits})
    return standard, preflight_case(extended)


def _verify_rsi_study_budget(plan: StudyPlan) -> None:
    policy = plan.spec.rsi_study
    provider_limits = plan.spec.provider_limits
    assert policy is not None and provider_limits is not None
    if policy.live and policy.live.retained_measurements:
        from .rsi_retained_measurement import verify_terms

        verify_terms(plan)
        return
    implementation = study_implementation_budget(policy)
    selection = Budget(attempts=1, usd=plan.route.reservation)
    reasoning = selection + plan.interpretation
    required = implementation
    if policy.live is not None:
        from .rsi_acceptance import live_acceptance
        from private_client_graph.research.evidence_stage import JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT, JUDGE_PRICING, _maximum

        live_acceptance(policy)
        calls = policy.live.judge_calls_per_architecture
        semantic = Budget(attempts=calls, usd=calls * _maximum(JUDGE_PRICING, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT))
        arm = graph_budget(policy.graph_calls_per_case * plan.spec.desired_cases) + semantic
        if policy.live.confirmed_execution:
            required += arm
            reasoning = Budget()
            if (plan.spec.budget != required or provider_limits != ProviderLimits(deepseek=required.usd)
                    or plan.spec.dispatch_window_seconds is None
                    or plan.spec.dispatch_window_seconds <= policy.implementation_seconds + 2 * policy.live.evaluation_seconds):
                raise ValueError('Confirmed execution requires the exact one-treatment reservation and a protected phase window')
        elif policy.live.campaign and (policy.live.campaign.continuation or policy.live.campaign.open_cycle_continuation):
            required += arm
        else:
            required += (semantic if policy.live.baseline_recovery else arm) + arm
        if policy.live.campaign:
            from .rsi_campaign_budget import investigation_budget, research_calls, verify_campaign_terms

            verify_campaign_terms(plan)
            required += graph_budget(policy.live.campaign.development_requests)
            if policy.collaboration:
                required += investigation_budget(plan, policy.collaboration.investigations_per_round)
            count = research_calls(plan) + policy.live.campaign.review_requests
            reasoning = plan.interpretation + Budget(attempts=count, usd=count * plan.route.reservation)
        if policy.live.decision_continuation is not None:
            reasoning = Budget(attempts=policy.live.decision_continuation.reasoning_calls,
                               usd=policy.live.decision_continuation.reasoning_calls * plan.route.reservation)
    by_provider = rsi_protection(plan, required, implementation, reasoning=reasoning)
    if not (required + reasoning).fits(plan.spec.budget) or not by_provider.fits(provider_limits):
        raise ValueError('RSI study capacity must cover baseline, implementation, Evaluation and protected interpretation')


def _case_path_capacity(plan: CasePlan, *, staged: bool) -> CasePathCapacity:
    request = plan.request
    with TemporaryDirectory(prefix='pcg-case-path-') as directory:
        journal = Journal(Path(directory), request.limits, None, staged_completion=staged)
        require_path_capacity(request, journal)
        routes = planned_capacity(request.qualification, journal, request)
    return CasePathCapacity(attempts=len(routes), usd=sum((route.reservation for route in routes), Decimal(0)),
                            input_tokens=sum(route.input_limit for route in routes),
                            output_tokens=sum(route.output_limit for route in routes))


def _verify_extended_limits(standard: Limits, extended: Limits) -> None:
    capacity_fields = {'attempts', 'max_usd', 'seconds', 'total_input_tokens', 'total_output_tokens', 'tool_execution'}
    if standard.model_dump(exclude=capacity_fields) != extended.model_dump(exclude=capacity_fields):
        raise ValueError('An extended Case allowance must preserve the approved native policies')
    for field in capacity_fields - {'tool_execution'}:
        before, after = getattr(standard, field), getattr(extended, field)
        if (before is None and after is not None) or (before is not None and (after is None or after < before)):
            raise ValueError('An extended Case allowance must preserve or increase each finite capacity')
    before_tools, after_tools = standard.tool_execution, extended.tool_execution
    if before_tools is None or after_tools is None:
        if before_tools != after_tools:
            raise ValueError('An extended allowance must preserve native remediation policy')
        return
    identity = {'version', 'stages', 'reviewer_reconsideration'}
    if before_tools.model_dump(include=identity) != after_tools.model_dump(include=identity):
        raise ValueError('An extended allowance must preserve the approved tool and reviewer policy')
    for stage in before_tools.stages:
        before = before_tools.limits_for(stage).model_dump()
        after = after_tools.limits_for(stage).model_dump()
        if any(after[field] < value for field, value in before.items()):
            raise ValueError('An extended allowance cannot reduce a corrective-stage limit')


def _resolved_deadline(spec: StudySpec, authorized_at: datetime) -> datetime:
    if spec.deadline is not None:
        return spec.deadline
    assert spec.dispatch_window_seconds is not None
    return authorized_at + timedelta(seconds=spec.dispatch_window_seconds)


def verify_study_inputs(root: Path, plan: StudyPlan):
    """Verify live fixed custody before claiming authority."""
    standalone = plan.spec.standalone_execution
    if standalone and standalone.continuation:
        standalone.continuation.check_root(root)
    if plan.spec.rolling_funding:
        plan.spec.rolling_funding.check_directory(root.resolve())
        if plan.spec.provider_limits is None:
            raise ValueError('Rolling funding requires owner-authorized provider ceilings')
        candidate_policy = plan.spec.rsi_study or plan.spec.rsi_implementation
        if candidate_policy and plan.spec.rolling_funding.directory.is_relative_to(candidate_policy.repository.resolve()):
            raise ValueError('Provider funding custody must stay outside the candidate checkout')
    if plan.spec.coding_only_root:
        from .rsi_implementation import check_implementation_inputs

        grant = plan.spec.rsi_implementation
        assert grant is not None
        root = root.resolve()
        candidate = grant.repository.resolve()
        if root != plan.spec.coding_only_root or root.is_relative_to(candidate) or candidate.is_relative_to(root):
            raise ValueError('Use the frozen coding-only root outside the candidate repository')
        check_implementation_inputs(grant, plan)
        return None
    policy = plan.spec.rsi_study
    recovery = policy.live.baseline_recovery if policy is not None and policy.live is not None else None
    if policy is not None and policy.live is not None:
        from private_client_graph.research.benchmark_v5.snapshot import verify_snapshot

        assert policy.fixed_snapshot is not None
        snapshot = verify_snapshot(root, policy.fixed_snapshot)
        if (not snapshot.selection.v4_development or len(snapshot.roster) != plan.spec.desired_cases
                or not snapshot.weight.numerator):
            raise ValueError('Live fixed mode requires the exact qualified Benchmark v4 development roster')
        if policy.live.retained_measurements:
            from .rsi_retained_source import verify_scope

            if root != policy.live.retained_measurements.destination_root:
                raise ValueError('Use the exact owner-approved retained measurement root')
            verify_scope(plan, snapshot)
        if policy.live.campaign:
            from .rsi_campaign_budget import verify_candidate_custody
            from .rsi_open_cycle import continuation, verify_open_cycle

            if root.resolve() != policy.live.campaign.root:
                raise ValueError('The approved campaign must use its single frozen execution root')
            if continuation(plan):
                verify_open_cycle(plan)
            elif (not (root / 'live-task.json').exists()
                    or not (study_ledger(root) / 'coordinator' / 'grant.json').exists()):
                verify_candidate_custody(root, policy)
        if recovery is not None:
            from .rsi_baseline_recovery import recovery_source

            recovery_source(root, plan, snapshot, recovery)
            if policy.live.campaign and policy.live.campaign.continuation:
                from .rsi_baseline_recovery import _replacement_claim_path

                claim = _replacement_claim_path(recovery)
                if claim.exists() and read_record(claim) != {'replacement_grant': plan.digest}:
                    raise JournalIntegrityError('The source authority was already transferred to another commitment')
            if policy.live.decision_continuation:
                from .rsi_continuation import decision_history

                decision_history(recovery.source_root, policy.live.decision_continuation)
    if policy and policy.live and policy.live.confirmed_execution:
        from .rsi_confirmed import confirmed_decision_source, confirmed_round

        confirmed_round(plan, replay_decision=True)
        assert recovery is not None and policy.fixed_snapshot is not None
        from private_client_graph.research.benchmark_v5.snapshot import verify_snapshot

        guardrails = policy.live.confirmed_execution.guardrails
        roster = verify_snapshot(root, policy.fixed_snapshot).roster
        if not set(guardrails.delivery_cases + guardrails.no_missing_edges_cases + guardrails.watch_cases) <= dict(roster).keys():
            raise JournalIntegrityError('Confirmed guardrail Conditions must be in the complete frozen roster')
        from .rsi_baseline_recovery import _replacement_claim_path
        from .rsi_live_fixed import completion_window

        assert plan.spec.dispatch_window_seconds is not None
        decision_source, _ = confirmed_decision_source(plan)
        if plan.spec.dispatch_window_seconds < completion_window(decision_source, plan)['minimum_seconds']:
            raise ValueError('Confirmed execution window must protect the phases and retained preparation allowance')
        claim = _replacement_claim_path(recovery)
        if claim.exists() and read_record(claim) != {'replacement_grant': plan.digest}:
            raise JournalIntegrityError('The source authority was already transferred to another commitment')
    return recovery


def authorize_study(root: Path, spec: StudySpec, *, approved_digest: str, approval_reference: str) -> StudyPlan:
    plan = preview_study(spec)
    if approved_digest != plan.digest or not approval_reference.strip():
        raise ValueError('Owner approval must bind the exact Coordinator plan')
    standalone = spec.standalone_execution
    if standalone and standalone.continuation:
        standalone.continuation.check_root(root)
    root = private_root(root)
    if spec.overnight:
        from .overnight import validate_delegation

        validate_delegation(root, plan, approval_reference)
    recovery = verify_study_inputs(root, plan)
    if not (root / 'live-task.json').exists():
        initialize_task(root, 'Benchmark v5 Research Coordinator')
    ledger = study_ledger(root)
    with task_lock(ledger):
        grant = ledger / 'coordinator' / 'grant.json'
        if grant.exists():
            retained_plan, retained_approval = open_grant(root)
            if retained_plan != plan or retained_approval != approval_reference:
                raise ValueError('The retained owner grant cannot be replaced')
            return plan
        if any((ledger / 'authorizations').glob('*.json')) or any((ledger / 'reservations').glob('*.json')):
            raise ValueError('A Coordinator grant requires a fresh task ledger')
        authorized_at = datetime.now(timezone.utc)
        deadline = _grant_deadline(plan, authorized_at)
        if deadline <= authorized_at:
            raise ValueError('The study deadline has passed')
        from .rsi_open_cycle import claim_open_cycle, continuation

        if continuation(plan):
            put_record(grant.parent / 'open-cycle-source.json', claim_open_cycle(plan, authorized_at))
        if recovery is not None:
            from .rsi_baseline_recovery import claim_replacement

            claim_replacement(plan, recovery)
        put_record(grant, {'plan': plan.model_dump(mode='json'), 'digest': plan.digest,
                           'approval_reference': approval_reference, 'authorized_at': authorized_at.isoformat(),
                           'dispatch_deadline': deadline.isoformat()})
    return plan


def study_ledger(root: Path) -> Path:
    return Path(read_task(private_root(root))['ledger'])


def open_grant(root: Path) -> tuple[StudyPlan, str]:
    record = _grant_record(root)
    plan = StudyPlan.model_validate(record['plan'])
    if record['digest'] != plan.digest:
        raise ValueError('Retained study grant differs from its approved commitment')
    standalone = plan.spec.standalone_execution
    if standalone and standalone.continuation:
        standalone.continuation.check_root(root)
    if plan.spec.coding_only_root and root.resolve() != plan.spec.coding_only_root:
        raise JournalIntegrityError('The coding-only grant was moved outside its frozen execution root')
    policy = plan.spec.rsi_study
    if policy and policy.live and policy.live.campaign and root.resolve() != policy.live.campaign.root:
        raise JournalIntegrityError('The campaign grant was moved outside its frozen execution root')
    if plan.spec.overnight:
        from .overnight import validate_delegation

        validate_delegation(root, plan, record['approval_reference'])
    if 'authorized_at' in record:
        authorized_at = datetime.fromisoformat(record['authorized_at'])
        if _grant_deadline(plan, authorized_at) != datetime.fromisoformat(record['dispatch_deadline']):
            raise JournalIntegrityError('The dispatch window differs from the retained grant')
    return plan, record['approval_reference']


def _grant_deadline(plan: StudyPlan, authorized_at: datetime) -> datetime:
    deadline = _resolved_deadline(plan.spec, authorized_at)
    if plan.spec.overnight is None:
        return deadline
    from .overnight import phase_deadline

    return min(deadline, phase_deadline(plan.spec.overnight))


def _grant_record(root: Path) -> dict:
    return read_record(study_ledger(root) / 'coordinator' / 'grant.json')


def dispatch_deadline(root: Path, plan: StudyPlan) -> datetime:
    record = _grant_record(root)
    if plan.spec.deadline is not None:
        return plan.spec.deadline
    return datetime.fromisoformat(record['dispatch_deadline'])


class CapacityError(ValueError):
    """The operation is outside the remaining study envelope."""


def require_open_rsi_dispatch(root: Path) -> None:
    plan, _ = open_grant(root)
    ledger = study_ledger(root)
    directory = ledger / 'coordinator'
    if plan.spec.rsi_study is None or plan.spec.rsi_study.live is None:
        raise JournalIntegrityError('Live protected Evaluation requires the retained live RSI grant')
    if (ledger / 'v5-tool-integrity-stop.json').exists():
        raise JournalIntegrityError('Native Case Generation recorded a shared integrity stop')
    if (directory / 'cancel.json').exists() or (directory / 'terminal.json').exists():
        raise CapacityError('The RSI study is cancelled or closed')
    if datetime.now(timezone.utc) >= dispatch_deadline(root, plan):
        raise CapacityError('The study deadline has passed')


def available(root: Path, plan: StudyPlan) -> Budget:
    ledger = study_ledger(root)
    with task_lock(ledger):
        if plan.spec.provider_limits is not None:
            _check_reserved_authority(root, ledger, plan)
            _verify_settlements(root, ledger)
        committed = _committed(ledger)
        return Budget(attempts=max(0, plan.spec.attempts - committed.attempts),
                      usd=max(Decimal(0), plan.spec.max_usd - committed.usd))


OperationKind = Literal['case', 'evaluation', 'reasoning', 'recorded_rsi', 'rsi_implementation', 'rsi_investigation', 'rsi_graph', 'rsi_development']
OPERATION_PROVIDER: dict[OperationKind, ProviderName | None] = {
    'case': 'openrouter', 'reasoning': None,
    'evaluation': 'deepseek', 'rsi_implementation': 'deepseek', 'rsi_investigation': 'deepseek', 'rsi_graph': 'deepseek',
    'rsi_development': 'deepseek', 'recorded_rsi': None,
}
RSI_IMPLEMENTATION = 'rsi-live-implementation'


def _operation_provider(plan: StudyPlan, kind: OperationKind) -> ProviderName | None:
    if kind == 'reasoning':
        return plan.reasoning_provider
    policy = plan.spec.rsi_study
    if kind == 'rsi_implementation' and policy and policy.uses_frontier_coding:
        return 'openrouter'
    return OPERATION_PROVIDER[kind]


def rsi_protection(plan: StudyPlan, required: Budget, coding: Budget = Budget(), *,
                   reasoning: Budget = Budget(), openrouter: Budget = Budget()) -> ProviderLimits:
    """Allocate treatment coding separately from DeepSeek research and Evaluation."""
    policy = plan.spec.rsi_study
    if policy and policy.uses_frontier_coding:
        openrouter += coding
        required = Budget(usd=required.usd - coding.usd)
    return plan.provider_capacity(deepseek=required, openrouter=openrouter, reasoning=reasoning)


def provider_available(root: Path, plan: StudyPlan) -> ProviderLimits | None:
    if plan.spec.provider_limits is None:
        return None
    ledger = study_ledger(root)
    with task_lock(ledger):
        _check_reserved_authority(root, ledger, plan)
        _verify_settlements(root, ledger)
        return _provider_remaining(plan.spec.provider_limits, ledger)


def _provider_remaining(limits: ProviderLimits, ledger: Path) -> ProviderLimits:
    committed = _provider_committed(ledger)
    if committed.deepseek > limits.deepseek or committed.openrouter > limits.openrouter:
        raise JournalIntegrityError('Retained usage exceeds a provider development ceiling')
    return ProviderLimits(deepseek=limits.deepseek - committed.deepseek,
                          openrouter=limits.openrouter - committed.openrouter)


def implementation_budget(attempts: int, profile: CodingProfile | None = None) -> Budget:
    return Budget(attempts=attempts, usd=attempts * allowance('coding', profile).reserve_usd)


def study_implementation_budget(policy: RsiStudyPolicy) -> Budget:
    if policy.collaboration is not None:
        return Budget(attempts=policy.implementation_attempts, usd=policy.collaboration.coding_usd)
    return implementation_budget(policy.implementation_attempts, policy.coding_profile)


def graph_budget(attempts: int) -> Budget:
    return Budget(attempts=attempts, usd=attempts * allowance('candidate').reserve_usd)


def reserve_capacity(root: Path, key: str, digest: str, bound: Budget, *,
                     kind: OperationKind, protected: Budget = Budget(),
                     protected_providers: ProviderLimits | None = None) -> LiveAuthority:
    plan, approval = open_grant(root)
    TypeAdapter(Key).validate_python(key)
    _check_operation(plan, kind, key, bound)
    ledger = study_ledger(root)
    with task_lock(ledger):
        _require_dispatch(root, ledger, plan)
        base = ledger / 'coordinator'
        if kind == 'rsi_implementation' and plan.spec.rsi_study:
            _verify_rsi_round_authority(base, plan, key, digest)
        if kind == 'rsi_development':
            _verify_development_parent(base, plan, key, digest, active=True)
        if kind == 'rsi_investigation':
            from .rsi_collaboration import verify_investigation_authority

            verify_investigation_authority(root, base, plan, key, digest)
        path = base / 'capacity' / f'{key}.json'
        if not path.exists() and plan.spec.overnight and plan.spec.precommitment:
            review = key.startswith('reason-review-')
            used = sum(p.stem.startswith('reason-review-') == review for p in (base / 'capacity').glob('reason-*.json'))
            if used >= (REVIEW_ATTEMPTS if review else AUTHOR_ATTEMPTS):
                raise CapacityError('The overnight checkpoint reached its role-specific attempt limit')
        policy = plan.spec.rsi_study
        decision = policy.live.decision_continuation if policy is not None and policy.live else None
        if decision and kind == 'reasoning' and not path.exists():
            previous = sum(read_record(record)['kind'] == 'reasoning' for record in (base / 'capacity').glob('*.json'))
            if previous >= decision.reasoning_calls:
                raise CapacityError('The continuation reached its authorized reasoning request limit')
        hold: dict[str, object] = {'grant': plan.digest, 'digest': digest, 'bound': bound.model_dump(mode='json'),
                                  'kind': kind}
        if plan.spec.provider_limits is not None:
            hold['provider'] = _operation_provider(plan, kind)
        if plan.spec.provider_limits is None:
            protected_providers = None
        if (protected_providers is not None
                and protected_providers.deepseek + protected_providers.openrouter > protected.usd):
            raise CapacityError('Protected provider amounts must fit the protected study amount')
        _check_reserved_authority(root, ledger, plan)
        if path.exists():
            retained = read_record(path)
            if any(retained.get(field) != value for field, value in hold.items()):
                raise JournalIntegrityError('An operation cannot change its retained capacity commitment')
        else:
            _require_remaining(root, ledger, plan, hold, bound, protected, protected_providers)
            protection = {'protected': protected.model_dump(mode='json')}
            if protected_providers is not None:
                protection['protected_providers'] = protected_providers.model_dump(mode='json')
            put_record(path, {**hold, **protection})
    case_capacity = (CaseCapacity(operation=key, attempts=bound.attempts, usd=bound.usd)
                     if kind == 'case' and plan.spec.provider_limits is not None else None)
    return LiveAuthority(plan_digest=digest, task_cap=plan.spec.attempts, approval_reference=approval,
                         staged_completion=kind == 'case' and plan.spec.staged_case_capacity, case_capacity=case_capacity)


def _check_operation(plan: StudyPlan, kind: OperationKind, key: str, bound: Budget) -> None:
    if kind not in OPERATION_PROVIDER:
        raise CapacityError('This study can reserve only approved development operations')
    if plan.spec.precommitment and kind != 'reasoning':
        raise CapacityError('The precommitment checkpoint authorizes reasoning only')
    review = key.startswith('reason-review-')
    if review and not (plan.spec.overnight and plan.spec.precommitment):
        raise CapacityError('Independent scientific review requires overnight authorization')
    if plan.spec.overnight and plan.spec.precommitment:
        prefix, route = ('reason-review-', REVIEW_ROUTE) if review else ('reason-', plan.route)
        if (kind != 'reasoning' or not key.startswith(prefix) or not key.removeprefix(prefix).isdecimal()
                or bound != Budget(attempts=1, usd=route.reservation)):
            raise CapacityError('Overnight reasoning requires its exact role and reservation')
    if plan.spec.coding_only_root and (kind, key) != ('rsi_implementation', RSI_IMPLEMENTATION):
        raise CapacityError('Coding-only authority permits exactly one implementation operation')
    policy = plan.spec.rsi_study
    if policy and policy.live and policy.live.retained_measurements:
        from .rsi_retained_measurement import verify_operation

        verify_operation(plan, kind, key, bound)
    if policy and policy.live and policy.live.decision_continuation:
        baseline_key = value_digest([plan.digest, 'fixed-semantic', policy.baseline])[:32]
        if kind != 'reasoning' and (kind != 'evaluation' or key != baseline_key):
            raise CapacityError('The decision checkpoint authorizes reasoning and the zero-call recovered baseline only')
    if policy and policy.live and policy.live.confirmed_execution:
        only_round = policy.live.confirmed_execution.round_id
        if kind not in ('rsi_implementation', 'rsi_graph', 'evaluation'):
            raise CapacityError('Confirmed execution authorizes only the selected implementation and paired Evaluation')
        if kind == 'rsi_implementation' and key != f'{RSI_IMPLEMENTATION}-{only_round}':
            raise CapacityError('Confirmed execution authorizes exactly one implementation')
        if kind == 'rsi_graph' and key == f'rsi-graph-{policy.baseline}':
            raise CapacityError('Confirmed execution requires zero paid comparator graph requests')
    if kind == 'recorded_rsi' and (plan.spec.rsi_recorded is None or bound != Budget()):
        raise CapacityError('Recorded RSI admission requires an owner commitment and zero paid capacity')
    if kind == 'rsi_implementation':
        standalone = plan.spec.rsi_implementation
        study = plan.spec.rsi_study
        if standalone and key == RSI_IMPLEMENTATION:
            exact = implementation_budget(standalone.attempts, standalone.request.coding_profile)
        elif study and key.startswith(f'{RSI_IMPLEMENTATION}-'):
            from .rsi_rounds import job_round

            job_round(key, study)
            exact = study_implementation_budget(study)
        else:
            raise CapacityError('RSI implementation requires an owner-approved study or individual grant')
        if bound != exact:
            raise CapacityError('RSI implementation requires the exact owner-approved capacity')
    if kind == 'rsi_development':
        from .rsi_development import PREFIX, implementation_key
        from .rsi_rounds import job_round

        campaign = policy.live.campaign if policy and policy.live else None
        if (policy is None or campaign is None or not campaign.development_requests or not key.startswith(PREFIX)
                or not implementation_key(key).startswith(f'{RSI_IMPLEMENTATION}-')
                or bound != graph_budget(campaign.development_requests)):
            raise CapacityError('Development inference requires the exact per-job campaign allowance')
        job_round(implementation_key(key), policy)
    if kind == 'rsi_investigation':
        collaboration = policy.collaboration if policy else None
        if (collaboration is None or not re.fullmatch(r'rsi-investigation-[0-9]{6}', key)
                or bound != Budget(attempts=collaboration.investigation_requests, usd=collaboration.investigation_usd)):
            raise CapacityError('Architecture investigation requires explicit read-only campaign authority')
    if kind == 'rsi_graph':
        policy = plan.spec.rsi_study
        if (policy is None or policy.live is None or not key.startswith('rsi-graph-')
                or bound != graph_budget(policy.graph_calls_per_case * plan.spec.desired_cases)):
            raise CapacityError('Protected graph dispatch requires the exact live fixed study bound')
    if kind == 'case':
        if not bound.attempts:
            raise CapacityError('Case Generation requires a funded attempt allowance')
        if plan.spec.rsi_study and plan.spec.rsi_study.mode == 'fixed':
            raise CapacityError('The fixed RSI study cannot commission Cases')


def coding_recovery_available(base: Path, owner: StudyPlan, key: str) -> bool:
    from .rsi_rounds import job_round

    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    count = read_record(base / 'open-cycle-source.json')['corrections_used'] if policy.live.campaign.open_cycle_continuation else 0
    if policy.live.campaign.open_cycle_continuation:
        from .rsi_open_cycle import continuation

        profile = continuation(owner)
        assert profile
        # The destination custody has already bound this exact immutable donor manifest.
        if value_digest(read_record(base / 'open-cycle-source.json')) != profile.source_seal:
            raise JournalIntegrityError('Coding recovery capacity differs from the sealed donor')
    for path in (base / 'capacity').glob('*.json'):
        row = read_record(path)
        if row['kind'] != 'rsi_implementation' or path.stem == key:
            continue
        if row['grant'] != owner.digest:
            raise JournalIntegrityError('Coding capacity belongs to a different owner grant')
        if job_round(path.stem, policy)[1]:
            count += 1
    return count < policy.live.campaign.implementation_recoveries


def _verify_rsi_round_authority(base: Path, plan: StudyPlan, key: str, digest: str) -> None:
    from .contracts import RoundPlan
    from .rsi_rounds import job_key, job_round, verify_intervention_grant

    policy = plan.spec.rsi_study
    assert policy is not None
    round_id, recovery = job_round(key, policy)
    directory = base / 'rounds' / round_id
    if recovery:
        prior = base / job_key(round_id) / 'result.json'
        repair = directory / 'coding-recovery.json'
        if (not coding_recovery_available(base, plan, key) or not prior.is_file() or not repair.is_file()
                or read_record(repair)['previous'] != value_digest(read_record(prior))):
            raise CapacityError('Coding recovery requires a settled original attempt and an unused recovery allowance')
    round_file = directory / 'plan.json'
    lineage_file = directory / 'lineage.json'
    grant_file = base / key / 'grant.json'
    if not all(path.exists() for path in (round_file, lineage_file, grant_file)):
        raise CapacityError('RSI implementation requires a durably committed intervention round')
    record = read_record(round_file)
    round_plan = RoundPlan.model_validate(record['plan'])
    if policy.live and policy.live.campaign:
        from .rsi_campaign import require_selection

        require_selection(base, round_plan)
    retry = policy.live.retry_untested_round if policy.live else None
    if retry is not None and (round_id != retry.round_id or record['digest'] != retry.precommitment):
        raise JournalIntegrityError('The implementation is outside the approved recovery round')
    confirmed = policy.live.confirmed_execution if policy.live else None
    if confirmed and (round_id != confirmed.round_id or record['digest'] != confirmed.proposal_sha256):
        raise JournalIntegrityError('The implementation is outside the separately confirmed experiment')
    lineage = read_record(lineage_file)
    grant = RsiImplementationGrant.model_validate(read_record(grant_file))
    if (round_plan.round_id != round_id or round_plan.intervention is None
            or record['digest'] != value_digest(round_plan.model_dump(mode='json'))
            or record['lineage'] != value_digest(lineage)
            or digest != value_digest([plan.digest, key, grant.model_dump(mode='json')])):
        raise JournalIntegrityError('RSI implementation differs from its round commitment')
    verify_intervention_grant(grant_file, policy, round_plan, lineage)


def _verify_development_parent(base: Path, plan: StudyPlan, key: str, digest: str, *, active: bool) -> None:
    from .rsi_development import implementation_key

    job = implementation_key(key)
    parent_path = base / 'capacity' / f'{job}.json'
    if not parent_path.is_file():
        raise JournalIntegrityError('Development inference lacks a bound coding job')
    parent = read_record(parent_path)
    if parent['kind'] != 'rsi_implementation' or parent['digest'] != digest or parent['grant'] != plan.digest:
        raise JournalIntegrityError('Development inference differs from its bound coding job')
    if active and ((base / 'settled' / parent_path.name).exists() or not (base / job / 'request.json').is_file()):
        raise CapacityError('Development inference requires an active coding job')


def _require_dispatch(root: Path, ledger: Path, plan: StudyPlan) -> None:
    if datetime.now(timezone.utc) >= dispatch_deadline(root, plan):
        raise CapacityError('The study deadline has passed')
    if ((ledger / 'coordinator' / 'cancel.json').exists()
            or plan.spec.overnight and (plan.spec.overnight.root / 'cancel.json').exists()):
        raise CapacityError('The owner cancelled the study')
    if plan.spec.provider_limits is not None and (ledger / 'v5-tool-integrity-stop.json').exists():
        raise JournalIntegrityError('Native Case Generation recorded a shared integrity stop')


def _require_remaining(root: Path, ledger: Path, plan: StudyPlan, hold: dict, bound: Budget, protected: Budget,
                       protected_providers: ProviderLimits | None) -> None:
    if plan.spec.provider_limits is not None:
        _verify_settlements(root, ledger)
        remaining = _provider_remaining(plan.spec.provider_limits, ledger)
        provider = hold['provider']
        protection = protected_providers or ProviderLimits()
        for name in ('deepseek', 'openrouter'):
            requested = (bound.usd if provider == name else Decimal(0)) + getattr(protection, name)
            if requested > getattr(remaining, name):
                raise CapacityError(f'Insufficient {name} development capacity for this operation and protected work')
    if not (_committed(ledger) + bound + protected).fits(plan.spec.budget):
        raise CapacityError('Insufficient grant capacity for this operation and protected work')
    if task_state(ledger)['used'] + bound.attempts > plan.spec.attempts:
        raise CapacityError('The shared task cannot cover this operation')


def settle_capacity(root: Path, key: str, used: Budget) -> None:
    ledger = study_ledger(root)
    with task_lock(ledger):
        base = ledger / 'coordinator'
        hold = read_record(base / 'capacity' / f'{key}.json')
        _verify_settlement(root, ledger, key, hold, used)
        put_record(base / 'settled' / f'{key}.json', used.model_dump(mode='json'))


def settle_case_capacity(root: Path, key: str) -> None:
    """Settle a completed Case against its approved maximums and retained cost receipts."""
    ledger = study_ledger(root)
    with task_lock(ledger):
        base = ledger / 'coordinator'
        hold = read_record(base / 'capacity' / f'{key}.json')
        if hold['kind'] != 'case':
            raise JournalIntegrityError('The retained operation is not Case Generation')
        case_id = native_operation_identity('case', key)
        if 'provider' in hold:
            used = _verified_case_charge(root, ledger, key, hold)
        else:
            result = CaseResult.model_validate(read_record(root / 'v5-cases' / case_id / 'result.json'))
            used = Budget(attempts=result.attempts, usd=result.reserved_usd)
        if not used.fits(Budget.model_validate(hold['bound'])):
            raise JournalIntegrityError('Operation usage exceeds its grant commitment')
        put_record(base / 'settled' / f'{key}.json', used.model_dump(mode='json'))


def reasoning_charge(route: ModelRoute, response: ProviderResponse) -> Budget:
    if route.provider == DIRECT_PROVIDER:
        return Budget(attempts=1, usd=direct_reasoning_cost(route, response))
    cost = route.reservation
    if response.generation_id and response.usd is not None:
        _verify_observation(route, response)
        cost = response.usd
    return Budget(attempts=1, usd=cost)


def _verify_settlement(root: Path, ledger: Path, key: str, hold: dict, used: Budget) -> None:
    bound = Budget.model_validate(hold['bound'])
    if not used.fits(bound):
        raise JournalIntegrityError('Operation usage exceeds its grant commitment')
    kind = hold['kind']
    if 'provider' in hold:
        _verify_provider_settlement(root, ledger, key, hold, used)
    elif kind in ('case', 'evaluation'):
        if used != _native_charge(ledger, key, kind):
            raise JournalIntegrityError('Native operation settlement differs from its reservations')
        return
    if kind != 'reasoning' or (used == bound and hold.get('provider') != 'deepseek'):
        return

    base = ledger / 'coordinator'
    authority_file = base / 'reason-authority.json'
    authority = read_record(authority_file)['authorization'] if authority_file.exists() else None
    reservation_file = ledger / 'reservations' / f'{authority}-{key}.json'
    if used == Budget() and not reservation_file.exists():
        return
    if authority is None:
        raise JournalIntegrityError('Reasoning settlement requires a retained authority')
    turn = reasoning_directory(base, key)
    reply = turn / 'response.json'
    finished = root / 'external-invocations' / authority / 'attempts' / f'{key}.finished.json'
    receipt = read_record(finished) if finished.exists() else {}
    if used == bound and not reply.exists() and receipt.get('outcome') != 'completed':
        # An uncertain or failed dispatch keeps its full reservation without a response.
        return
    if not reply.exists() or not reservation_file.exists() or receipt.get('outcome') != 'completed':
        raise JournalIntegrityError('Reasoning settlement requires a verified provider response')
    request = read_record(turn / 'request.json')
    response = read_record(reply)
    reservation = read_record(reservation_file)
    if (reservation['authorization'] != authority or reservation['attempt_id'] != key
            or value_digest(request) != hold['digest'] or value_digest(response) != receipt.get('artifact_sha256')):
        raise JournalIntegrityError('Reasoning settlement requires a verified provider cost receipt')
    packet = Packet.model_validate(request)
    if used != reasoning_charge(packet.route, ProviderResponse.model_validate(response)):
        raise JournalIntegrityError('Reasoning settlement differs from its verified provider usage')


def _native_charge(ledger: Path, key: str, kind: Literal['case', 'evaluation']) -> Budget:
    records = _operation_reservations(ledger, key, kind)
    if kind == 'case':
        return Budget(attempts=len(records),
                      usd=sum((Decimal(row['reserved_usd']) for row in records), Decimal(0)))
    judges = sum(row['request'].get('stage') == 'evidence_equivalence' for row in records)
    graph_reservation = _maximum(AGENT_PEAK_PRICING, AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT)
    judge_reservation = _maximum(JUDGE_PRICING, JUDGE_INPUT_LIMIT, JUDGE_OUTPUT_LIMIT)
    return Budget(attempts=len(records), usd=(len(records) - judges) * graph_reservation + judges * judge_reservation)


def _verify_provider_settlement(root: Path, ledger: Path, key: str, hold: dict, used: Budget) -> None:
    kind = hold['kind']
    if kind in {'case', 'evaluation', 'rsi_implementation', 'rsi_investigation', 'rsi_graph', 'rsi_development'}:
        rows = _operation_reservations(ledger, key, kind)
        if used.attempts != len(rows):
            raise JournalIntegrityError('Provider settlement differs from the shared attempt inventory')
        if kind == 'case':
            case_id = native_operation_identity(kind, key)
            if used == Budget() and not (root / 'v5-cases' / case_id / 'result.json').exists():
                return
            expected = _verified_case_charge(root, ledger, key, hold)
        elif kind == 'evaluation':
            owner, _ = open_grant(root)
            policy = owner.spec.rsi_study
            if (policy and policy.live and policy.live.confirmed_execution
                    and key == value_digest([owner.digest, 'fixed-semantic', policy.baseline])[:32]
                    and used != Budget()):
                raise JournalIntegrityError('Confirmed execution requires zero paid comparator judgments')
            expected = _verified_evaluation_charge(root, key, hold['digest'], rows)
        elif kind == 'rsi_graph':
            expected = graph_budget(len(rows))
        elif kind == 'rsi_development':
            from .rsi_development import verified_charge

            expected = verified_charge(root, ledger, key, hold)
        else:
            plan, _ = open_grant(root)
            standalone, study = plan.spec.rsi_implementation, plan.spec.rsi_study
            profile = (standalone.request.coding_profile if standalone is not None
                       else study.coding_profile if study is not None else None)
            if study is not None and study.collaboration is not None:
                base = ledger / 'coordinator'
                if not rows and not (base / key / 'request.json').exists():
                    expected = Budget()
                else:
                    from .rsi_implementation import verified_coding_charge

                    expected = verified_coding_charge(root, base, plan, key)
            else:
                expected = implementation_budget(len(rows), profile)
        if used != expected:
            raise JournalIntegrityError('Provider settlement differs from the verified charge')
    elif kind == 'reasoning':
        rows = _operation_reservations(ledger, key, kind)
        if used.attempts != len(rows):
            raise JournalIntegrityError('Reasoning settlement differs from the shared attempt inventory')


def _verified_case_charge(root: Path, ledger: Path, key: str, hold: dict) -> Budget:
    capacity = CaseCapacity(operation=key, **hold['bound'])
    case_id = native_operation_identity('case', key)
    attempts, charge = verified_case_usage(root, case_id, hold['digest'], ledger, capacity)
    return Budget(attempts=attempts, usd=charge)


def _verified_evaluation_charge(root: Path, key: str, digest: str, rows: list[dict]) -> Budget:
    if not rows:
        return Budget()
    # The graph and semantic invocations both use direct DeepSeek and their own frozen caps.
    from private_client_graph.research.benchmark_v5.evaluation import EvaluationPlan

    directory = root / native_operation_identity('evaluation', key)
    plan = EvaluationPlan.model_validate(read_record(directory / 'v5-binding.json'))
    cancelled = directory / 'v5-cancel.json'
    cancellation_verified = cancelled.is_file() and read_record(cancelled) == {'run_id': directory.name}
    terminal = cancellation_verified or any((directory / name).is_file() for name in ('v5-report.json', 'v5-stop.json'))
    if plan.digest != digest or not terminal:
        raise JournalIntegrityError('Evaluation settlement requires the committed terminal Run')
    grant = benchmark_stage_grant(plan.run)
    if grant:
        graph_cap, judge_cap = grant['graph_attempt_cap'], grant['judge_attempt_cap']
        graph_ceiling = Decimal(grant['graph_usd_ceiling'])
        judge_ceiling = Decimal(grant['judge_usd_ceiling'])
    else:
        # Registered native v5 snapshot Runs predate the staged authority representation.
        stage = plan.run.evidence_stage
        if stage is None or stage.reference_kind != 'snapshot' or plan.run.protected_rsi_graph is not None:
            raise JournalIntegrityError('Evaluation settlement requires a frozen stage allowance')
        graph_cap, judge_cap = plan.run.invocation_cap, stage.judge_calls
        graph_ceiling, judge_ceiling = stage.graph_max_usd(graph_cap, plan.run.graph_output_tokens), stage.judge_max_usd
    graphs = sum(is_graph_attempt(row) for row in rows)
    judges = len(rows) - graphs
    cost = Decimal(0)
    for count, allowed, ceiling in ((graphs, graph_cap, graph_ceiling), (judges, judge_cap, judge_ceiling)):
        if count > allowed:
            raise JournalIntegrityError('Evaluation settlement exceeds its frozen invocation caps')
        if count:
            cost += ceiling * count / allowed
    return Budget(attempts=len(rows), usd=cost)


def native_operation_identity(kind: str, key: str) -> str:
    prefix = 'pcg-v5-case' if kind == 'case' else 'pcg-v5-run'
    return value_digest([prefix, key])[:32]


def _operation_authorization(ledger: Path, key: str, kind: str) -> str | None:
    base = ledger / 'coordinator'
    if kind == 'case':
        return f'v5-{native_operation_identity(kind, key)}'
    if kind == 'evaluation':
        return f'{native_operation_identity(kind, key)}-v5-authorized'
    if kind in {'reasoning', 'rsi_implementation', 'rsi_investigation', 'rsi_graph', 'rsi_development'}:
        path = base / 'reason-authority.json' if kind == 'reasoning' else base / key / 'authority.json'
        return read_record(path)['authorization'] if path.exists() else None
    return None


def _operation_reservations(ledger: Path, key: str, kind: str) -> list[dict]:
    authority = _operation_authorization(ledger, key, kind)
    if authority is None:
        return []
    rows = (read_record(path) for path in (ledger / 'reservations').glob('*.json'))
    return [row for row in rows if row['authorization'] == authority
            and (kind != 'reasoning' or row['attempt_id'] == key)]


def arh_operation_status(root: Path) -> list[dict]:
    """Expose the existing native holds and receipts without pricing them again."""
    ledger = study_ledger(root)
    directory = ledger / 'coordinator'
    operations = []
    for path in sorted((directory / 'capacity').glob('*.json')):
        hold = read_record(path)
        key, kind = path.stem, hold['kind']
        settlement = directory / 'settled' / path.name
        charge = read_record(settlement) if settlement.is_file() else None
        consumed = len(_operation_reservations(ledger, key, kind))
        disposition, basis = _arh_operation_disposition(root, ledger, key, kind, consumed, charge)
        operations.append({'operation': key, 'kind': kind, 'provider': hold.get('provider'), 'bound': hold['bound'],
                           'consumed_attempts': consumed, 'settlement': charge, 'state': disposition, 'basis': basis})
    return operations


def _arh_operation_disposition(root: Path, ledger: Path, key: str, kind: str, consumed: int,
                               charge: dict | None) -> tuple[str, str]:
    if not consumed:
        return ('released', 'unused_authority') if charge is not None else ('reserved', 'grant_ceiling')
    if kind == 'reasoning':
        authority = _operation_authorization(ledger, key, kind)
        path = root / 'external-invocations' / str(authority) / 'attempts' / f'{key}.finished.json'
        receipt = read_record(path) if path.is_file() else {}
        outcome = receipt.get('outcome', 'uncertain')
        if outcome == 'completed' and charge is not None:
            turn = reasoning_directory(ledger / 'coordinator', key)
            response = read_record(turn / 'response.json')
            basis = 'provider_receipt' if response.get('generation_id') and response.get('usd') is not None else 'grant_ceiling'
            return 'settled', basis
        return outcome, 'grant_ceiling'
    basis = 'case_receipts_and_reservation_fallback' if kind == 'case' else 'committed_evaluation_stage_rates'
    return ('settled', basis) if charge is not None else ('outstanding', 'grant_ceiling')


def _capacity_rows(ledger: Path) -> Iterator[tuple[dict, Budget]]:
    base = ledger / 'coordinator'
    for path in (base / 'capacity').glob('*.json'):
        hold = read_record(path)
        settled = base / 'settled' / path.name
        charge = read_record(settled) if settled.exists() else hold['bound']
        yield hold, Budget.model_validate(charge)


def _committed(ledger: Path) -> Budget:
    total = Budget()
    for _, charge in _capacity_rows(ledger):
        total += charge
    return total


def _provider_committed(ledger: Path) -> ProviderLimits:
    totals = {'deepseek': Decimal(0), 'openrouter': Decimal(0)}
    for hold, charge in _capacity_rows(ledger):
        provider = hold['provider']
        if provider is not None:
            totals[provider] += charge.usd
    return ProviderLimits(**totals)


def _verify_settlements(root: Path, ledger: Path) -> None:
    base = ledger / 'coordinator'
    for path in (base / 'settled').glob('*.json'):
        _verify_settlement(root, ledger, path.stem, read_record(base / 'capacity' / path.name),
                           Budget.model_validate(read_record(path)))


def verify_capacity(root: Path, plan: StudyPlan, *, terminal: bool) -> None:
    ledger = study_ledger(root)
    with task_lock(ledger):
        _check_reserved_authority(root, ledger, plan)
        _verify_settlements(root, ledger)
        limits = plan.spec.provider_limits
        if limits is not None:
            _provider_remaining(limits, ledger)
        committed = _committed(ledger)
        task = task_state(ledger)
        if not committed.fits(plan.spec.budget) or task['used'] > committed.attempts:
            raise JournalIntegrityError('Retained task usage is outside the study grant')
        if terminal and task['used'] != committed.attempts:
            raise JournalIntegrityError('Terminal study has unreconciled capacity commitments')


def _check_reserved_authority(root: Path, ledger: Path, plan: StudyPlan) -> None:
    base = ledger / 'coordinator'
    parent_reason = base / 'reason-authority.json'
    reason = read_record(parent_reason)['authorization'] if parent_reason.exists() else None
    allowed = {reason} if reason else set()
    policy = plan.spec.rsi_study
    confirmed = policy.live.confirmed_execution if policy and policy.live else None
    if confirmed and reason is not None:
        raise JournalIntegrityError('Confirmed execution cannot hold reasoning authority')
    if plan.spec.coding_only_root and reason is not None:
        raise JournalIntegrityError('Coding-only authority cannot hold reasoning authority')
    reason_keys = set()
    for path in (base / 'capacity').glob('*.json'):
        entry = read_record(path)
        kind = entry['kind']
        if entry['grant'] != plan.digest:
            raise JournalIntegrityError('Capacity commitment belongs to a different study grant')
        if confirmed or (policy and policy.live and policy.live.retained_measurements):
            _check_operation(plan, kind, path.stem, Budget.model_validate(entry['bound']))
        if plan.spec.overnight and plan.spec.precommitment:
            _check_operation(plan, kind, path.stem, Budget.model_validate(entry['bound']))
        if plan.spec.precommitment and kind != 'reasoning':
            raise JournalIntegrityError('The precommitment checkpoint retained a non-reasoning reservation')
        if plan.spec.coding_only_root and (kind, path.stem) != ('rsi_implementation', RSI_IMPLEMENTATION):
            raise JournalIntegrityError('Coding-only grant retained capacity outside its implementation authority')
        if plan.spec.provider_limits is not None:
            if 'provider' not in entry or kind not in OPERATION_PROVIDER or entry['provider'] != _operation_provider(plan, kind):
                raise JournalIntegrityError('Capacity commitment differs from the operation provider')
        if kind == 'reasoning':
            reason_keys.add(path.stem)
        if kind == 'rsi_implementation' and plan.spec.rsi_study:
            _verify_rsi_round_authority(base, plan, path.stem, entry['digest'])
        if kind == 'rsi_investigation':
            from .rsi_collaboration import verify_investigation_authority

            _check_operation(plan, kind, path.stem, Budget.model_validate(entry['bound']))
            verify_investigation_authority(root, base, plan, path.stem, entry['digest'])
        if kind == 'rsi_development':
            _check_operation(plan, kind, path.stem, Budget.model_validate(entry['bound']))
            _verify_development_parent(base, plan, path.stem, entry['digest'], active=False)
        authority = _operation_authorization(ledger, path.stem, kind)
        if authority is not None:
            allowed.add(authority)
    if plan.spec.overnight and plan.spec.precommitment:
        reviews = sum(key.startswith('reason-review-') for key in reason_keys)
        if reviews > REVIEW_ATTEMPTS or len(reason_keys) - reviews > AUTHOR_ATTEMPTS:
            raise JournalIntegrityError('Overnight checkpoint receipts exceed the role-specific limits')
    policy = plan.spec.rsi_study
    decision = policy.live.decision_continuation if policy and policy.live else None
    if decision and len(reason_keys) > decision.reasoning_calls:
        raise JournalIntegrityError('Recursive decision receipts exceed the approved reasoning allowance')
    for path in (ledger / 'reservations').glob('*.json'):
        reservation = read_record(path)
        authority = reservation['authorization']
        if authority not in allowed or (plan.spec.provider_limits is not None and authority == reason
                                        and reservation['attempt_id'] not in reason_keys):
            raise JournalIntegrityError('The study task contains a paid reservation outside the grant')


def release_unused_capacity(root: Path) -> None:
    # Finish/reconciliation has stopped all child dispatch before releasing undrawn holds.
    ledger = study_ledger(root)
    base = ledger / 'coordinator'
    with task_lock(ledger):
        for path in (base / 'capacity').glob('*.json'):
            target = base / 'settled' / path.name
            if target.exists():
                continue
            entry = read_record(path)
            kind = entry['kind']
            rows = _operation_reservations(ledger, path.stem, kind)
            if kind == 'reasoning' and rows:
                put_record(target, entry['bound'])
                continue
            if kind in ('rsi_implementation', 'rsi_investigation') and ((base / path.stem / 'request.json').exists() or rows):
                raise JournalIntegrityError('Terminal study has an unreconciled RSI implementation')
            if rows:
                raise JournalIntegrityError('Terminal study has an unreconciled native reservation')
            put_record(target, Budget().model_dump(mode='json'))
