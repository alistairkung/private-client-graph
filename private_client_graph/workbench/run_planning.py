"""Resolve next-run drafts into immutable, single-configuration executable plans."""
import json
import os
from math import isfinite
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from private_client_graph.research.agent_designs import (
    DENSE_HYBRID_RECONCILIATION, EVIDENCE_COMPLETENESS, EVIDENCE_RECOVERY, HYBRID_RECONCILIATION,
    LEXICAL_DENSE_HYBRID_RECONCILIATION, LOCAL_EMBEDDING_DESIGNS,
    PARALLEL_DISCOVERY_REFLECTOR, RETRIEVED_RECONCILIATION_DESIGNS,
)
from private_client_graph.research.benchmark_v4_discovery_origin import DiscoveryOrigin
from private_client_graph.research.retrieval_contracts import FrozenRetrievalPlan
from private_client_graph.research.artifacts import Bundle, checksum, write_json_once
from .benchmark_v4 import load_private_workload, workload_metadata, run_pricing
from .case_catalog import repository_inputs, frozen_case_metadata
from private_client_graph.research.provider import ModelSettings, RECOVERY_INPUT_LIMIT, RECOVERY_OUTPUT_LIMIT
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.research.inputs import ResearchInput
from private_client_graph.research.plan import Pricing
from private_client_graph.research.evidence_stage import (
    EvidenceStage, AGENT_PEAK_PRICING, JUDGE_PRICING, JUDGE_MODEL, PAIR_EVIDENCE_CONTRACT, PAIR_JUDGE_CALL_LIMIT,
    RELIABILITY_POLICY, AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT, JUDGE_CONTEXT_LIMIT, PAIR_DERIVATION, flash_peak_pricing,
)
from private_client_graph.research.case_metadata import CaseMetadata
from private_client_graph.research.recovery_inputs import RetainedRecoveryLineage
from private_client_graph.research.retained_inputs import RetainedCompletenessLineage, RetainedDiscoveryLineage, RetainedInputLineage
from private_client_graph.extraction.evidence_completeness import COMPLETENESS_INPUT_LIMIT, COMPLETENESS_OUTPUT_LIMIT
from .execution_contracts import FrozenPlan, InputChoice, Preview
from .planning import publish_plan, require_live
from .workspace_contracts import CopyRunDraft, DraftUpdate, FreezeRun, RunConfiguration, RunDraft
from .workspaces import experiment_path, read_experiment, run_is_archived, save_draft, workspace_lock, read_record, write_record


def preview_run(configuration: RunConfiguration, root: Path, *, retrieval_profile: dict | None = None) -> Preview:
    return _planned_run(configuration, root, retrieval_profile=retrieval_profile)[0]


