"""Metrics-only handoff from a verified Benchmark Run to Workbench inspection."""
import re
from math import isfinite
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from private_client_graph.research.agent_designs import AgentDesignLabel
from private_client_graph.research.artifacts import Bundle
from private_client_graph.research.benchmark_v4_operations import BenchmarkStageUsage
from private_client_graph.research.run_plan import RunPlan
from .run_inspection import read_run

RUN_ID = r'[0-9a-f]{32}'


class BenchmarkCostResult(BaseModel):
    model_config = ConfigDict(extra='forbid')
    schema_version: Literal[1] = 1
    run_id: str = Field(pattern=rf'^{RUN_ID}$')
    artifact_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    scope_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    scoring_sha256: str | None = Field(pattern=r'^[0-9a-f]{64}$')
    design: AgentDesignLabel
    qualified_f1: float = Field(ge=0, le=1)
    graphs_published: int = Field(ge=0)
    qualified_conditions: int = Field(gt=0)
    provider: Literal['recorded_usage', 'substituted'] = 'recorded_usage'
    cost: BenchmarkStageUsage

    @model_validator(mode='after')
    def validate_totals(self) -> 'BenchmarkCostResult':
        if self.graphs_published > self.qualified_conditions:
            raise ValueError('Published graph count exceeds the qualified roster')
        cost = self.cost
        if not 0 <= cost.unpriced_attempts <= cost.attempts:
            raise ValueError('Unpriced attempts do not reconcile with the attempt count')
        if cost.estimated_cost is not None and (
                not isfinite(cost.estimated_cost) or cost.estimated_cost < 0 or not cost.currency
                or cost.unpriced_attempts or not cost.attempts):
            raise ValueError('Total cost requires complete usage and pricing')
        return self


def benchmark_cost_result(root: Path, run_id: str, *, substituted: bool = False) -> BenchmarkCostResult:
    if not re.fullmatch(RUN_ID, run_id):
        raise ValueError('Invalid Benchmark Run identity')
    bundle = Bundle.open(root / run_id)
    if not isinstance(bundle.plan, RunPlan) or not bundle.plan.experiment_id:
        raise ValueError('A frozen Workbench Benchmark Run is required')
    run = read_run(root, bundle.plan.experiment_id, run_id)
    summary = run.benchmark_v4
    if (not summary or not summary.qualified or summary.state != 'complete'
            or run.lifecycle not in ('complete', 'failed', 'stopped', 'interrupted')
            or not run.agent_design or not run.pipeline_usage):
        raise ValueError('Cost results require a complete graph roster and a settled Run')
    graph = summary.qualified
    return BenchmarkCostResult(run_id=run.id, artifact_sha256=run.artifact_digest,
        scope_sha256=summary.scope_sha256, scoring_sha256=summary.scoring_sha256,
        design=run.agent_design, qualified_f1=graph.f1, graphs_published=graph.valid_graphs,
        qualified_conditions=graph.inputs, provider='substituted' if substituted else 'recorded_usage',
        cost=run.pipeline_usage.full_pipeline)


def read_ci_cost_results(root: Path) -> list[BenchmarkCostResult]:
    directory = root / 'ci-benchmark-cost'
    if not directory.exists():
        return []
    if directory.is_symlink() or not directory.is_dir() or directory.stat().st_mode & 0o077:
        raise ValueError('CI Benchmark results require a private artifact directory')
    results = []
    for path in sorted(directory.glob('*.json')):
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError('CI Benchmark cost result must be a private regular file')
        result = BenchmarkCostResult.model_validate_json(path.read_bytes())
        if path.stem != result.run_id:
            raise ValueError('CI Benchmark cost result filename differs from its Run ID')
        results.append(result)
    return results
