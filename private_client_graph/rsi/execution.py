"""Execute only candidate code with ordered Sources and a bounded substitute."""
from collections.abc import Callable
import json
from pathlib import Path
import subprocess
from time import monotonic
from typing import Any, Literal

from pydantic import Field, ValidationError

from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.source import Source
from private_client_graph.research.retained_inputs import value_digest

from .contracts import Commit, Contract, Digest, Resources
from .sandbox import OutputLimit, Pipe, isolated, write_input
from .provisioning.model_assets import StagedModelAssets

Completion = Callable[[dict[str, Any]], dict[str, Any]]
LocalSearch = Callable[[dict[str, Any]], list[dict[str, Any]]]


class Admission(Contract):
    candidate: Commit
    parent: Commit | None
    tree: Commit
    image: Digest
    implementation_attempt: str | None = None
    package_profile_sha256: Digest | None = Field(default=None, exclude_if=lambda value: value is None)
    package_profile_test_sha256: Digest | None = Field(default=None, exclude_if=lambda value: value is None)


class EvaluationRequest(Contract):
    candidate: Commit
    snapshot: Digest
    resources: Resources
    model: str = Field(default='deepseek-flash', pattern=r'^[a-z0-9.-]{1,60}$')


class Exchange(Contract):
    request: dict[str, Any]
    response: dict[str, Any] | None = None
    disposition: Literal['substituted', 'declined', 'provider_error']


Outcome = Literal['scored', 'validation_failure', 'provider_failure', 'parse_failure', 'execution_failure', 'uncertain']


class Observation(Contract):
    sources_sha256: Digest
    prediction: SourcedExtractionResult | None = None
    outcome: Outcome
    exchanges: tuple[Exchange, ...]
    paid_calls: int = Field(default=0, ge=0)
    expenditure_usd: Literal[0] | None = 0
    provider_attempts: tuple[str, ...] = Field(default=(), exclude_if=lambda items: not items)


def execute(repository: Path, admission: Admission, sources: list[Source], model: str,
            remaining_calls: int, deadline: float, provider: Completion, *,
            model_assets: StagedModelAssets | None = None, vector_search: LocalSearch | None = None,
            classify_process_exit: bool = False) -> Observation:
    source_payload = [item.model_dump(mode='json') for item in sources]
    commitment = value_digest(source_payload)
    exchanges: list[Exchange] = []
    outcome: Outcome = 'validation_failure'
    prediction = None
    try:
        with _candidate_sandbox(repository, admission, model_assets) as sandbox:
            with sandbox.exec('python', '-m', 'private_client_graph.candidate', interactive=True,
                              stderr=subprocess.DEVNULL) as process:
                try:
                    prediction = _conversation(process, source_payload, model, remaining_calls, provider,
                                               exchanges, deadline, vector_search)
                    build_canonical_state(prediction.relationships, sources=sources)
                    outcome = 'scored'
                finally:
                    if process.poll() is None:
                        process.kill()
    except (TimeoutError, subprocess.TimeoutExpired, OutputLimit):
        outcome = 'uncertain'
    except (BrokenPipeError, subprocess.CalledProcessError) as error:
        if exchanges and exchanges[-1].disposition != 'substituted':
            outcome = 'provider_failure'
        elif classify_process_exit and isinstance(error, subprocess.CalledProcessError) and error.cmd == 'candidate worker':
            outcome = 'execution_failure'
        else:
            outcome = 'uncertain'
    except (ValidationError, json.JSONDecodeError):
        outcome = 'parse_failure'
    except ValueError:
        outcome = 'validation_failure'
    return Observation(sources_sha256=commitment, prediction=prediction if outcome == 'scored' else None,
                       outcome=outcome, exchanges=tuple(exchanges))


def _candidate_sandbox(repository: Path, admission: Admission, model_assets: StagedModelAssets | None):
    image = f'sha256:{admission.image}'
    if model_assets is None:
        return isolated(repository, admission.candidate, image)
    return isolated(repository, admission.candidate, image, model_assets=model_assets)


def _conversation(process: subprocess.Popen, sources: list[dict], model: str, cap: int,
                  provider: Completion, exchanges: list[Exchange], deadline: float,
                  vector_search: LocalSearch | None = None) -> SourcedExtractionResult:
    assert process.stdout is not None and process.stdin is not None
    _send(process, {'sources': sources}, deadline)
    output = Pipe(process.stdout, deadline)
    prediction = None
    while line := output.line():
        packet = json.loads(line)
        if not isinstance(packet, dict) or prediction is not None:
            raise ValueError('Expected one terminal candidate prediction')
        if set(packet) == {'kind', 'body'} and packet['kind'] == 'complete' and isinstance(packet['body'], dict):
            exchange = _completion(packet['body'], model, cap - len(exchanges), provider)
            exchanges.append(exchange)
            if exchange.disposition != 'substituted':
                raise subprocess.CalledProcessError(1, 'candidate model request declined')
            _send(process, {'response': exchange.response}, deadline)
        elif set(packet) == {'kind', 'body'} and packet['kind'] == 'vector_search':
            if vector_search is None or not isinstance(packet['body'], dict):
                raise ValueError('Vector service is outside the case authority')
            _send(process, {'hits': vector_search(packet['body'])}, deadline)
        elif set(packet) == {'kind', 'prediction'} and packet['kind'] == 'prediction':
            prediction = SourcedExtractionResult.model_validate(packet['prediction'])
            process.stdin.close()
        else:
            raise ValueError('Candidate emitted an unsupported protocol record')
    if process.wait(timeout=max(0, deadline - monotonic())):
        raise subprocess.CalledProcessError(process.returncode, 'candidate worker')
    if prediction is None:
        raise ValueError('Candidate exited without a prediction')
    return prediction


def _completion(body: dict, model: str, remaining: int, provider: Completion) -> Exchange:
    if remaining <= 0 or body.get('model') != model or body.get('stream') is True:
        return Exchange(request=body, disposition='declined')
    try:
        response = provider(body)
    except Exception:
        return Exchange(request=body, disposition='provider_error')
    return Exchange(request=body, response=response, disposition='substituted')


def _send(process: subprocess.Popen, packet: dict, deadline: float) -> None:
    assert process.stdin is not None
    write_input(process.stdin, json.dumps(packet, ensure_ascii=False).encode() + b'\n', deadline)