def _planned_run(configuration: RunConfiguration, root: Path, *, run_id: str = 'preview',
                 retrieval_profile: dict | None = None) -> tuple[Preview, RunPlan]:
    configuration = RunConfiguration.model_validate(configuration.model_dump(mode='python'))
    if configuration.agent_design_version is not None:
        raise ValueError('New Reflector Runs require the current contract')
    if (configuration.agent_design_id in LOCAL_EMBEDDING_DESIGNS
            and (configuration.judge_attempt_limit is None or configuration.evaluation_mode == 'exact_only')):
        raise ValueError('Choose an explicit judge attempt allowance and canonical semantic evaluation for local embedding retrieval')
    budget = require_live(root) if configuration.execution_mode == 'live' else None
    settings = ModelSettings(model=configuration.model, temperature=configuration.temperature,
                             timeout_seconds=configuration.timeout_seconds)
    inputs, metadata, lineage = _selected_inputs(configuration, root, settings, budget.task_id if budget else None)
    retrieval: FrozenRetrievalPlan | None = None
    if isinstance(lineage, DiscoveryOrigin):
        if configuration.agent_design_id == LEXICAL_DENSE_HYBRID_RECONCILIATION:
            from private_client_graph.research.lexical_dense_execution import plan_lexical_dense_retrieval

            retrieval = plan_lexical_dense_retrieval(run_id, lineage, settings, retrieval_profile)
        elif configuration.agent_design_id == DENSE_HYBRID_RECONCILIATION:
            from private_client_graph.research.dense_execution import plan_dense_retrieval

            retrieval = plan_dense_retrieval(run_id, lineage, settings, retrieval_profile)
        else:
            from private_client_graph.research.retrieval_run import freeze_retrieval_plan

            retrieval = freeze_retrieval_plan(run_id, lineage, settings)
        lineage = lineage.lineage
    samples = {sample.sample_id: sample for sample in inputs}
    if len(set(configuration.input_ids)) != len(configuration.input_ids) or any(
            identity not in samples for identity in configuration.input_ids):
        raise ValueError('Select distinct repository-owned input identities')
    if configuration.input_mode == 'saved' and configuration.extraction_samples != 1:
        raise ValueError('Saved inputs have fixed extraction identities')

    fresh_samples = (len(configuration.input_ids) * configuration.extraction_samples
                     if configuration.input_mode == 'fresh' else 0)
    design = configuration.benchmark_design() if configuration.benchmark_v4_sha256 else None
    extractions = fresh_samples * (design.workers_per_extraction if design else 1)
    observations = fresh_samples or len(configuration.input_ids)
    resolutions = observations * configuration.resolver_repetitions if configuration.resolver == 'generative' else 0
    recovery = bool(design and design.label.id == EVIDENCE_RECOVERY)
    recovery_flags = lineage.flag_count if isinstance(lineage, RetainedRecoveryLineage) else None
    retained_reviews = lineage.eligible_count if isinstance(lineage, RetainedDiscoveryLineage) else None
    if retrieval is not None:
        retained_reviews = retrieval.maximum_attempts
    reflection = retained_reviews if design and design.label.id == PARALLEL_DISCOVERY_REFLECTOR else None
    reconciliation = retained_reviews if design and design.reconciles_retained_workers else None
    completeness = isinstance(lineage, RetainedCompletenessLineage)
    completeness_maximum = lineage.maximum_attempts if isinstance(lineage, RetainedCompletenessLineage) else None
    maximum = extractions + resolutions + (retained_reviews or 0) + 2 * (recovery_flags or 0) + (completeness_maximum or 0)
    pricing = run_pricing() if configuration.benchmark_v4_sha256 else None
    if configuration.benchmark_v4_sha256 and budget:
        pricing = flash_peak_pricing(pricing) if retrieval is not None else pricing or AGENT_PEAK_PRICING
        mode = configuration.evaluation_mode or 'semantic'
        configuration = configuration.model_copy(update={'evaluation_mode': mode})
        stage = _evidence_stage(configuration, inputs, pricing) if mode == 'semantic' else None
    else:
        stage = None
    if configuration.benchmark_v4_sha256 and budget:
        task_cap = max(configuration.task_call_cap, budget.cap, budget.used + maximum + (stage.judge_calls if stage else 0))
        if task_cap > 10000:
            raise ValueError('The task cannot cover the complete Benchmark v4 Run within its supported ceiling')
        configuration = configuration.model_copy(update={'invocation_cap': maximum, 'task_call_cap': task_cap})
    elif budget and configuration.task_call_cap < budget.cap:
        raise ValueError('Proposed task cap cannot reduce the existing allowance')
    reviewed = Preview(proposal=configuration,
        agent_design=design.label if design else None,
        inputs=[InputChoice(id=samples[i].sample_id, case_id=samples[i].case_id,
            cohort=samples[i].cohort, hashes=samples[i].origin_hashes) for i in configuration.input_ids],
        extraction_call_maximum=extractions, resolution_call_maximum=resolutions,
        eligible_resolution_inputs=(len(lineage.samples)
            if configuration.benchmark_v4_sha256 and isinstance(lineage, RetainedInputLineage) else None),
        eligible_reconciliation_inputs=reconciliation, reconciliation_call_maximum=reconciliation,
        eligible_reflection_inputs=reflection, reflection_call_maximum=reflection,
        completeness_call_maximum=completeness_maximum,
        recovery_flag_count=recovery_flags,
        recovery_planning_call_maximum=recovery_flags,
        recovery_reassessment_call_maximum=recovery_flags,
        matrix_call_maximum=maximum, planned_observations=resolutions or observations,
        invocation_cap=configuration.invocation_cap,
        evidence_judge_model=stage.settings.model if stage else None,
        evidence_call_maximum=stage.judge_calls if stage else None,
        total_call_maximum=maximum + stage.judge_calls if stage else None,
        maximum_cost_usd=float(stage.maximum_usd(maximum)) if stage else None,
        agent_token_limits=(stage.agent_input_tokens, stage.agent_output_tokens) if stage else None,
        evidence_token_limits=(stage.judge_input_tokens, stage.judge_output_tokens) if stage else None)
    if budget:
        reviewed.task_id, reviewed.task_label = budget.task_id, budget.label
        reviewed.task_paid_usage, reviewed.task_paid_allowance = budget.used, budget.cap
        reviewed.task_paid_remaining = budget.remaining
        reviewed.cost_reason = 'Pricing is unavailable; live attempt costs remain explicitly unpriced.'
    plan = _run_plan(configuration, reviewed.task_id or 'offline-preview',
                     maximum, inputs, metadata, lineage, settings, stage, pricing, retrieval=retrieval, run_id=run_id)
    if recovery or completeness:
        reviewed.graph_request_input_limit_bytes = RECOVERY_INPUT_LIMIT if recovery else COMPLETENESS_INPUT_LIMIT
    if stage and stage.derivation_version:
        graph_output = plan.graph_output_tokens
        reviewed.graph_maximum_usd = str(stage.graph_max_usd(maximum, graph_output))
        reviewed.judge_maximum_usd = str(stage.judge_max_usd)
        reviewed.judge_provider_context_tokens = stage.judge_context_tokens
        reviewed.maximum_cost_usd = float(stage.maximum_usd(maximum, graph_output))
        reviewed.agent_token_limits = (AGENT_INPUT_LIMIT, graph_output)
        reviewed.cost_reason = 'One approval covers separate graph and semantic stage ceilings at peak provider rates.'
    elif retrieval is not None:
        reviewed.evidence_call_maximum = 0
        reviewed.total_call_maximum = maximum
        reviewed.agent_token_limits = (AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT)
        reviewed.maximum_cost_usd = float(plan.reconciliation_usd_ceiling)
        reviewed.cost_reason = ('Graph-only reconciliation uses the provider context and output limits at peak rates. '
                                'Request byte limits apply to request admission.')
    elif recovery:
        assert pricing is not None
        _attach_recovery_budget(reviewed, pricing, maximum)
    elif completeness:
        assert pricing is not None
        _attach_review_budget(reviewed, pricing, maximum, COMPLETENESS_OUTPUT_LIMIT)
        reviewed.cost_reason = 'Completeness ceiling includes every reserved model stage at peak rates.'
    elif stage:
        reviewed.cost_reason = 'Maximum estimate uses peak rates and the frozen token and call ceilings for the whole Run.'
    elif configuration.evaluation_mode == 'exact_only':
        _attach_review_budget(reviewed, flash_peak_pricing(pricing), maximum, AGENT_OUTPUT_LIMIT)
        reviewed.cost_reason = 'Exact-only diagnostic. This approval has zero judge attempts.'
    elif plan.pricing:
        reviewed.cost_reason = f'Cost uses frozen {plan.pricing.currency} pricing and returned token usage.'
    if plan.evaluation_mode == 'exact_only':
        if reviewed.graph_maximum_usd is None:
            reviewed.graph_maximum_usd = str(plan.reconciliation_usd_ceiling)
        reviewed.judge_maximum_usd = '0'
    return reviewed, plan


