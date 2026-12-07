"""Run owner regression and intervention checks against a sealed candidate."""
import json
from pathlib import Path
import subprocess
from time import monotonic
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.source import Source

from .contracts import Commit, Contract, Digest
from .execution import Admission, execute
from .git_store import git
from .live_contract import check_retry_contract, substitute_extraction
from .sandbox import OutputLimit, Pipe, isolated, write_input

_TIMEOUT = 120
_SCENARIO_TIMEOUT = 20
_MAX_ANALYSES = 16
_MAX_COMPLETIONS = 3
_RETRY_SCENARIOS = {'empty_then_supported', 'empty_twice', 'supported_first', 'invalid_first'}
ScenarioKey = Annotated[str, StringConstraints(pattern=r'^[a-z][a-z0-9_]{0,63}$')]


class AcceptanceScenario(Contract):
    sources: tuple[Source, ...] = Field(min_length=1, max_length=16)
    responses: tuple[tuple[dict, ...], ...] = Field(max_length=8)
    outcome: Literal['scored', 'validation_failure', 'parse_failure']
    prediction: SourcedExtractionResult | None = None
    maximum_calls: int | None = Field(default=None, ge=1, le=8, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def require_expected_prediction(self):
        if (self.outcome == 'scored') != (self.prediction is not None):
            raise ValueError('A scored acceptance scenario requires an expected prediction')
        if self.maximum_calls is not None and not 0 < len(self.responses) <= self.maximum_calls:
            raise ValueError('Flexible acceptance requires a repeatable response within its call ceiling')
        return self


class TestAuthority(Contract):
    baseline: Commit
    baseline_tree: Commit
    regression_tests: int = Field(ge=1)
    acceptance: (
        Annotated[dict[ScenarioKey, AcceptanceScenario], Field(min_length=1, max_length=12)]
        | Literal['retry_pilot']
    )

    @property
    def scenarios(self) -> set[str]:
        return _RETRY_SCENARIOS if self.acceptance == 'retry_pilot' else set(self.acceptance)


class ApplicationRegression(Contract):
    baseline: Commit
    baseline_tree: Commit
    candidate: Commit
    image: Digest
    exit_code: int
    passed_tests: int = Field(ge=0)


class IndependentAcceptance(Contract):
    scenarios: dict[str, bool]


class CheckUnavailable(Contract):
    error: str


class TrustedTestReceipt(Contract):
    commitment: Digest
    target: Admission
    application: ApplicationRegression | CheckUnavailable
    acceptance: IndependentAcceptance | CheckUnavailable

    def verify_scope(self, authority: TestAuthority, commitment: Digest, target: Admission) -> None:
        if self.commitment != commitment or self.target != target:
            raise ValueError('Trusted tests differ from the committed implementation runtime')
        application, acceptance = self.application, self.acceptance
        if isinstance(application, ApplicationRegression) and (
                application.baseline != authority.baseline or application.baseline_tree != authority.baseline_tree
                or application.candidate != target.candidate or application.image != target.image):
            raise ValueError('Trusted application regression differs from the committed suite or runtime')
        if isinstance(acceptance, IndependentAcceptance) and set(acceptance.scenarios) != authority.scenarios:
            raise ValueError('Independent acceptance differs from the committed scenarios')

    def admitted(self, authority: TestAuthority, commitment: Digest, target: Admission) -> bool:
        self.verify_scope(authority, commitment, target)
        application, acceptance = self.application, self.acceptance
        return (isinstance(application, ApplicationRegression) and application.exit_code == 0
                and application.passed_tests == authority.regression_tests
                and isinstance(acceptance, IndependentAcceptance) and all(acceptance.scenarios.values()))


def verification_seconds(authority: TestAuthority) -> int:
    return _TIMEOUT + _SCENARIO_TIMEOUT * len(authority.scenarios)


def check_baseline(repository: Path, authority: TestAuthority) -> None:
    tree = git(repository, 'rev-parse', f'{authority.baseline}^{{tree}}').decode().strip()
    if tree != authority.baseline_tree:
        raise ValueError('The trusted application suite differs from the committed baseline tree')


def run_trusted_tests(repository: Path, authority: TestAuthority, commitment: Digest,
                      target: Admission) -> TrustedTestReceipt:
    check_baseline(repository, authority)
    if git(repository, 'rev-parse', f'{target.candidate}^{{tree}}').decode().strip() != target.tree:
        raise ValueError('Candidate differs from its sealed tree')
    application: ApplicationRegression | CheckUnavailable
    acceptance: IndependentAcceptance | CheckUnavailable
    try:
        application = _regress_application(repository, authority, target)
    except (ValueError, OSError, subprocess.SubprocessError, OutputLimit) as error:
        application = CheckUnavailable(error=type(error).__name__)
    try:
        acceptance = _check_acceptance(repository, authority, target)
    except (ValueError, OSError, subprocess.SubprocessError, OutputLimit) as error:
        acceptance = CheckUnavailable(error=type(error).__name__)
    return TrustedTestReceipt(commitment=commitment, target=target, application=application, acceptance=acceptance)


def _check_acceptance(repository: Path, authority: TestAuthority, target: Admission) -> IndependentAcceptance:
    if authority.acceptance == 'retry_pilot':
        scenarios = check_retry_contract(repository, target)['scenarios']
    else:
        scenarios = {name: _passed_scenario(repository, target, scenario)
                     for name, scenario in authority.acceptance.items()}
    return IndependentAcceptance(scenarios=scenarios)


def _passed_scenario(repository: Path, target: Admission, scenario: AcceptanceScenario) -> bool:
    responses = iter(scenario.responses)
    maximum = scenario.maximum_calls if scenario.maximum_calls is not None else len(scenario.responses)

    def complete(request):
        if scenario.maximum_calls is None:
            rows = next(responses)
        else:
            rows = next(responses, scenario.responses[-1])
        return substitute_extraction(request, list(rows))

    result = execute(repository, target, list(scenario.sources), 'deepseek-flash', maximum, monotonic() + _SCENARIO_TIMEOUT, complete)
    used = len(result.exchanges)
    calls_match = used <= maximum if scenario.maximum_calls is not None else used == maximum
    return (result.outcome == scenario.outcome and result.prediction == scenario.prediction
            and calls_match and all(exchange.disposition == 'substituted' for exchange in result.exchanges))


def _regress_application(repository: Path, authority: TestAuthority,
                         admission: Admission) -> ApplicationRegression:
    """Hold baseline files read-only and execute the candidate in distinct containers."""
    deadline = monotonic() + _TIMEOUT
    with isolated(repository, authority.baseline, f'sha256:{admission.image}') as sandbox:
        with sandbox.exec(*_command('test_driver.py'), interactive=True, stderr=subprocess.DEVNULL) as driver:
            try:
                code, passed = _run_suite(repository, admission, driver, deadline)
            finally:
                if driver.poll() is None:
                    driver.kill()
    return ApplicationRegression(baseline=authority.baseline, baseline_tree=authority.baseline_tree,
                                 candidate=admission.candidate, image=admission.image, exit_code=code,
                                 passed_tests=passed)


def _run_suite(repository, admission, driver, deadline) -> tuple[int, int]:
    owner_output = Pipe(driver.stdout, deadline)
    for count in range(_MAX_ANALYSES + 1):
        record = _read(owner_output)
        if record.get('kind') == 'report' and set(record) == {'kind', 'exit_code', 'passed'}:
            if type(record['exit_code']) is not int or type(record['passed']) is not int:
                raise ValueError('Invalid owner-side pytest report')
            if owner_output.line() or driver.wait(timeout=max(0, deadline - monotonic())):
                raise ValueError('Owner pytest runner did not complete normally')
            return record['exit_code'], record['passed']
        if record.get('kind') != 'analyze' or set(record) != {'kind', 'sources'}:
            raise ValueError('Invalid owner-side analyze request')
        if count == _MAX_ANALYSES:
            break
        try:
            with isolated(repository, admission.candidate, f'sha256:{admission.image}') as sandbox:
                with sandbox.exec(*_command('test_worker.py'), interactive=True, stderr=subprocess.DEVNULL) as worker:
                    try:
                        observation = _observe(driver, owner_output, worker, record['sources'], deadline)
                    finally:
                        if worker.poll() is None:
                            worker.kill()
        except (ValueError, TimeoutError, subprocess.SubprocessError, OSError, OutputLimit):
            # A malformed or failed worker is an assertion failure in the owner suite.
            observation = {'kind': 'protocol_failure'}
        _send(driver, observation, deadline)
    raise ValueError('Too many application regression calls')


def _observe(driver, owner_output, worker, sources, deadline) -> dict:
    _send(worker, {'sources': sources}, deadline)
    output = Pipe(worker.stdout, deadline)
    for count in range(_MAX_COMPLETIONS + 1):
        packet = _read(output)
        kind = packet.get('kind')
        if kind == 'complete' and set(packet) == {'kind', 'body'} and isinstance(packet['body'], dict):
            if (count == _MAX_COMPLETIONS or packet['body'].get('model') != 'deepseek-flash'
                    or packet['body'].get('stream') is True):
                raise ValueError('Candidate exceeded the substituted application model scope')
            _send(driver, packet, deadline)
            reply = _read(owner_output)
            if reply.get('kind') != 'response' or set(reply) != {'kind', 'response'}:
                raise ValueError('Invalid owner fixture response')
            _send(worker, reply, deadline)
            continue
        if not _terminal(packet):
            raise ValueError('Candidate emitted an unsupported application observation')
        worker.stdin.close()
        if output.line() or worker.wait(timeout=max(0, deadline - monotonic())):
            raise ValueError('Candidate emitted extra records or exited abnormally')
        return packet
    raise ValueError('Too many application model calls')


def _terminal(packet: dict) -> bool:
    kind = packet.get('kind')
    if kind == 'analyzed':
        return set(packet) == {'kind', 'extraction', 'state'}
    return kind == 'error' and set(packet) == {'kind', 'error'} and packet['error'] in ('validation', 'runtime')


def _command(filename: str) -> tuple[str, ...]:
    source = Path(__file__).with_name(filename).read_text()
    return ('/opt/venv/bin/python', '-I', '-c', "import sys; sys.path.insert(0, '/seed')\n" + source)


def _send(process, packet: dict, deadline: float) -> None:
    write_input(process.stdin, json.dumps(packet).encode() + b'\n', deadline)


def _read(pipe: Pipe) -> dict:
    record = json.loads(pipe.line())
    if not isinstance(record, dict):
        raise ValueError('Expected a JSON object')
    return record
