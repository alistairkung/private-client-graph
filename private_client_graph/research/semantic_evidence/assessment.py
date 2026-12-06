"""Freeze the exact DeepSeek assessment and execute only its approved slots."""
import fcntl
import json
import os
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Any, Literal

import httpx
from pydantic import Field

from private_client_graph.research.artifacts import BudgetExceeded, Bundle, checksum, dependency_versions, write_json_once
from private_client_graph.research.benchmark_v4 import configured_custody, load_workload
from private_client_graph.research.evidence_stage import (
    DerivationVersion, EvidenceContract, JUDGE_CONTEXT_LIMIT, PAIR_EVIDENCE_CONTRACT, ReliabilityPolicy,
    exceeds_provider_limits,
)
from private_client_graph.research.live_accounting import (
    authorize_external_invocation, finish_external_attempt, read_task,
    reserve_external_attempt, task_lock, task_state, plan_digest, read_run_authorization,
    retained_run_attempts, settle_wallet_run_attempt, validate_authorization, verify_fresh_evidence,
)
from private_client_graph.research.plan import Pricing
from ..provider_funding import deepseek_tariff_charge, funds_for
from private_client_graph.research.provider import ModelResponse, ModelSettings, invoke_deepseek_json
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.retained_graph_plan import RetainedGraphPlan
from private_client_graph.research.retained_inputs import value_digest

from .campaign import dispatch_session
from .execution_policy import FaultState, ProviderOutcome, provider_outcome
from .inputs import (
    EXPECTED_MULTI_SOURCE, EXPECTED_TARGETS, VERSION, AssessmentInputs, Item, archived_inputs,
    extract_inputs, verify_run_manifest,
)
from .judging import JudgePacket, Judgment, SYSTEM_PROMPT, judge_prompt_for_commitment, parse_judgment, uses_compact_packet
from .packet_wire import compact_packet_json
from .pairs import Comparison, individual_comparisons
from .recovery import JudgmentRecovery, recover_judgment
from .source_context import Contract

MODEL = 'deepseek-v4-pro'
BASE_URL: Literal['https://api.deepseek.com'] = 'https://api.deepseek.com'
MAX_CALLS = EXPECTED_TARGETS
MAX_USD = Decimal('2.50')
MAX_INPUT_TOKENS = 12_000
MAX_OUTPUT_TOKENS = 4_000
MESSAGE_FRAMING_ALLOWANCE = 1024
SUPPLEMENTARY_DIRECTORY = 'pair-v2'
RELIABLE_SUPPLEMENTARY_DIRECTORY = 'pair-v2-reliability-v1'

SETTINGS = ModelSettings(model=MODEL, temperature=0)
PRICING = Pricing(model=MODEL, input_per_million=1.32, output_per_million=3.96,
    source_url='https://api-docs.deepseek.com/quick_start/pricing/', retrieved_at='2026-11-27')


class Receipt(Contract):
    request_sha256: str
    latency_seconds: float
    response: ModelResponse | None = None
    provider_error: str | None = None
    provider_status_code: int | None = None


class ReusedJudgment(Contract):
    origin_run: str
    origin_plan_sha256: str
    origin_receipt_sha256: str
    receipt: Receipt


AssessmentRequest = Item | Comparison
Judge = Callable[[JudgePacket], ModelResponse]


class Plan(Contract):
    version: EvidenceContract = VERSION
    reliability_policy: ReliabilityPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    derivation_version: DerivationVersion | None = Field(default=None, exclude_if=lambda value: value is None)
    directory: str
    run_plan_sha256: str | None = Field(default=None, exclude_if=lambda value: value is None)
    matched_prompt_sha256: str | None = Field(default=None, exclude_if=lambda value: value is None)
    supplements_assessment_sha256: str | None = Field(default=None, exclude_if=lambda value: value is None)
    historical_plan_sha256: str | None = Field(default=None, exclude_if=lambda value: value is None)
    workbench_call_ceiling: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    task_id: str
    task_root: str
    task_call_ceiling: int
    inputs: AssessmentInputs
    system_prompt: str
    request_sha256: dict[str, str]
    dependencies: dict[str, str]
    donor_directories: tuple[str, ...] = Field(default=(), exclude_if=lambda value: not value)
    settings: ModelSettings
    base_url: Literal['https://api.deepseek.com'] = BASE_URL
    pricing: Pricing
    reused: dict[str, ReusedJudgment] = {}
    carried_failures: dict[str, ReusedJudgment] = Field(default_factory=dict, exclude_if=lambda value: not value)
    max_calls: int = MAX_CALLS
    max_usd: Decimal = MAX_USD
    max_input_tokens: int = MAX_INPUT_TOKENS
    max_output_tokens: int = MAX_OUTPUT_TOKENS


    @property
    def ledger_root(self) -> Path:
        return Path(self.task_root)

    @property
    def task_limit(self) -> int:
        return self.task_call_ceiling

    @cached_property
    def eligible(self) -> tuple[AssessmentRequest, ...]:
        if self.version == VERSION:
            return self.inputs.dispatchable
        quality = self.inputs.evidence_quality
        judge = {
            'contract': self.version,
            'scope': [quality.scope_sha256, quality.qualified_reference_sha256, quality.scoring_sha256],
            'observation_origin': quality.observation_origin,
            'settings': self.settings.model_dump(mode='json'),
            'prompt_sha256': checksum(self.system_prompt.encode()),
            'base_url': self.base_url,
            'token_limits': [self.max_input_tokens, self.max_output_tokens],
        }
        pairs = (pair for item in self.inputs.dispatchable for pair in individual_comparisons(item, judge=judge))
        return tuple(sorted(pairs, key=lambda pair: (pair.exact_context, pair.target.id, pair.id)))

    @cached_property
    def comparisons(self) -> tuple[AssessmentRequest, ...]:
        return tuple(item for item in self.eligible if not self.over_limit(item))

    def over_limit(self, item: AssessmentRequest) -> bool:
        bounded = (self.version == PAIR_EVIDENCE_CONTRACT or self.run_plan_sha256 is not None
                   or self.matched_prompt_sha256 is not None)
        return bounded and _input_envelope(self.system_prompt, item) > self.max_input_tokens

    @property
    def novel(self) -> tuple[AssessmentRequest, ...]:
        return tuple(item for item in self.comparisons
                     if item.id not in self.reused and item.id not in self.carried_failures)

    @property
    def evaluation_hold(self) -> dict[str, int | str] | None:
        ceiling = self.workbench_call_ceiling
        if self.derivation_version and ceiling is not None and len(self.novel) > ceiling:
            required = len(self.novel)
            return {'required_attempts': required, 'approved_attempts': ceiling,
                    'required_maximum_usd': str(self.pricing.maximum_context_usd(
                        JUDGE_CONTEXT_LIMIT, self.max_output_tokens, required)),
                    'reason': f'Semantic evaluation requires {required} novel judgments; {ceiling} were approved.'}
        return None

    @property
    def payable(self) -> tuple[AssessmentRequest, ...]:
        if self.derivation_version:
            return () if self.evaluation_hold else self.novel
        return self.novel[:self.workbench_call_ceiling]