def _attach_recovery_budget(reviewed: Preview, pricing: Pricing, maximum: int) -> None:
    _attach_review_budget(reviewed, pricing, maximum, RECOVERY_OUTPUT_LIMIT)
    reviewed.cost_reason = ('Exact-only recovery; no new evidence judge calls. Maximum estimate uses peak rates '
                            'and both conditional per-flag stage ceilings. Parent spend is inherited separately.')


def _attach_review_budget(reviewed: Preview, pricing: Pricing, maximum: int, output_tokens: int) -> None:
    peak = flash_peak_pricing(pricing)
    ceiling = peak.maximum_context_usd(AGENT_INPUT_LIMIT, output_tokens, maximum)
    reviewed.evidence_call_maximum = 0
    reviewed.total_call_maximum = maximum
    reviewed.agent_token_limits = (AGENT_INPUT_LIMIT, output_tokens)
    reviewed.graph_maximum_usd = str(ceiling)
    reviewed.maximum_cost_usd = float(ceiling)


def _evidence_stage(configuration: RunConfiguration, inputs: list[ResearchInput], pricing: Pricing) -> EvidenceStage:
    # The workload commitment covers the approved quotes, proof alternatives and ordered Sources.
    assert configuration.benchmark_v4_sha256 is not None
    rates = (pricing.input_per_million, pricing.output_per_million, pricing.cached_input_per_million or 0)
    if not all(isfinite(rate) for rate in rates) or pricing.currency != 'USD' or pricing.model != configuration.model:
        raise ValueError('Unified Run pricing must be in USD and match the selected agent model')
    peak = AGENT_PEAK_PRICING.model_copy(update={
        'input_per_million': max(AGENT_PEAK_PRICING.input_per_million, pricing.input_per_million,
                                 pricing.cached_input_per_million or 0),
        'output_per_million': max(AGENT_PEAK_PRICING.output_per_million, pricing.output_per_million),
    })
    if not all(item.sources is not None for item in inputs):
        raise ValueError('Evidence judgement requires verified Benchmark v4 Sources')
    return benchmark_evidence_stage(configuration.benchmark_v4_sha256, peak,
        limit=configuration.judge_attempt_limit, prompt_sha256=configuration.judge_prompt_sha256)


