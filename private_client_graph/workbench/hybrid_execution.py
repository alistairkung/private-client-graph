"""Operator-frozen Hybrid treatments using normal Workbench invocation approval."""
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from private_client_graph.extraction.evidence_completeness import COMPLETENESS_INPUT_LIMIT, COMPLETENESS_OUTPUT_LIMIT
from private_client_graph.research.artifacts import Bundle, checksum
from private_client_graph.research.digests import value_digest
from private_client_graph.research.evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, EvaluationMode, flash_peak_pricing
from private_client_graph.research.execution import Provider
from private_client_graph.research.fixtures import ROOT
from private_client_graph.research.hybrid_children import HybridCompleteness, HybridPruning, graph_authority
from private_client_graph.research.hybrid_origin import HybridOrigin, load_hybrid_origin
from private_client_graph.research.live_accounting import validate_authorization
from private_client_graph.research.plan import Pricing
from private_client_graph.research.provider import json_request_envelope
from private_client_graph.research.retained_graph import (
    GraphExecution, canary_digest, execute_authorized_graph, freeze_graph_plan, replay_authorized_graph,
)
from private_client_graph.research.retained_graph_plan import (
    HYBRID_CANARY, GraphModelAllowance, HybridAdmission, RetainedGraphPlan,
)
from .benchmark_v4 import load_private_workload, run_pricing
from .execution_contracts import FrozenPlan, LiveApproval, Preview, Proposal
from .hybrid_continuation import remainder_binding
from .planning import live_budget, publish_plan, require_live


