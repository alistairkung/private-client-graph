"""Owner authorization and fixed reservations for the first RSI live pilot."""
from contextlib import contextmanager
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator

from private_client_graph.research.artifacts import BudgetExceeded, write_json_once
from private_client_graph.research.live_accounting import (
    authorize_external_invocation, finish_external_attempt, initialize_task, read_task,
    reserve_external_attempt, task_lock, task_state,
)
from private_client_graph.research.provider import TokenUsage
from private_client_graph.research.retained_inputs import value_digest

from .contracts import EXPANDED_CODING_CALLS, EXPANDED_CODING_INPUT, EXPANDED_CODING_OUTPUT, FRONTIER_CODING_MODEL
from .contracts import CODING_CALLS, CODING_OUTPUT, CODING_RELAY_INPUT, NATIVE_CODING_CALLS, CodingProfile, Commit, Contract, Digest

Phase = Literal['coding', 'parent', 'candidate']
BASELINE = '718b66243a584b9af931bc4846e289cab2a708ae'
IMAGE = '69e6f2c9b64d50563daa9d10d72a90a759aaca5b4880ef2231745d575eed23c2'
INPUT_LIMIT = 32_768
CASE_COUNT = 3
_PACKAGE = Path(__file__).resolve().parent


def runtime_commitments() -> tuple[str, str]:
    """Commit to the exact owner-side contract and runner code."""
    contract = sha256((_PACKAGE / 'live_contract.py').read_bytes()).hexdigest()
    code = value_digest({path.name: sha256(path.read_bytes()).hexdigest() for path in _PACKAGE.glob('*.py')})
    return contract, code


class Allowance(Contract):
    model: str
    calls: int
    input_limit: int = INPUT_LIMIT
    output_limit: int
    input_rate: Decimal
    output_rate: Decimal
    cached_rate: Decimal

    def usd(self, usage: TokenUsage) -> Decimal:
        assert usage.input_tokens is not None and usage.output_tokens is not None
        cached = usage.cached_tokens or 0
        return ((usage.input_tokens - cached) * self.input_rate + cached * self.cached_rate
                + usage.output_tokens * self.output_rate) / 1_000_000

    @property
    def reserve_usd(self) -> Decimal:
        return self.usd(TokenUsage(input_tokens=self.input_limit, output_tokens=self.output_limit))


def allowance(phase: Phase, coding_profile: CodingProfile | None = None, *, expanded_context: bool = False,
              coding_model: str | None = None) -> Allowance:
    if coding_model is not None:
        if coding_model != FRONTIER_CODING_MODEL or phase != 'coding' or coding_profile != 'native-v1' or not expanded_context:
            raise ValueError('The frontier model is authorized only for expanded native-v1 coding')
        # Reserve the cost of writing the entire input at the highest cache tariff.
        return Allowance(model=coding_model, calls=EXPANDED_CODING_CALLS, input_limit=EXPANDED_CODING_INPUT,
                         output_limit=EXPANDED_CODING_OUTPUT, input_rate=Decimal('8'),
                         output_rate=Decimal('20'), cached_rate=Decimal('0.20'))
    if phase == 'coding':
        if expanded_context:
            if coding_profile != 'native-v1':
                raise ValueError('Expanded context requires native-v1 coding')
            return Allowance(model='deepseek-v4-pro', calls=EXPANDED_CODING_CALLS, input_limit=EXPANDED_CODING_INPUT,
                             output_limit=EXPANDED_CODING_OUTPUT, input_rate=Decimal('1.32'),
                             output_rate=Decimal('3.96'), cached_rate=Decimal('0.044'))
        calls = NATIVE_CODING_CALLS if coding_profile == 'native-v1' else CODING_CALLS if coding_profile else 12
        return Allowance(model='deepseek-v4-pro', calls=calls,
                         input_limit=CODING_RELAY_INPUT if coding_profile else INPUT_LIMIT,
                         output_limit=CODING_OUTPUT if coding_profile else 4096, input_rate=Decimal('1.32'),
                         output_rate=Decimal('3.96'), cached_rate=Decimal('0.044'))
    return Allowance(model='deepseek-flash', calls=CASE_COUNT if phase == 'parent' else 2 * CASE_COUNT,
                     output_limit=2048, input_rate=Decimal('0.30'), output_rate=Decimal('1.20'),
                     cached_rate=Decimal('0.006'))


PHASES: tuple[Phase, ...] = ('coding', 'parent', 'candidate')
ATTEMPT_CEILING = 21
USD_CEILING = Decimal('1.00')


class LivePlan(Contract):
    baseline: Commit = BASELINE
    image: Digest = IMAGE
    snapshot: Digest
    synthetic_cases: tuple[str, str, str]
    implementation_sha256: Digest
    independent_contract_sha256: Digest
    run_code_sha256: Digest

    @model_validator(mode='after')
    def pilot_only(self):
        if self.baseline != BASELINE or self.image != IMAGE or len(set(self.synthetic_cases)) != CASE_COUNT:
            raise ValueError('The pilot requires the sealed baseline, pinned image and three distinct Cases')
        if sum(allowance(phase).calls for phase in PHASES) > ATTEMPT_CEILING or maximum_usd() > USD_CEILING:
            raise ValueError('The approved ceiling cannot cover the paired experiment')
        return self

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def maximum_usd() -> Decimal:
    return sum((allowance(phase).calls * allowance(phase).reserve_usd for phase in PHASES), Decimal(0))


class Approval(Contract):
    plan_sha256: Digest
    owner_reference: str = Field(min_length=1, max_length=200)