def benchmark_evidence_stage(reference: str, pricing: Pricing, *, limit: int | None = None,
                             prompt_sha256: str | None = None) -> EvidenceStage:
    from private_client_graph.research.semantic_evidence.judging import (
        BENCHMARK_COMPARISON_PROMPT_SHA256, judge_prompt_for_commitment,
    )

    prompt_hash = prompt_sha256 or BENCHMARK_COMPARISON_PROMPT_SHA256
    judge_prompt_for_commitment(prompt_hash)
    roots = tuple(sorted({str(Path(path).resolve(strict=True)) for path in
                          os.getenv('PCG_BENCHMARK_V4_JUDGMENT_ROOTS', '').split(os.pathsep) if path}))
    if any(not Path(path).is_dir() or Path(path).stat().st_mode & 0o077 for path in roots):
        raise ValueError('Configured judge custody roots must be private directories')
    return EvidenceStage(scorer=PAIR_EVIDENCE_CONTRACT, judge_calls=PAIR_JUDGE_CALL_LIMIT if limit is None else limit,
        reliability_policy=RELIABILITY_POLICY, derivation_version=PAIR_DERIVATION,
        judge_context_tokens=JUDGE_CONTEXT_LIMIT, prompt_sha256=prompt_hash, donor_roots=roots,
        reference_sha256=reference,
        settings=ModelSettings(model=JUDGE_MODEL, temperature=0),
        pricing=JUDGE_PRICING, agent_peak_pricing=pricing)