class HybridInventory(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    parent_path: str
    reference: RetainedGraphPlan
    pricing: Pricing
    revision: str
    provider_context_tokens: Literal[1048576] = AGENT_INPUT_LIMIT
    output_tokens: int
    slots: tuple[GraphModelAllowance, ...]


class HybridProposal(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    execution_authorized: Literal[False] = False
    original_matrix_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    benchmark_scope_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    inventories: tuple[HybridInventory, HybridInventory, HybridInventory, HybridInventory]

    @model_validator(mode='after')
    def validate_arms(self) -> 'HybridProposal':
        arms = {(item.reference.parent_run_id, item.reference.parent_manifest_digest) for item in self.inventories}
        if (len(arms) != 2 or len({item.revision for item in self.inventories}) != 1
                or any({item.reference.capability for item in self.inventories if item.reference.parent_run_id == parent}
                       != {HybridPruning.name, HybridCompleteness.name} for parent, _ in arms)):
            raise ValueError('A Hybrid proposal needs both independent treatments in both arms')
        return self

    @property
    def canary_task_cap(self) -> int:
        return sum(slot.phase == 'canary' for item in self.inventories for slot in item.slots)

    @property
    def remainder_task_cap(self) -> int:
        return sum(len(item.slots) for item in self.inventories)


def load_origin(parent: Path, capability: str) -> HybridOrigin:
    return load_hybrid_origin(parent, load_private_workload(), workers=graph_authority(capability).requires_workers)


def prepare(parent: Path, capability: str) -> HybridInventory:
    """Form request commitments and the approved JSON-mode input allowances offline."""
    if parent.absolute() != parent.resolve():
        raise ValueError('Hybrid parent custody must use a canonical path')
    authority = graph_authority(capability)
    origin = load_origin(parent.absolute(), capability)
    reference = freeze_graph_plan(origin, authority)
    input_limit, output_limit = ((AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT) if capability == HybridPruning.name
                                 else (COMPLETENESS_INPUT_LIMIT, COMPLETENESS_OUTPUT_LIMIT))
    slots = []
    for condition, frozen in zip(origin.conditions, reference.conditions, strict=True):
        for step in frozen.steps:
            if step.kind != 'model':
                continue
            allowance = input_limit if step.predecessors else json_request_envelope(
                authority.request(step, condition, {}, reference.settings))
            if allowance > input_limit:
                raise ValueError('Initial Hybrid request exceeds the operation input limit')
            slots.append(GraphModelAllowance(condition=condition.id, operation=step.id, request_envelope_bytes=allowance))
    return HybridInventory(parent_path=str(parent.resolve()), reference=reference, pricing=flash_peak_pricing(run_pricing()),
                           revision=_revision(), output_tokens=output_limit, slots=tuple(slots))


def freeze(root: Path, inventory: HybridInventory, *, proposal_digest: str, canary_task_cap: int,
           remainder_task_cap: int, evaluation_mode: EvaluationMode = 'semantic',
           judge_attempt_limit: int | None = None, judge_prompt_sha256: str | None = None) -> FrozenPlan:
    """Create immutable execution records with zero new spending authority."""
    budget = live_budget(root)
    if inventory != prepare(Path(inventory.parent_path), inventory.reference.capability):
        raise ValueError('Reviewed Hybrid inventory differs from verified executable inputs')
    if canary_task_cap < budget.cap or canary_task_cap <= budget.used:
        raise ValueError('Hybrid canary task ceiling must fit current task authority and usage')
    reference = inventory.reference
    stage = None
    if evaluation_mode == 'semantic':
        from .run_planning import benchmark_evidence_stage
        roster = load_private_workload().roster
        if tuple(row.id for row in reference.conditions) != tuple(row.id for row in roster.inputs):
            raise ValueError('Canonical evaluation requires the full frozen Benchmark v4 roster')
        stage = benchmark_evidence_stage(roster.sha256, inventory.pricing, limit=judge_attempt_limit,
                                         prompt_sha256=judge_prompt_sha256)
        remainder_task_cap = max(remainder_task_cap, budget.used + reference.maximum_attempts + stage.judge_calls)
        if remainder_task_cap > 10_000:
            raise ValueError('Combined Hybrid proposal exceeds the task ceiling')
    elif judge_attempt_limit is not None or judge_prompt_sha256 is not None:
        raise ValueError('The exact-only diagnostic has no judge options')
    admission = HybridAdmission(parent_path=inventory.parent_path, proposal_digest=proposal_digest,
        revision=inventory.revision, canary_task_cap=canary_task_cap, remainder_task_cap=remainder_task_cap,
        provider_context_tokens=inventory.provider_context_tokens, output_tokens=inventory.output_tokens, slots=inventory.slots)
    plan = RetainedGraphPlan.model_validate({**reference.model_dump(mode='json'), 'kind': 'live_experiment',
        'admission': admission, 'task_id': budget.task_id, 'pricing': inventory.pricing,
        'evidence_stage': stage, 'reviewed_commit': inventory.revision})
    initial_cap = plan.maximum_attempts if stage else len(plan.phase_slots('canary'))
    ids = [row.id for row in reference.conditions]
    proposal = Proposal(input_ids=ids, execution_mode='live', retained_run_id=reference.parent_run_id,
        invocation_cap=min(initial_cap, 38), task_call_cap=remainder_task_cap if stage else canary_task_cap,
        temperature=reference.settings.temperature,
        timeout_seconds=reference.settings.timeout_seconds)
    reviewed = Preview(proposal=proposal, inputs=[], extraction_call_maximum=0, resolution_call_maximum=0,
        matrix_call_maximum=plan.maximum_attempts, planned_observations=len(ids), invocation_cap=initial_cap,
        maximum_cost_usd=float(plan.maximum_usd(admission.slots)), task_id=budget.task_id, task_label=budget.label,
        task_paid_usage=budget.used, task_paid_allowance=budget.cap, task_paid_remaining=budget.remaining,
        cost_reason='Hybrid graph stages only. Canary and remainder require separate durable approvals.')
    identity = value_digest([budget.task_id, reference.parent_run_id, reference.capability, proposal_digest])[:32]
    if stage:
        reviewed.evidence_call_maximum = stage.judge_calls
        reviewed.total_call_maximum = plan.maximum_attempts + stage.judge_calls
        reviewed.graph_maximum_usd = str(stage.graph_max_usd(plan.maximum_attempts, admission.output_tokens))
        reviewed.judge_maximum_usd = str(stage.judge_max_usd)
        reviewed.judge_provider_context_tokens = stage.judge_context_tokens
        reviewed.maximum_cost_usd = float(stage.maximum_usd(plan.maximum_attempts, admission.output_tokens))
        reviewed.cost_reason = 'One approval covers both graph phases and canonical evaluation, subject to the canary gate.'
        identity = value_digest([identity, stage.model_dump(mode='json')])[:32]
    return publish_plan(root, identity, plan, reviewed)


def review_approval(bundle: Bundle, approval: LiveApproval) -> dict:
    plan, admission = _binding(bundle)
    _require_current_pricing(plan)
    if plan.evidence_stage:
        if (approval.hybrid_phase is not None or approval.hybrid_remainder_binding_sha256 is not None
                or approval.task_cap != admission.remainder_task_cap or approval.continuation):
            raise ValueError('Approve the original combined Benchmark Run')
        replay(bundle)
        return {'hybrid_phase': 'combined', 'hybrid_usd_ceiling': str(plan.maximum_usd(admission.slots))}
    if approval.hybrid_phase is None or approval.task_cap != admission.task_cap(approval.hybrid_phase):
        raise ValueError('Approve a specific Hybrid phase and the frozen task ceiling')
    verified = replay(bundle)
    phase = approval.hybrid_phase
    details: dict = {'hybrid_phase': phase, 'hybrid_usd_ceiling': str(plan.maximum_usd(plan.phase_slots(phase)))}
    binding = None
    if approval.hybrid_remainder_binding_sha256 is not None or admission.revision != _revision():
        if phase != 'remainder' or not approval.continuation:
            raise ValueError('The research binding requires explicit Hybrid remainder continuation')
        binding = remainder_binding(bundle)
        if approval.hybrid_remainder_binding_sha256 != value_digest(binding):
            raise ValueError('Approval differs from the reviewed Hybrid remainder binding')
        details['hybrid_remainder_binding'] = binding
    if phase == 'remainder':
        details['hybrid_canary_digest'] = canary_digest(bundle)
        unavailable = [result.sample_id for result in verified.results
                       if result.sample_id in HYBRID_CANARY and result.state is None]
        if unavailable and (binding is None or unavailable != binding['canary_unavailable']):
            raise ValueError('The Hybrid canary has newly unavailable graphs')
    if any(row['status'] == 'uncertain' for row in bundle.attempts()):
        raise ValueError('Inspect the uncertain Hybrid attempt before further execution')
    return details


def replay(bundle: Bundle) -> GraphExecution:
    plan, admission = _binding(bundle)
    return replay_authorized_graph(bundle, load_origin(Path(admission.parent_path), plan.capability),
                                   graph_authority(plan.capability))


def execute(bundle: Bundle, provider: Provider, should_stop: Callable[[], bool]) -> str:
    plan, admission = _binding(bundle)
    _require_current_pricing(plan)
    require_live(bundle.path.parent)
    grant = validate_authorization(bundle)
    binding_digest = grant['request'].get('hybrid_remainder_binding_sha256')
    if binding_digest is not None or grant.get('hybrid_remainder_binding') is not None or admission.revision != _revision():
        binding = remainder_binding(bundle)
        if (grant.get('hybrid_phase') != 'remainder' or grant.get('hybrid_remainder_binding') != binding
                or binding_digest != value_digest(binding)):
            raise ValueError('The durable approval differs from the reviewed Hybrid remainder binding')
    return execute_authorized_graph(bundle, load_origin(Path(admission.parent_path), plan.capability),
                                    graph_authority(plan.capability), provider=provider, should_stop=should_stop)


def _binding(bundle: Bundle) -> tuple[RetainedGraphPlan, HybridAdmission]:
    plan = bundle.plan
    if not isinstance(plan, RetainedGraphPlan) or plan.admission is None:
        raise ValueError('Expected a Workbench Hybrid child')
    if plan.admission.revision != _revision():
        remainder_binding(bundle)
    return plan, plan.admission


def _require_current_pricing(plan: RetainedGraphPlan) -> None:
    if plan.pricing != flash_peak_pricing(run_pricing()):
        raise ValueError('Current pricing differs from the frozen Hybrid proposal')


def _revision() -> str:
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description='Freeze a reviewed Hybrid child for Workbench approval.')
    parser.add_argument('root', type=Path)
    parser.add_argument('proposal', type=Path)
    parser.add_argument('--sha256', required=True, help='SHA-256 of the reviewed proposal')
    parser.add_argument('--parent-run', required=True)
    parser.add_argument('--capability', choices=(HybridPruning.name, HybridCompleteness.name), required=True)
    parser.add_argument('--exact-only', action='store_true', help='Freeze a graph-only diagnostic')
    parser.add_argument('--judge-attempt-limit', type=int)
    parser.add_argument('--judge-prompt-sha256')
    args = parser.parse_args()
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip():
        raise ValueError('Use the clean, reviewed executable revision to freeze a Hybrid child')
    raw = args.proposal.read_bytes()
    if checksum(raw) != args.sha256:
        raise ValueError('Reviewed Hybrid proposal digest differs')
    proposal = HybridProposal.model_validate_json(raw)
    inventory = next((item for item in proposal.inventories if item.reference.parent_run_id == args.parent_run
                      and item.reference.capability == args.capability), None)
    if inventory is None:
        raise ValueError('The requested child is absent from the reviewed proposal')
    root = args.root.resolve()
    if root.stat().st_mode & 0o077:
        raise ValueError('Workbench Hybrid execution requires owner-only artifact custody')
    plan = freeze(root, inventory, proposal_digest=args.sha256, canary_task_cap=proposal.canary_task_cap,
                  remainder_task_cap=proposal.remainder_task_cap,
                  evaluation_mode='exact_only' if args.exact_only else 'semantic',
                  judge_attempt_limit=args.judge_attempt_limit, judge_prompt_sha256=args.judge_prompt_sha256)
    print(plan.model_dump_json(indent=2))


if __name__ == '__main__':
    main()