def prepare(run_directory: Path, directory: Path, *, task_root: Path, task_call_ceiling: int,
            donors: Sequence[Path] = (), pricing: Pricing = PRICING, max_usd: Decimal = MAX_USD,
            historical_plan_sha256: str | None = None, reliability_policy: ReliabilityPolicy | None = None) -> str:
    plan = plan_retained_run(run_directory, directory, task_root=task_root, task_call_ceiling=task_call_ceiling,
                             donors=donors, pricing=pricing, max_usd=max_usd,
                             historical_plan_sha256=historical_plan_sha256, reliability_policy=reliability_policy)
    return _publish_plan(plan)


def prepare_overflow(run_directory: Path, directory: Path, *, task_root: Path, task_call_ceiling: int,
                     max_usd: Decimal, rates: tuple[Decimal, Decimal]) -> str:
    original_directory = run_directory.parent / 'semantic-evidence' / run_directory.name
    original, digest, _ = open_plan(original_directory)
    if (not original.derivation_version or original.evaluation_hold is None or frozen_rates(original) != rates
            or directory != task_root / RELIABLE_SUPPLEMENTARY_DIRECTORY / run_directory.name):
        raise ValueError('Additional judge authority requires the original frozen inventory hold')
    task = read_task(task_root)
    plan = Plan(version=original.version, reliability_policy=original.reliability_policy,
                derivation_version=original.derivation_version, supplements_assessment_sha256=digest,
                directory=str(directory), task_id=task['task_id'], task_root=str(task_root),
                task_call_ceiling=task_call_ceiling, inputs=original.inputs, system_prompt=original.system_prompt,
                request_sha256=original.request_sha256, reused=original.reused, carried_failures=original.carried_failures,
                donor_directories=original.donor_directories, dependencies=original.dependencies,
                settings=original.settings, pricing=original.pricing, max_calls=len(original.novel), max_usd=max_usd)
    _validate_plan(plan)
    _verify_overflow(plan)
    return _publish_plan(plan)


def plan_retained_run(run_directory: Path, directory: Path, *, task_root: Path, task_call_ceiling: int,
                      donors: Sequence[Path] = (), pricing: Pricing = PRICING, max_usd: Decimal = MAX_USD,
                      historical_plan_sha256: str | None = None,
                      reliability_policy: ReliabilityPolicy | None = None) -> Plan:
    """Build the same standalone plan used by execution, without publishing it."""
    custody = configured_custody()
    if custody is None:
        raise ValueError('Set PCG_BENCHMARK_V4_CUSTODY to the verified private custody root')
    workload = load_workload(custody)
    historical = None
    system_prompt = SYSTEM_PROMPT
    if historical_plan_sha256 is None:
        inputs = extract_inputs(run_directory.resolve(), workload)
        source = Bundle.open(run_directory.resolve()).plan
        stage = source.evidence_stage if isinstance(source, (RunPlan, RetainedGraphPlan)) else None
        if stage and stage.derivation_version:
            system_prompt = judge_prompt_for_commitment(stage.prompt_sha256)
    else:
        historical = _historical_assessment(run_directory.resolve(), directory.resolve(), task_root.resolve(),
                                            historical_plan_sha256)
        inputs = archived_inputs(historical.inputs, workload)
    return _build_plan(directory, inputs, task_root=task_root, task_call_ceiling=task_call_ceiling,
                       donors=donors, pricing=pricing, max_usd=max_usd, run=None, version=PAIR_EVIDENCE_CONTRACT,
                       system_prompt=historical.system_prompt if historical else system_prompt,
                       historical_plan_sha256=historical_plan_sha256, reliability_policy=reliability_policy)


def freeze(directory: Path, inputs: AssessmentInputs, *, task_root: Path, task_call_ceiling: int,
           donors: Sequence[Path] = (), pricing: Pricing = PRICING, max_usd: Decimal = MAX_USD,
           run: Bundle | None = None, version: EvidenceContract = PAIR_EVIDENCE_CONTRACT,
           reliability_policy: ReliabilityPolicy | None = None, carry_settled_failures: bool = False) -> str:
    plan = _build_plan(directory, inputs, task_root=task_root, task_call_ceiling=task_call_ceiling, donors=donors,
                       pricing=pricing, max_usd=max_usd, run=run, version=version, system_prompt=SYSTEM_PROMPT,
                       reliability_policy=reliability_policy, carry_settled_failures=carry_settled_failures)
    return _publish_plan(plan)


def _build_plan(directory: Path, inputs: AssessmentInputs, *, task_root: Path, task_call_ceiling: int,
                donors: Sequence[Path], pricing: Pricing, max_usd: Decimal, run: Bundle | None,
                version: EvidenceContract, system_prompt: str, historical_plan_sha256: str | None = None,
                reliability_policy: ReliabilityPolicy | None = None, carry_settled_failures: bool = False) -> Plan:
    directory = directory.resolve()
    stage = run.plan.evidence_stage if run and isinstance(run.plan, (RunPlan, RetainedGraphPlan)) else None
    if stage is not None:
        version = stage.scorer
        reliability_policy = stage.reliability_policy
    if (version == VERSION and run is None
            and any(_input_envelope(SYSTEM_PROMPT, item) > MAX_INPUT_TOKENS for item in inputs.dispatchable)):
        raise ValueError('A frozen request exceeds the input-token envelope')
    if stage is not None:
        system_prompt = judge_prompt_for_commitment(stage.prompt_sha256)
    task = read_task(task_root.resolve())
    plan = Plan(version=version, reliability_policy=reliability_policy, directory=str(directory),
        task_id=task['task_id'], task_root=task['root'],
        task_call_ceiling=task_call_ceiling, inputs=inputs, system_prompt=system_prompt,
        request_sha256={}, dependencies=dependency_versions(),
        settings=stage.settings if stage else SETTINGS, pricing=pricing, max_usd=max_usd,
        derivation_version=stage.derivation_version if stage else None, run_plan_sha256=plan_digest(run) if run else None,
        historical_plan_sha256=historical_plan_sha256,
        workbench_call_ceiling=stage.judge_calls if stage and version == PAIR_EVIDENCE_CONTRACT else None)
    plan = plan.model_copy(update={'request_sha256': {
        item.id: _request_digest(plan, item) for item in plan.comparisons}})
    if plan.derivation_version:
        plan = plan.model_copy(update={'donor_directories': tuple(str(path) for path in donors)})
    reused, failures = _reuse_judgments(plan, donors, strict=run is None or bool(plan.derivation_version)
                                       or inputs.population is not None, carry_settled_failures=carry_settled_failures)
    plan = plan.model_copy(update={'reused': reused, 'carried_failures': failures})
    plan = plan.model_copy(update={'max_calls': len(plan.payable)})
    _validate_plan(plan)
    return plan