def _selected_inputs(configuration: RunConfiguration, root: Path, settings: ModelSettings,
                     task_id: str | None
                     ) -> tuple[list[ResearchInput], dict[str, CaseMetadata],
                                RetainedInputLineage | RetainedDiscoveryLineage | RetainedRecoveryLineage | RetainedCompletenessLineage | DiscoveryOrigin | None]:
    if configuration.benchmark_v4_sha256:
        workload = load_private_workload()
        if (configuration.benchmark_v4_sha256 != workload.roster.sha256
                or configuration.input_ids != [item.sample_id for item in workload.inputs]):
            raise ValueError('Select all 35 frozen Benchmark v4 inputs in order')
        lineage: RetainedInputLineage | RetainedDiscoveryLineage | RetainedRecoveryLineage | RetainedCompletenessLineage | DiscoveryOrigin | None = None
        if configuration.retained_run_id:
            from .retained_inputs import load_benchmark_v4_lineage
            assert configuration.retained_experiment_id is not None and task_id is not None
            design = configuration.benchmark_design()
            if design.label.id == EVIDENCE_COMPLETENESS:
                from private_client_graph.research.completeness import load_completeness_origin
                from .artifacts import _verify_execution_binding

                experiment = read_experiment(root, configuration.retained_experiment_id)
                if (configuration.retained_run_id not in experiment.run_ids
                        or run_is_archived(root, configuration.retained_experiment_id, configuration.retained_run_id)):
                    raise ValueError('Select a retained Exact-Edge Reflector Run in this Experiment')
                _verify_execution_binding(root / configuration.retained_run_id)
                selected = tuple(configuration.completeness_input_ids) if configuration.completeness_input_ids else None
                lineage = load_completeness_origin(root, configuration.retained_experiment_id,
                    configuration.retained_run_id, workload, settings, selected,
                    configuration.completeness_mode or 'search').lineage
            elif design.label.id == EVIDENCE_RECOVERY:
                from private_client_graph.research.recovery_envelopes import require_recovery_envelopes
                from .retained_inputs import load_benchmark_v4_recovery_origin
                recovery_origin = load_benchmark_v4_recovery_origin(root, configuration.retained_experiment_id,
                    configuration.retained_run_id, workload)
                require_recovery_envelopes(recovery_origin, settings)
                lineage = recovery_origin.lineage
            elif design.reconciles_retained_workers or design.label.id == PARALLEL_DISCOVERY_REFLECTOR:
                from private_client_graph.research.benchmark_v4_discovery_origin import ReflectionOrigin
                from .retained_inputs import load_benchmark_v4_discovery_origin
                from private_client_graph.research.reasoned_reconciliation import require_packet_envelopes
                from private_client_graph.research.reflection_replay import require_reflection_envelopes
                origin = load_benchmark_v4_discovery_origin(root, configuration.retained_experiment_id,
                    configuration.retained_run_id, workload, task_id,
                    reflection_version=design.label.version if design.label.id == PARALLEL_DISCOVERY_REFLECTOR else None)
                if design.label.id in RETRIEVED_RECONCILIATION_DESIGNS:
                    assert isinstance(origin, DiscoveryOrigin)
                    return list(workload.inputs), workload_metadata(workload.roster), origin
                if isinstance(origin, ReflectionOrigin):
                    require_reflection_envelopes(origin.packets.values(), settings, version=design.label.version)
                else:
                    require_packet_envelopes(origin.packets.values(), hybrid=design.label.id == HYBRID_RECONCILIATION)
                lineage = origin.lineage
            else:
                lineage = load_benchmark_v4_lineage(root, configuration.retained_experiment_id,
                    configuration.retained_run_id, workload, settings, task_id,
                    design=design)
        return list(workload.inputs), workload_metadata(workload.roster), lineage
    if configuration.retained_run_id:
        from .retained_inputs import load_retained_inputs
        assert configuration.retained_experiment_id is not None
        inputs, metadata, lineage = load_retained_inputs(root, configuration.retained_experiment_id, configuration.retained_run_id)
        if configuration.input_ids != [sample.sample_id for sample in inputs]:
            raise ValueError('Select every retained extraction in its original order')
        return inputs, metadata, lineage
    samples = {sample.sample_id: sample for sample in repository_inputs()}
    if any(identity not in samples for identity in configuration.input_ids):
        raise ValueError('Select repository-owned input identities')
    inputs = [samples[identity] for identity in configuration.input_ids]
    return inputs, frozen_case_metadata(inputs), None


def _run_plan(configuration: RunConfiguration, task_id: str, maximum: int,
              inputs: list[ResearchInput], metadata: dict[str, CaseMetadata],
              lineage: RetainedInputLineage | RetainedDiscoveryLineage | RetainedRecoveryLineage | RetainedCompletenessLineage | None, settings: ModelSettings, stage: EvidenceStage | None,
              pricing: Pricing | None, *, retrieval: FrozenRetrievalPlan | None, run_id: str) -> RunPlan:
    return RunPlan(task_id=task_id, retrieval=retrieval, run_id=run_id if retrieval is not None else None,
        experiment_id=(configuration.retained_experiment_id
                       if isinstance(lineage, (RetainedCompletenessLineage, RetainedRecoveryLineage)) else None),
        inputs=inputs, case_metadata=metadata, retained_input_lineage=lineage if isinstance(lineage, RetainedInputLineage) else None,
        retained_discovery_lineage=lineage if isinstance(lineage, RetainedDiscoveryLineage) else None,
        retained_completeness_lineage=lineage if isinstance(lineage, RetainedCompletenessLineage) else None,
        retained_recovery_lineage=lineage if isinstance(lineage, RetainedRecoveryLineage) else None,
        benchmark_v4_sha256=configuration.benchmark_v4_sha256, extractor_version=configuration.extractor_version,
        agent_design=configuration.benchmark_design().commit() if configuration.benchmark_v4_sha256 else None,
        pricing=pricing,
        evaluation_mode=configuration.evaluation_mode, evidence_stage=stage,
        kind='live_experiment' if configuration.execution_mode == 'live' else 'demonstration',
        task_call_cap=configuration.task_call_cap, input_mode=configuration.input_mode,
        execution_mode=configuration.execution_mode, resolver=configuration.resolver,
        repetitions=configuration.resolver_repetitions,
        fresh_extractions=configuration.extraction_samples if configuration.input_mode == 'fresh' else 0,
        settings=settings,
        max_calls=maximum + (stage.judge_calls if stage else 0), invocation_cap=configuration.invocation_cap)


