"""Version selection at the benchmark tool boundary."""
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, model_validator

from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.semantic_evidence.reporting import report_run
from private_client_graph.workbench.execution_contracts import Command, FrozenPlan, LiveApproval, Preview
from private_client_graph.workbench.planning import open_executable, publish_plan
from private_client_graph.workbench.run_planning import _planned_run
from private_client_graph.workbench.supervisor import start
from private_client_graph.workbench.workspace_contracts import RunConfiguration

from .contracts import Contract, Key
from .evaluation import EvaluationPlan, EvaluationRequest, preflight_evaluation, verify_evaluation
from .storage import locked, private_root, put_record


class V4Request(Contract):
    benchmark: Literal['v4'] = 'v4'
    configuration: RunConfiguration

    @model_validator(mode='after')
    def verify_commitment(self) -> 'V4Request':
        if not self.configuration.benchmark_v4_sha256:
            raise ValueError('Select the exact frozen Benchmark v4 commitment')
        return self


class V5Request(Contract):
    benchmark: Literal['v5'] = 'v5'
    configuration: EvaluationRequest


BenchmarkRequest = Annotated[V4Request | V5Request, Field(discriminator='benchmark')]


class V4Plan(Contract):
    request: V4Request
    preview: Preview
    native: RunPlan

    @property
    def digest(self) -> str:
        return value_digest(self.model_dump(mode='json'))


def preflight_benchmark(root: Path, request: BenchmarkRequest, *,
                        owner_reference: str | None = None) -> V4Plan | EvaluationPlan:
    if isinstance(request, V5Request):
        return preflight_evaluation(root, request.configuration, owner_reference=owner_reference)
    preview, run = _planned_run(request.configuration, root)
    return V4Plan(request=request, preview=preview, native=run)


def submit_v4(root: Path, plan: V4Plan, *, request_key: str) -> FrozenPlan:
    root = private_root(root)
    identity = value_digest(['pcg-v4-tool', TypeAdapter(Key).validate_python(request_key)])[:32]
    with locked(root / '.v4-tool.lock'):
        path = root / identity
        if path.exists():
            bundle, native = open_executable(root, identity)
            put_record(bundle.path / 'v4-tool-binding.json', {'plan_digest': plan.digest})
            return native
        if preflight_benchmark(root, plan.request) != plan:
            raise ValueError('V4 configuration differs from the provider-free preview')
        run = plan.native.model_copy(update={
            'run_id': identity, 'task_id': plan.preview.task_id or f'offline-{identity}',
            'experiment_id': plan.request.configuration.retained_experiment_id,
        })
        native = publish_plan(root, identity, run, plan.preview)
        put_record(path / 'v4-tool-binding.json', {'plan_digest': plan.digest})
        return native


def continue_v4(root: Path, run: str, command: Command, *, approval: LiveApproval | None = None,
                continuation: bool = False):
    return start(root, TypeAdapter(Key).validate_python(run), command,
                 approval=approval, continuation=continuation)


def verify_benchmark_evaluation(root: Path, run: str, *, owner_reference: str | None = None) -> dict:
    run = TypeAdapter(Key).validate_python(run)
    bundle = Bundle.open(private_root(root) / run)
    if not isinstance(bundle.plan, RunPlan):
        raise ValueError('Expected a registered Benchmark Run')
    if bundle.plan.benchmark_v4_sha256:
        return report_run(root, run)
    if bundle.plan.benchmark_v5_sha256:
        return verify_evaluation(root, run, owner_reference=owner_reference).model_dump(mode='json')
    raise ValueError('Run lacks a supported benchmark commitment')