def _publish_plan(plan: Plan) -> str:
    task = read_task(plan.ledger_root)
    # Prepare the lock before publishing a plan so read-only reporting can share it.
    with task_lock(Path(task['ledger'])):
        pass
    with publish_directory(Path(plan.directory)) as staging:
        path = staging / 'plan.json'
        write_json_once(path, plan.model_dump(mode='json'))
        digest = checksum(path.read_bytes())
        write_json_once(staging / 'plan-sha256.json', digest)
    return digest


@contextmanager
def publish_directory(directory: Path) -> Iterator[Path]:
    if directory.exists():
        raise FileExistsError(directory)
    with TemporaryDirectory(prefix='.pending-semantic-', dir=directory.parent) as staging:
        path = Path(staging)
        yield path
        os.rename(path, directory)
        fd = os.open(directory.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def open_plan(directory: Path) -> tuple[Plan, str, dict[str, Any]]:
    directory = directory.resolve()
    raw = (directory / 'plan.json').read_bytes()
    digest = checksum(raw)
    if digest != json.loads((directory / 'plan-sha256.json').read_text()):
        raise ValueError('Plan checksum mismatch')
    plan = Plan.model_validate_json(raw)
    task = read_task(plan.ledger_root)
    if plan.directory != str(directory) or plan.task_id != task['task_id'] or directory.stat().st_mode & 0o077:
        raise ValueError('Assessment plan requires its original private directory and task')
    _validate_plan(plan)
    if plan.run_plan_sha256:
        _bound_run(plan)
    if plan.historical_plan_sha256:
        _verify_archived_plan(plan)
    if plan.supplements_assessment_sha256:
        _verify_overflow(plan)
    return plan, digest, task


def _verify_overflow(plan: Plan) -> Bundle:
    run_id = plan.inputs.extractor_run
    original, digest, task = open_plan(plan.ledger_root / run_id)
    if (not plan.derivation_version or not original.evaluation_hold or digest != plan.supplements_assessment_sha256
            or Path(plan.directory) != plan.ledger_root / RELIABLE_SUPPLEMENTARY_DIRECTORY / run_id
            or (plan.inputs, plan.request_sha256, plan.system_prompt, plan.settings, plan.pricing,
                plan.reused, plan.carried_failures, plan.donor_directories, plan.dependencies, plan.version,
                plan.derivation_version, plan.reliability_policy, plan.max_input_tokens, plan.max_output_tokens) !=
               (original.inputs, original.request_sha256, original.system_prompt, original.settings,
                original.pricing, original.reused, original.carried_failures, original.donor_directories,
                original.dependencies, original.version, original.derivation_version, original.reliability_policy,
                original.max_input_tokens, original.max_output_tokens)
            or {item.id for item in plan.payable} != {item.id for item in original.novel}
            or reservation_snapshot(original, digest, task).ids):
        raise ValueError('Additional allowance differs from the verified, unspent hold')
    return _bound_run(original)


def _historical_assessment(run_directory: Path, directory: Path, task_root: Path, digest: str) -> Plan:
    run_id = run_directory.name
    if (directory not in (task_root / SUPPLEMENTARY_DIRECTORY / run_id,
                          task_root / RELIABLE_SUPPLEMENTARY_DIRECTORY / run_id)
            or run_directory != task_root.parent / run_id):
        raise ValueError('Historical import requires the original Run and supplementary assessment directory')
    historical, actual_digest, _ = open_plan(task_root / run_id)
    if actual_digest != digest or historical.version != VERSION or historical.inputs.extractor_run != run_id:
        raise ValueError('Historical import requires the committed v1 assessment for this Run')
    verify_run_manifest(run_directory, historical.inputs)
    return historical


def _verify_archived_plan(plan: Plan) -> None:
    assert plan.historical_plan_sha256 is not None
    task_root = plan.ledger_root
    historical = _historical_assessment(task_root.parent / plan.inputs.extractor_run, Path(plan.directory),
                                        task_root, plan.historical_plan_sha256)
    targets = tuple(item.model_copy(update={'source_commitments': {}}) for item in plan.inputs.targets)
    if (historical.inputs != plan.inputs.model_copy(update={'targets': targets})
            or historical.system_prompt != plan.system_prompt or historical.settings != plan.settings):
        raise ValueError('Supplementary assessment inputs differ from the committed historical plan')


def _bound_run(plan: Plan) -> Bundle:
    root = plan.ledger_root
    run = Bundle.open(root / plan.inputs.extractor_run)
    if not isinstance(run.plan, (RunPlan, RetainedGraphPlan)) or run.plan.evidence_stage is None:
        raise ValueError('Assessment does not belong to a unified Workbench Run')
    stage = run.plan.evidence_stage
    snapshot = stage.reference_kind == 'snapshot'
    if snapshot and not isinstance(run.plan, RunPlan):
        raise ValueError('Snapshot Evidence requires a native Run')
    reference = (run.plan.benchmark_v5_sha256 if snapshot else run.plan.benchmark_v4_sha256
                 ) if isinstance(run.plan, RunPlan) else stage.reference_sha256
    task_cap = run.plan.task_call_cap if isinstance(run.plan, RunPlan) else (
        run.plan.admission.remainder_task_cap if run.plan.admission else 0)
    namespace = 'v5-evidence' if snapshot else 'semantic-evidence'
    if (plan.directory != str(root / namespace / run.path.name)
            or snapshot != (plan.inputs.population is not None)
            or plan.run_plan_sha256 != plan_digest(run)
            or plan.inputs.extractor_manifest_sha256 != checksum((run.path / 'manifest.json').read_bytes())
            or run.plan.task_id != plan.task_id or task_cap != plan.task_limit
            or stage.reference_sha256 != reference
            or plan.inputs.evidence_quality.scope_sha256 != reference
            or stage.scorer != plan.version or stage.reliability_policy != plan.reliability_policy
            or stage.derivation_version != plan.derivation_version
            or stage.prompt_sha256 != checksum(plan.system_prompt.encode())
            or stage.settings != plan.settings or stage.pricing != plan.pricing
            or (plan.version == PAIR_EVIDENCE_CONTRACT and plan.workbench_call_ceiling != stage.judge_calls)
            or plan.max_calls > stage.judge_calls or plan.max_usd != stage.judge_max_usd
            or (plan.max_input_tokens, plan.max_output_tokens) != (stage.judge_input_tokens, stage.judge_output_tokens)):
        raise ValueError('Assessment differs from the frozen Workbench Run authority')
    return run


def validate_population(inputs: AssessmentInputs) -> None:
    items = inputs.targets
    outcomes = Counter(item.baseline.exact_outcome for item in items)
    multi_source = [item for item in items if item.baseline.joint_only]
    quality = inputs.evidence_quality
    population = inputs.population
    target_count = population.formal_targets if population else EXPECTED_TARGETS
    joint_count = population.multi_source_targets if population else EXPECTED_MULTI_SOURCE
    joint_mean = (sum(item.baseline.best_exact_pair_coverage for item in multi_source) / joint_count
                  if joint_count else None)
    reported_mean = quality.joint_only_coverage.mean
    if (len(items) != target_count or len({item.id for item in items}) != len(items)
            or len({(item.condition, item.edge) for item in items}) != len(items)
            or outcomes['complete'] != quality.complete_proof.complete
            or quality.complete_proof.targets != target_count or quality.state != 'complete'
            or len(multi_source) != joint_count or quality.joint_only_coverage.targets != joint_count
            or ((joint_mean is None) != (reported_mean is None))
            or (joint_mean is not None and reported_mean is not None
                and not isclose(joint_mean, reported_mean, abs_tol=1e-12))):
        raise ValueError('Assessment roster differs from the fixed formal-target scope or deterministic baseline')
    if (population and (target_count > population.expected_relationships
                        or population.expected_relationships != quality.expected_relationships
                        or quality.qualified_graph is None
                        or quality.qualified_graph.counts.tp + quality.qualified_graph.counts.fn
                        != population.expected_relationships
                        or any(item.multi_source_qualification is None for item in items))):
        raise ValueError('Assessment scope differs from the committed snapshot population')
    if population is None and any(item.multi_source_qualification is not None for item in items):
        raise ValueError('Explicit Multi-Source qualification requires a snapshot population')


def _validate_plan(plan: Plan) -> None:
    validate_population(plan.inputs)
    prompt_sha256 = checksum(plan.system_prompt.encode())
    judge_prompt_for_commitment(prompt_sha256)
    if plan.matched_prompt_sha256 is not None and (plan.version != VERSION
            or plan.run_plan_sha256 is not None or prompt_sha256 != plan.matched_prompt_sha256):
        raise ValueError('A matched assessment requires the frozen standalone judge prompt commitment')
    if (plan.workbench_call_ceiling is not None and
            (plan.version != PAIR_EVIDENCE_CONTRACT or plan.run_plan_sha256 is None)):
        raise ValueError('Only a unified pair assessment can have a Workbench call ceiling')
    if plan.derivation_version and not (plan.run_plan_sha256 or plan.supplements_assessment_sha256):
        raise ValueError('Versioned semantic evaluation requires a frozen graph Run')
    if plan.historical_plan_sha256 is not None and (plan.version != PAIR_EVIDENCE_CONTRACT or plan.run_plan_sha256):
        raise ValueError('Historical import requires a standalone pair assessment')
    if plan.inputs.population is not None and (not plan.run_plan_sha256 or not plan.reliability_policy):
        raise ValueError('Snapshot assessments require a bound native Run and reliability policy')
    if plan.reliability_policy and plan.version != PAIR_EVIDENCE_CONTRACT:
        raise ValueError('The reliability policy requires the pair evaluator')
    if (plan.carried_failures and (not plan.reliability_policy
            or not plan.carried_failures.keys() <= plan.request_sha256.keys()
            or plan.carried_failures.keys() & plan.reused.keys())):
        raise ValueError('Carried failures require compatible, individually retained pair receipts')
    if (plan.settings != SETTINGS
            or plan.pricing.model != MODEL or plan.pricing.currency != 'USD'
            or not plan.max_calls <= plan.task_limit <= 10000
            or plan.max_calls != len(plan.payable) or not plan.reused.keys() <= plan.request_sha256.keys()
            or plan.max_input_tokens != MAX_INPUT_TOKENS or plan.max_output_tokens != MAX_OUTPUT_TOKENS):
        raise ValueError('Assessment differs from the versioned model settings or limits')
    rates = frozen_rates(plan)
    if (not all(rate.is_finite() and rate > 0 for rate in rates) or not plan.max_usd.is_finite()
            or plan.max_usd < 0
            or (not plan.derivation_version and plan.inputs.population is None and plan.max_usd == 0)
            or upper_cost(plan, rates) > plan.max_usd):
        raise ValueError('The estimated maximum cost exceeds the proposed USD ceiling or pricing is invalid')
    for item in plan.comparisons:
        if _input_envelope(plan.system_prompt, item) > plan.max_input_tokens:
            raise ValueError('A frozen request exceeds the input-token envelope')
        reused = plan.reused.get(item.id)
        if reused:
            _validate_reuse(plan, item, reused)
        carried = plan.carried_failures.get(item.id)
        if carried:
            assert isinstance(item, Comparison)
            if reliable_judgment(plan, item, carried) is not None:
                raise ValueError('A carried failure contains a valid judgment or a hard stop')
    if plan.request_sha256 != {item.id: _request_digest(plan, item) for item in plan.comparisons}:
        raise ValueError('Exact request commitment mismatch')


def _user_prompt(system_prompt: str, item: AssessmentRequest) -> str:
    packet = item.packet
    assert packet is not None
    return compact_packet_json(packet) if uses_compact_packet(system_prompt) else packet.model_dump_json()


def _input_envelope(system_prompt: str, item: AssessmentRequest) -> int:
    return len(system_prompt.encode()) + len(_user_prompt(system_prompt, item).encode()) + MESSAGE_FRAMING_ALLOWANCE


def _request_digest(plan: Plan, item: AssessmentRequest) -> str:
    request = {
        'base_url': plan.base_url,
        'settings': plan.settings.model_dump(mode='json'),
        'body': {'messages': [{'role': 'system', 'content': plan.system_prompt},
                              {'role': 'user', 'content': _user_prompt(plan.system_prompt, item)}],
                 'max_tokens': plan.max_output_tokens, 'response_format': {'type': 'json_object'}},
    }
    return checksum(json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode())


def upper_cost(plan: Plan, rates: tuple[Decimal, Decimal]) -> Decimal:
    if plan.derivation_version:
        return plan.pricing.maximum_context_usd(JUDGE_CONTEXT_LIMIT, plan.max_output_tokens, plan.max_calls)
    return plan.max_calls * (
        plan.max_input_tokens * rates[0] + plan.max_output_tokens * rates[1]
    ) / 1_000_000


def frozen_rates(plan: Plan) -> tuple[Decimal, Decimal]:
    return Decimal(str(plan.pricing.input_per_million)), Decimal(str(plan.pricing.output_per_million))


def execute(directory: Path, *, approved_digest: str, approval_reference: str,
            verified_rates: tuple[Decimal, Decimal], api_key: str,
            http_client: httpx.Client | None = None,
            should_stop: Callable[[], bool] = lambda: False) -> bool:
    """Reserve once per frozen item, even across crashes or concurrent starts."""
    directory = directory.resolve()
    plan, digest, task = open_plan(directory)
    if plan.run_plan_sha256:
        raise ValueError('Use the authorized Workbench Run to execute this assessment')
    run_path = directory.parent.parent / plan.inputs.extractor_run
    if not plan.supplements_assessment_sha256 and (run_path / 'manifest.json').is_file():
        retained = Bundle.open(run_path)
        if isinstance(retained.plan, (RunPlan, RetainedGraphPlan)) and retained.plan.evidence_stage:
            raise ValueError('This Run already includes an authorized evidence stage')
    if approved_digest != digest or not approval_reference.strip():
        raise ValueError('The frozen plan needs its exact approved digest and approval reference')
    if not plan.payable:
        return True
    if not api_key.strip():
        raise ValueError('The approved plan needs a DeepSeek key')
    if (verified_rates != frozen_rates(plan) or upper_cost(plan, verified_rates) > plan.max_usd
            or dependency_versions() != plan.dependencies):
        raise ValueError('Provider pricing, estimated upper cost, or transport environment differs from the approved plan')
    run = _verify_overflow(plan) if plan.supplements_assessment_sha256 else None
    with (run.execution_lock() if run else nullcontext()), task_lock(directory):
        if run:
            custody = configured_custody()
            if (custody is None or plan.inputs != extract_inputs(run.path, load_workload(custody),
                    version=plan.version, execution_locked=True)
                    or any(row['status'] == 'uncertain' for row in run.attempts())):
                raise ValueError('Graph publication or reservations differ from the approved overflow assessment')
            donors = tuple(Path(path) for path in plan.donor_directories)
            if _reuse_judgments(plan, donors, strict=True) != (plan.reused, plan.carried_failures):
                raise ValueError('Retained donor receipts differ from the approved overflow assessment')
        reservations = reservation_snapshot(plan, digest, task)
        _require_within_envelope(directory, plan, reservations)
        if run and any(read_receipt(directory, plan, item, reservations) is None for item in plan.payable
                       if item.id in reservations.ids):
            raise ValueError('Uncertain semantic reservations remain charged')
        with dispatch_session(plan, digest, task) as faults:
            _verify_pending_slots(plan, reservations, task)
            authority = _execution_authority(task, plan, digest, approval_reference.strip())
            return _dispatch_remaining(plan, reservations, faults,
                lambda item: _dispatch(directory, plan, authority, item, api_key.strip(), http_client), should_stop)


def execute_for_run(run: Bundle, directory: Path, *, api_key: str, should_stop: Callable[[], bool],
                    snapshot_inputs: AssessmentInputs | None = None, judge: Judge | None = None,
                    http_client: httpx.Client | None = None, wait_for_inspection: bool = False) -> bool:
    """Execute the frozen assessment against the Workbench invocation's original ledger."""
    plan, digest, task = open_plan(directory)
    if not plan.run_plan_sha256 or _bound_run(plan).path != run.path:
        raise ValueError('Expected the assessment bound to this Workbench Run')
    validate_authorization(run)
    if isinstance(run.plan, RunPlan) and run.plan.protected_rsi_graph is not None:
        from private_client_graph.research.benchmark_v5.protected_rsi import read_rsi_publication

        publication = read_rsi_publication(run.path.parent, run.plan.protected_rsi_graph)
        if publication.live is not None and judge is not None:
            raise ValueError('A substituted judge cannot establish a live protected result')
        if api_key:
            from private_client_graph.research.benchmark_v5.evaluation import require_live_rsi_judge

            try:
                require_live_rsi_judge(run)
            except ValueError as error:
                raise ValueError('Protected RSI Evidence accepts only a substituted judge or a bound live judge') from error
        elif plan.payable and judge is None:
            raise ValueError('Protected RSI Evidence requires an authorized judge transport')
    if dependency_versions() != plan.dependencies or (plan.payable and judge is None and not api_key.strip()):
        raise ValueError('Judge credentials or transport environment are unavailable')
    with (run.execution_lock(wait=wait_for_inspection) if plan.derivation_version else nullcontext()), task_lock(directory):
        if should_stop():
            return False
        verified_inputs: AssessmentInputs | None
        if plan.inputs.population is None:
            custody = configured_custody()
            if custody is None or snapshot_inputs is not None or judge is not None:
                raise ValueError('Expected the original Benchmark v4 custody and transport')
            verified_inputs = extract_inputs(run.path, load_workload(custody), version=plan.version,
                                             execution_locked=bool(plan.derivation_version))
        else:
            verified_inputs = snapshot_inputs
        if plan.inputs != verified_inputs:
            raise ValueError('Frozen assessment inputs differ from the final retained graphs')
        if plan.derivation_version:
            reused, failures = _reuse_judgments(plan, tuple(Path(path) for path in plan.donor_directories), strict=True)
            if reused != plan.reused or failures != plan.carried_failures:
                raise ValueError('Retained donor receipts differ from the frozen semantic assessment')
        reservations = reservation_snapshot(plan, digest, task)
        _require_within_envelope(directory, plan, reservations)
        if plan.derivation_version:
            graph, issues = retained_run_attempts(run)
            if (issues or any(row['status'] == 'uncertain' for row in graph)
                    or any(read_receipt(directory, plan, item, reservations) is None
                           for item in plan.payable if item.id in reservations.ids)):
                raise ValueError('Uncertain reservations remain charged. Inspect the retained outcomes.')
        with dispatch_session(plan, digest, task) as faults:
            _verify_pending_slots(plan, reservations, task)
            return _dispatch_remaining(plan, reservations, faults,
                                       lambda item: _dispatch_for_run(run, directory, plan, item, api_key, judge=judge,
                                                                      http_client=http_client),
                                       should_stop)


def _verify_pending_slots(plan: Plan, reservations: 'ReservationSnapshot', task: dict[str, Any]) -> None:
    if plan.reliability_policy:
        verify_fresh_evidence(Path(task['ledger']), {item.id for item in plan.payable} - reservations.ids)


def _dispatch_remaining(plan: Plan, reservations: 'ReservationSnapshot', faults: FaultState | None,
                        dispatch: Callable[[AssessmentRequest], Receipt | None],
                        should_stop: Callable[[], bool] = lambda: False) -> bool:
    for item in plan.payable:
        if should_stop():
            return False
        if item.id in reservations.ids:
            continue
        receipt = dispatch(item)
        if faults is not None and receipt is not None:
            faults = faults.advance(dispatch_outcome(plan, receipt))
            faults.require_dispatch()
    return True


def _dispatch_for_run(run: Bundle, directory: Path, plan: Plan, item: AssessmentRequest,
                      api_key: str, *, judge: Judge | None = None, http_client: httpx.Client | None = None) -> Receipt | None:
    attempt_id = f'evidence-{item.id}'
    lock = _attempt_lock(directory, item)
    lock.parent.mkdir(mode=0o700, exist_ok=True)
    with lock.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        if not run.reserve(attempt_id, _run_request(plan, item.id)):
            return None
        receipt = _invoke(plan, item, api_key, http_client, judge=judge)
        path = _receipt_path(directory, item)
        write_json_once(path, receipt.model_dump(mode='json'))
        completion = {'status': receipt_status(plan, item, receipt), 'artifact_sha256': checksum(path.read_bytes())}
        if plan.derivation_version:
            completion['assessment_sha256'] = _run_request(plan, item.id)['assessment_sha256']
            completion['request_sha256'] = receipt.request_sha256
        run.complete(attempt_id, completion)
        if receipt.response is not None:
            settle_wallet_run_attempt(run, attempt_id, receipt.response)
        if plan.reliability_policy is None:
            _check_dispatch_result(plan, receipt)
        return receipt


def receipt_status(plan: Plan, item: AssessmentRequest, receipt: Receipt) -> str:
    if receipt.response is None:
        return 'provider_error'
    try:
        validate_judge_response(plan, item, receipt.response)
    except ValueError:
        return 'parse_error'
    return 'completed'


def _run_request(plan: Plan, item_id: str) -> dict[str, str]:
    request = {'stage': 'evidence_equivalence', 'request_sha256': plan.request_sha256[item_id]}
    if plan.reliability_policy:
        request['reliability_policy'] = plan.reliability_policy
    if plan.derivation_version:
        request['assessment_sha256'] = checksum((Path(plan.directory) / 'plan.json').read_bytes())
    return request


def verify_run_reservation(run: Bundle, record: dict[str, Any]) -> None:
    protected = isinstance(run.plan, RunPlan) and run.plan.protected_rsi_graph is not None
    directory = run.path.parent / ('v5-evidence' if protected else 'semantic-evidence') / run.path.name
    plan, _, _ = open_plan(directory)
    attempt = record['attempt_id']
    pair = attempt.removeprefix('evidence-')
    if ((not plan.derivation_version and not protected) or _bound_run(plan).path != run.path or attempt != f'evidence-{pair}'
            or not any(item.id == pair for item in plan.payable)
            or record['request'] != _run_request(plan, pair)):
        raise ValueError('Semantic reservation differs from its independently committed assessment')


def _dispatch(directory: Path, plan: Plan, authority: str, item: AssessmentRequest,
              api_key: str, http_client: httpx.Client | None) -> Receipt | None:
    lock = _attempt_lock(directory, item)
    lock.parent.mkdir(mode=0o700, exist_ok=True)
    with lock.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        funds = funds_for(plan.ledger_root)
        inputs = JUDGE_CONTEXT_LIMIT if plan.derivation_version else plan.max_input_tokens
        hold = (funds.reserve('deepseek', plan.request_sha256[item.id],
                              plan.pricing.maximum_context_usd(inputs, plan.max_output_tokens, 1)) if funds else None)
        try:
            reserved = reserve_external_attempt(plan.ledger_root, authorization=authority, attempt_id=item.id,
                                                unique_evidence=plan.reliability_policy is not None)
        except BudgetExceeded as error:
            if funds and hold is not None:
                funds.release_unsent(hold, str(error))
            raise
        if not reserved:
            if funds and hold is not None:
                funds.release_unsent(hold, 'The native semantic judgment was already reserved')
            return None
        receipt = _invoke(plan, item, api_key, http_client)
        _save_receipt(directory, plan, authority, item, receipt)
        if hold is not None and funds and receipt.response is not None:
            charge = deepseek_tariff_charge(receipt.response, plan.pricing, input_limit=inputs,
                                             output_limit=plan.max_output_tokens)
            if charge is not None:
                funds.settle(hold, charge, evidence_sha256=value_digest(receipt.response.model_dump(mode='json')))
        if plan.reliability_policy is None:
            _check_dispatch_result(plan, receipt)
        return receipt


def _check_dispatch_result(plan: Plan, receipt: Receipt) -> None:
    if receipt.provider_status_code in (401, 402, 403, 404):
        raise ValueError(f'DeepSeek access failed (HTTP {receipt.provider_status_code}). Further dispatch stopped')
    if receipt.response is not None and exceeded_envelope(plan, receipt.response):
        raise ValueError('Reported token usage exceeded the approved envelope. Further dispatch stopped')


def dispatch_outcome(plan: Plan, receipt: Receipt) -> ProviderOutcome:
    if plan.derivation_version and receipt.response and exceeded_envelope(plan, receipt.response):
        return ProviderOutcome(hard_stop='Reported token usage exceeded the approved provider context.')
    return provider_outcome(receipt, model=plan.settings.model,
                            max_input=JUDGE_CONTEXT_LIMIT if plan.derivation_version else plan.max_input_tokens,
                            max_output=plan.max_output_tokens)


def _purpose(plan: Plan, digest: str) -> str:
    return ' '.join(filter(None, (plan.version, digest, plan.reliability_policy)))


def _execution_authority(task: dict[str, Any], plan: Plan,
                         digest: str, approval_reference: str) -> str:
    purpose = _purpose(plan, digest)
    authority = _recorded_authority(task, plan, digest)
    if authority is None:
        authority = authorize_external_invocation(plan.ledger_root, purpose=purpose, task_cap=plan.task_limit,
            invocation_cap=plan.max_calls, approval_reference=approval_reference)
    if authority['approval_reference'] != approval_reference:
        raise ValueError('Continuation must use the recorded approval reference')
    authorization = authority['authorization']
    path = plan.ledger_root / 'external-invocations' / authorization / 'authorization.json'
    if not path.exists():
        # Finish publication after a crash that retained shared authority only.
        write_json_once(path, authority)
    return authorization


def _recorded_authority(task: dict[str, Any], plan: Plan, digest: str) -> dict[str, Any] | None:
    paths = (Path(task['ledger']) / 'authorizations').glob('*.json')
    records = [(path.stem, json.loads(path.read_text())) for path in paths]
    matching = [(identity, record) for identity, record in records if record.get('purpose') == _purpose(plan, digest)]
    if not matching:
        return None
    if len(matching) != 1:
        raise ValueError('The assessment must retain one fixed authorization')
    identity, record = matching[0]
    if (record['authorization'] != identity or record['kind'] != 'external'
            or record['task_id'] != plan.task_id
            or record['task_cap'] != plan.task_limit or record['invocation_cap'] != plan.max_calls):
        raise ValueError('Recorded authority does not match the exact plan and limits')
    return record


@dataclass(frozen=True)
class ReservationSnapshot:
    authorization: str | None
    ids: frozenset[str]
    run_attempts: dict[str, dict] | None = None


def _run_reservations(plan: Plan) -> ReservationSnapshot:
    run = _bound_run(plan)
    attempts, reasons = retained_run_attempts(run, include_evidence=True)
    if reasons:
        raise ValueError('Run evidence reservations could not be verified')
    planned = {item.id for item in plan.payable}
    records = {}
    authorities = set()
    for row in attempts:
        if row.get('request', {}).get('stage') != 'evidence_equivalence':
            continue
        item_id = row['attempt_id'].removeprefix('evidence-')
        if (item_id not in planned or row['attempt_id'] != f'evidence-{item_id}'
                or row['request'] != _run_request(plan, item_id) or item_id in records):
            raise ValueError('Run evidence reservation differs from the frozen assessment')
        prefix = f'{run.path.name}-'
        if not row['authorization'].startswith(prefix):
            raise ValueError('Run evidence reservation belongs to another Run')
        invocation = row['authorization'].removeprefix(prefix)
        if invocation not in authorities:
            authority = read_run_authorization(run, invocation)
            expected = run.plan.maximum_attempts + (plan.workbench_call_ceiling or 0) if plan.derivation_version else run.plan.max_calls
            if authority['invocation_cap'] != expected:
                raise ValueError('Evidence attempt was reserved outside whole-Run authorization')
            authorities.add(invocation)
        records[item_id] = row
    return ReservationSnapshot(None, frozenset(records), records)


def reservation_snapshot(plan: Plan, digest: str, task: dict[str, Any]) -> ReservationSnapshot:
    ledger = Path(task['ledger'])
    # All writes to the task ledger hold the opposing exclusive lock.
    with (ledger / '.lock').open('rb') as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        used = task_state(ledger)['used']
        if plan.run_plan_sha256:
            return _run_reservations(plan)
        authority = _recorded_authority(task, plan, digest)
        if authority is None:
            if _has_retained_attempt(plan, digest, ledger):
                raise ValueError('Semantic Evidence attempts are missing their retained authorization')
            return ReservationSnapshot(None, frozenset())
        prefix = authority['authorization']
        paths = (ledger / 'reservations').glob(f'{prefix}-*.json')
        ids = frozenset(path.stem.removeprefix(f'{prefix}-') for path in paths)
        if len(ids) > used or not ids <= {item.id for item in plan.payable}:
            raise ValueError('Assessment ledger differs from the retained reservations')
        return ReservationSnapshot(prefix, ids)


def _has_retained_attempt(plan: Plan, digest: str, ledger: Path) -> bool:
    if any((Path(plan.directory) / 'receipts').glob('*.json')):
        return True
    purpose = _purpose(plan, digest)
    return any(json.loads(path.read_text()).get('purpose') == purpose
               for path in (ledger / 'reservations').glob('*.json'))


def _attempt_lock(directory: Path, item: AssessmentRequest) -> Path:
    return directory / 'active-attempts' / f'{item.id}.lock'


def execution_active(directory: Path, item: AssessmentRequest) -> bool:
    try:
        with _attempt_lock(directory, item).open('rb') as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(stream, fcntl.LOCK_UN)
    except FileNotFoundError:
        pass
    return False


def _invoke(plan: Plan, item: AssessmentRequest, api_key: str, http_client: httpx.Client | None, *,
            judge: Judge | None = None) -> Receipt:
    started = monotonic()
    request_sha256 = plan.request_sha256[item.id]
    try:
        if judge is None:
            response = invoke_deepseek_json(plan.system_prompt, _user_prompt(plan.system_prompt, item),
                settings=plan.settings, max_output_tokens=plan.max_output_tokens, api_key=api_key, base_url=plan.base_url,
                http_client=http_client)
        else:
            assert item.packet is not None
            response = judge(item.packet)
    except Exception as error:
        status_code = getattr(error, 'status_code', None)
        return Receipt(request_sha256=request_sha256, latency_seconds=monotonic() - started,
                       provider_error=type(error).__name__,
                       provider_status_code=status_code if isinstance(status_code, int) else None)
    return Receipt(request_sha256=request_sha256, latency_seconds=monotonic() - started, response=response)


def exceeded_envelope(plan: Plan, response: ModelResponse) -> bool:
    if plan.derivation_version:
        return exceeds_provider_limits(response.usage, JUDGE_CONTEXT_LIMIT, plan.max_output_tokens)
    return ((response.usage.input_tokens or 0) > plan.max_input_tokens
            or (response.usage.output_tokens or 0) > plan.max_output_tokens)


def _receipt_path(directory: Path, item: AssessmentRequest) -> Path:
    return directory / 'receipts' / f'{item.id}.json'


def _save_receipt(directory: Path, plan: Plan, authority: str, item: AssessmentRequest, receipt: Receipt) -> None:
    path = _receipt_path(directory, item)
    write_json_once(path, receipt.model_dump(mode='json'))
    response = receipt.response
    error_type = receipt.provider_error
    if response is not None:
        try:
            validate_judge_response(plan, item, response)
        except ValueError:
            error_type = 'InvalidJudgment'
    finish_external_attempt(plan.ledger_root, authorization=authority, attempt_id=item.id,
        outcome='failed' if error_type else 'completed', error_type=error_type,
        usage=response.usage if response else None, returned_model=response.returned_model if response else None,
        artifact_sha256=checksum(path.read_bytes()))


def read_receipt(directory: Path, plan: Plan, item: AssessmentRequest, snapshot: ReservationSnapshot) -> Receipt | None:
    if item.id not in snapshot.ids:
        return None
    path = _receipt_path(directory, item)
    if snapshot.run_attempts is not None:
        if plan.derivation_version:
            run = _bound_run(plan)
            sealed = run.path / 'attempts' / f'evidence-{item.id}.finished.json'
            completion = json.loads(sealed.read_text()) if sealed.is_file() else {}
        else:
            completion = snapshot.run_attempts[item.id]
    else:
        sealed = (plan.ledger_root / 'external-invocations' / str(snapshot.authorization)
                  / 'attempts' / f'{item.id}.finished.json')
        completion = json.loads(sealed.read_text()) if sealed.is_file() else {}
    seal = completion.get('artifact_sha256')
    if seal is None:
        return None
    raw = path.read_bytes()
    if seal != checksum(raw):
        raise ValueError('Provider receipt differs from the sealed completion record')
    receipt = Receipt.model_validate_json(raw)
    if receipt.request_sha256 != plan.request_sha256[item.id]:
        raise ValueError('Provider receipt differs from the frozen request commitment')
    if (receipt.response is None) == (receipt.provider_error is None):
        raise ValueError('Provider receipt must contain a response or an error')
    if plan.reliability_policy:
        _verify_completion(plan, item, snapshot, completion, receipt)
    return receipt


def _verify_completion(plan: Plan, item: AssessmentRequest, snapshot: ReservationSnapshot,
                       completion: dict, receipt: Receipt) -> None:
    status = receipt_status(plan, item, receipt)
    if snapshot.run_attempts is not None:
        if (completion['attempt_id'] != f'evidence-{item.id}' or completion['status'] != status
                or (plan.derivation_version and (
                    completion.get('request_sha256') != receipt.request_sha256
                    or completion.get('assessment_sha256') != _run_request(plan, item.id)['assessment_sha256']))):
            raise ValueError('Workbench completion differs from the sealed receipt')
        return
    response = receipt.response
    error = 'InvalidJudgment' if status == 'parse_error' else receipt.provider_error
    if (completion['attempt_id'] != item.id or completion['authorization'] != snapshot.authorization
            or completion['task_id'] != plan.task_id or completion['error_type'] != error
            or completion['outcome'] != ('failed' if error else 'completed')
            or completion['usage'] != (response.usage.model_dump() if response else None)
            or completion['returned_model'] != (response.returned_model if response else None)):
        raise ValueError('External completion differs from the sealed receipt or accounting')


def validate_judge_response(plan: Plan, item: AssessmentRequest, response: ModelResponse) -> Judgment:
    if response.returned_model != plan.settings.model:
        raise ValueError('Provider did not return the frozen judge model')
    if exceeded_envelope(plan, response):
        raise ValueError('Reported token usage exceeded the approved envelope')
    packet = item.packet
    assert packet is not None
    judgment = parse_judgment(packet, response, system_prompt=plan.system_prompt)
    if isinstance(item, Comparison) and item.exact_context and not judgment.exact_context_reviews:
        raise ValueError('The requested exact context review is missing or invalid')
    return judgment


def _require_within_envelope(directory: Path, plan: Plan, reservations: ReservationSnapshot) -> None:
    for item in plan.payable:
        receipt = read_receipt(directory, plan, item, reservations)
        if receipt is None and _receipt_path(directory, item).exists():
            raise ValueError('A retained receipt lacks its completion seal. Further dispatch stopped')
        if receipt and receipt.response and exceeded_envelope(plan, receipt.response):
            raise ValueError('Reported token usage exceeded the approved envelope. Further dispatch stopped')


def _reuse_judgments(plan: Plan, donors: Sequence[Path], *, strict: bool, carry_settled_failures: bool = False
                     ) -> tuple[dict[str, ReusedJudgment], dict[str, ReusedJudgment]]:
    reused: dict[str, ReusedJudgment] = {}
    failures: dict[str, ReusedJudgment] = {}
    recipients = {item.id: item for item in plan.comparisons}
    ordered = sorted(set(donors)) if plan.version == VERSION else tuple(dict.fromkeys(donors))
    for directory in ordered:
        try:
            origin, digest, task = open_plan(directory)
            if origin.version != plan.version:
                continue
            reservations = reservation_snapshot(origin, digest, task)
        except (OSError, ValueError, KeyError):
            if strict:
                raise
            continue
        if (origin.inputs.evidence_quality.scope_sha256 != plan.inputs.evidence_quality.scope_sha256
                or origin.inputs.evidence_quality.qualified_reference_sha256
                != plan.inputs.evidence_quality.qualified_reference_sha256
                or origin.inputs.evidence_quality.observation_origin != plan.inputs.evidence_quality.observation_origin):
            if strict and plan.version == VERSION:
                raise ValueError('Judgment reuse requires the same frozen Benchmark v4 scope and observation origin')
            continue
        for donor in origin.comparisons:
            item = recipients.get(donor.id)
            if (item is None or (item.id in reused and not plan.derivation_version)
                    or origin.request_sha256[donor.id] != plan.request_sha256[item.id]):
                continue
            if isinstance(item, Item) and isinstance(donor, Item) and donor.source_ids != item.source_ids:
                continue
            existing = origin.reused.get(item.id) or origin.carried_failures.get(item.id)
            if existing is None:
                try:
                    receipt = read_receipt(directory, origin, donor, reservations)
                except (OSError, ValueError, KeyError):
                    if strict:
                        raise
                    continue
                if receipt is None:
                    continue
                existing = ReusedJudgment(origin_run=origin.inputs.extractor_run, origin_plan_sha256=digest,
                    origin_receipt_sha256=checksum(_receipt_path(directory, donor).read_bytes()), receipt=receipt)
            if (plan.reliability_policy and isinstance(item, Comparison)
                    and (origin.task_id == plan.task_id or plan.derivation_version or carry_settled_failures)
                    and not dispatch_outcome(plan, existing.receipt).hard_stop):
                if reliable_judgment(plan, item, existing) is None:
                    if item.id not in reused:
                        failures.setdefault(item.id, existing)
                    continue
            try:
                _validate_reuse(plan, item, existing)
            except ValueError:
                continue
            if plan.derivation_version and item.id in reused:
                assert isinstance(item, Comparison)
                first = reliable_judgment(plan, item, reused[item.id])
                second = reliable_judgment(plan, item, existing)
                if first is None or second is None or (
                        [decision.verdict for decision in first.decisions] !=
                        [decision.verdict for decision in second.decisions]):
                    raise ValueError('Compatible sealed judgments conflict for the same pair')
            else:
                reused[item.id] = existing
            failures.pop(item.id, None)
    return reused, failures


def verify_judgment_donor(plan: Plan, donor: Path, *, carry_settled_failures: bool = False) -> None:
    """Recompute the exact native receipt reuse recorded for one committed donor."""
    if _reuse_judgments(plan, (donor,), strict=True, carry_settled_failures=carry_settled_failures) != (
            plan.reused, plan.carried_failures):
        raise ValueError('Recorded judgments differ from the verified donor receipts')


def _validate_reuse(plan: Plan, item: AssessmentRequest, reused: ReusedJudgment) -> None:
    if isinstance(item, Comparison) and plan.reliability_policy:
        if reliable_judgment(plan, item, reused) is None:
            raise ValueError('The retained pair response did not validate')
        return
    receipt = reused.receipt
    if (receipt.request_sha256 != plan.request_sha256[item.id] or receipt.response is None
            or receipt.provider_error is not None):
        raise ValueError('Reused judgment does not match the frozen request')
    if isinstance(item, Comparison):
        verify_bound_receipt(plan, item, reused)
    validate_judge_response(plan, item, receipt.response)


def verify_bound_receipt(plan: Plan, item: Comparison, retained: ReusedJudgment) -> None:
    receipt = retained.receipt
    stored = json.dumps(receipt.model_dump(mode='json'), indent=2, ensure_ascii=False, allow_nan=False) + '\n'
    if (receipt.request_sha256 != plan.request_sha256[item.id]
            or checksum(stored.encode()) != retained.origin_receipt_sha256
            or (receipt.response is None) == (receipt.provider_error is None)):
        raise ValueError('Pair receipt differs from its sealed request or contents')


def recover_pair_response(plan: Plan, item: Comparison, retained: ReusedJudgment) -> JudgmentRecovery:
    receipt = retained.receipt
    assert receipt.response is not None
    return recover_judgment(item.packet, receipt.response, request_sha256=receipt.request_sha256,
        receipt_sha256=retained.origin_receipt_sha256, source_plan_sha256=retained.origin_plan_sha256,
        source_run=retained.origin_run, system_prompt=plan.system_prompt)


def reliable_judgment(plan: Plan, item: Comparison, retained: ReusedJudgment) -> Judgment | None:
    verify_bound_receipt(plan, item, retained)
    outcome = dispatch_outcome(plan, retained.receipt)
    if outcome.hard_stop:
        raise ValueError(outcome.hard_stop)
    return recover_pair_response(plan, item, retained).judgment if retained.receipt.response is not None else None