def freeze_run(root: Path, experiment_id: str, command: FreezeRun) -> FrozenPlan:
    with workspace_lock(root):
        workspace = read_experiment(root, experiment_id)
        identity = uuid5(NAMESPACE_URL, f'pcg-run:{experiment_id}:{command.request_id}').hex
        membership = experiment_path(root, experiment_id) / 'runs' / f'{identity}.json'
        if membership.exists():
            if run_is_archived(root, experiment_id, identity):
                raise ValueError('This Run was removed. Review the draft to freeze a new Run.')
            from .artifacts import _verify_execution_binding
            _verify_execution_binding(root / identity)
            record = read_record(membership)
            if record['command'] != command.model_dump():
                raise ValueError('Idempotency key was already used for another Run')
            return FrozenPlan.model_validate_json((root / identity / 'execution.json').read_text())
        if workspace.draft.revision != command.expected_revision:
            raise ValueError('Draft revision changed; review the current draft')
        if workspace.draft.configuration.retained_run_id and workspace.draft.configuration.retained_experiment_id != experiment_id:
            raise ValueError('Retained inputs must remain in the original Experiment')
        retrieval_profile: dict = {}
        reviewed, plan = _planned_run(workspace.draft.configuration, root, run_id=identity, retrieval_profile=retrieval_profile)
        if (root / identity).exists():
            from .artifacts import _verify_execution_binding
            _verify_execution_binding(root / identity)
            retained = Bundle.open(root / identity)
            if not isinstance(retained.plan, RunPlan) or retained.plan.experiment_id != experiment_id or retained.plan.draft_revision != command.expected_revision:
                raise ValueError('Interrupted publication does not match the requested Run')
            frozen = FrozenPlan.model_validate_json((root / identity / 'execution.json').read_text())
        else:
            plan.task_id = reviewed.task_id or f'offline-{identity}'
            plan.experiment_id = experiment_id
            plan.run_id = identity
            plan.draft_revision = workspace.draft.revision
            frozen = publish_plan(root, identity, plan, reviewed)
            if retrieval_profile and plan.is_lexical_dense_reconciliation:
                from private_client_graph.research.lexical_dense_execution import record_lexical_dense_timing

                record_lexical_dense_timing(root / identity, retrieval_profile)
            elif retrieval_profile and plan.is_dense_reconciliation:
                from private_client_graph.research.dense_execution import record_dense_timing

                record_dense_timing(root / identity, retrieval_profile)
        write_record(membership, {'run_id': identity, 'experiment_id': experiment_id,
            'created_at': frozen.created_at, 'command': command.model_dump(),
            'draft_revision': workspace.draft.revision, 'plan_digest': frozen.digest})
        return frozen


def copy_run_draft(root: Path, experiment_id: str, command: CopyRunDraft) -> RunDraft:
    with workspace_lock(root):
        workspace = read_experiment(root, experiment_id)
        if command.run_id not in workspace.run_ids:
            raise ValueError('Run does not belong to this Experiment')
        # Validate retained integrity without requiring today's execution environment.
        from .run_inspection import read_run
        frozen = read_run(root, experiment_id, command.run_id).plan
        configuration = RunConfiguration.model_validate(frozen.preview.proposal.model_dump())
        return save_draft(root, experiment_id, DraftUpdate(request_id=command.request_id,
            expected_revision=command.expected_revision, configuration=configuration), copied_from=command.run_id)