class LiveLedger:
    coding_profile = None

    def __init__(self, root: Path, plan: LivePlan):
        from .implementation import private_root

        self.root = private_root(root)
        recorded = LivePlan.model_validate_json((self.root / 'plan.json').read_bytes())
        approval = Approval.model_validate_json((self.root / 'approval.json').read_bytes())
        if recorded != plan or approval.plan_sha256 != plan.digest:
            raise ValueError('Owner authorization must bind the exact live plan')
        self.plan = plan
        self.authorities = json.loads((self.root / 'phase-authorities.json').read_bytes())

    @classmethod
    def authorize(cls, root: Path, plan: LivePlan, approval: Approval):
        """Record a prior, explicit owner decision before creating any call authority."""
        if approval.plan_sha256 != plan.digest or not approval.owner_reference.strip():
            raise ValueError('Explicit owner approval of this exact plan is required')
        from .implementation import private_root

        root = private_root(root)
        write_json_once(root / 'plan.json', plan.model_dump(mode='json'))
        write_json_once(root / 'approval.json', approval.model_dump(mode='json'))
        initialize_task(root, 'RSI live feasibility')
        phases = {
            phase: authorize_external_invocation(
                root, purpose=f'RSI exact feasibility {phase}', task_cap=ATTEMPT_CEILING,
                invocation_cap=allowance(phase).calls, approval_reference=approval.owner_reference,
            )['authorization'] for phase in PHASES
        }
        write_json_once(root / 'phase-authorities.json', phases)
        return cls(root, plan)

    def verify_runtime(self) -> None:
        if runtime_commitments() != (self.plan.independent_contract_sha256, self.plan.run_code_sha256):
            raise ValueError('The approved independent contract or runner code changed')

    def begin(self, phase: Phase) -> None:
        self.verify_runtime()
        write_json_once(self.root / f'{phase}-launch.json', {'plan': self.plan.digest, 'phase': phase})

    def reserve(self, phase: Phase, request: dict) -> str:
        self.verify_runtime()
        if not (self.root / f'{phase}-launch.json').is_file() or (self.root / 'stop.json').exists():
            raise BudgetExceeded('The approved phase is closed')
        attempt = uuid4().hex
        authority = self.authorities[phase]
        if not reserve_external_attempt(self.root, authorization=authority, attempt_id=attempt):
            raise BudgetExceeded('Attempt already reserved')
        self._write(attempt, 'request', {'phase': phase, 'request': request,
                     'maximum_usd': str(allowance(phase).reserve_usd), 'sha256': value_digest(request)})
        return attempt

    @contextmanager
    def serial_dispatch(self):
        # This lock is separate from the PCG reservation lock. It orders stop decisions
        # against the next request, including workers from separate owner processes.
        with task_lock(self.root):
            yield

    def finish(self, phase: Phase, attempt: str, *, outcome: Literal['completed', 'failed', 'uncertain'],
               usage: TokenUsage | None = None, response_sha256: str | None = None) -> None:
        finish_external_attempt(self.root, authorization=self.authorities[phase], attempt_id=attempt,
                                outcome=outcome, usage=usage, artifact_sha256=response_sha256)
        self._write(attempt, 'receipt', {'outcome': outcome, 'usage': usage.model_dump() if usage else None,
                    'phase': phase, 'peak_usd': str(allowance(phase).usd(usage)) if usage else None,
                    'response_sha256': response_sha256})

    def stop(self, reason: str) -> None:
        path = self.root / 'stop.json'
        if not path.exists():
            write_json_once(path, {'reason': reason})

    def verify_deliveries(self, deliveries: dict[Phase, list[str]]) -> None:
        for phase in PHASES:
            invocation = self.root / 'external-invocations' / self.authorities[phase] / 'attempts'
            started = {path.name.removesuffix('.started.json') for path in invocation.glob('*.started.json')}
            reported = deliveries[phase]
            if started != set(reported) or len(started) != len(reported):
                raise ValueError('The execution reports do not reconcile with the reserved provider attempts')
            for identity in started:
                path = self.root / 'receipts'
                finished = json.loads((invocation / f'{identity}.finished.json').read_bytes())
                receipt = json.loads((path / f'{identity}.receipt.json').read_bytes())
                response = json.loads((path / f'{identity}.response.json').read_bytes())
                digest = sha256(response['body'].encode()).hexdigest()
                if (receipt['phase'] != phase or finished['outcome'] != 'completed'
                        or receipt['usage'] != finished['usage']
                        or digest != receipt['response_sha256'] or digest != finished['artifact_sha256']):
                    raise ValueError('The provider response or usage receipt failed reconciliation')

    def summary(self) -> dict:
        task = read_task(self.root)
        ldg = Path(task['ledger'])
        with task_lock(ldg):
            reserved = task_state(ldg)['used']
        receipts = [json.loads(path.read_bytes()) for path in (self.root / 'receipts').glob('*.receipt.json')]
        known = [row for row in receipts if row['usage'] is not None]
        return {'attempts': reserved, 'receipted_attempts': len(receipts), 'usage_reconciled': len(known) == reserved,
                'reported_input_tokens': sum(row['usage']['input_tokens'] for row in known),
                'reported_output_tokens': sum(row['usage']['output_tokens'] for row in known),
                'peak_usd_from_reported_usage': str(sum((Decimal(row['peak_usd']) for row in known), Decimal(0))),
                'approved_ceiling_usd': str(USD_CEILING), 'maximum_reserved_usd': str(maximum_usd())}

    def _write(self, attempt: str, kind: str, value: dict) -> None:
        write_json_once(self.root / 'receipts' / f'{attempt}.{kind}.json', value)
