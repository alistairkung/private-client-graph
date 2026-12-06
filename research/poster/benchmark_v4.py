"""Project the sealed Workbench leaderboard and its matched research studies."""
from decimal import Decimal
from statistics import mean

from benchmark_v3.evaluation_protocol import UnavailablePrediction
from private_client_graph.research.benchmark_v4 import load_workload
from private_client_graph.research.benchmark_v4_scoring import evaluate_benchmark_v4
from private_client_graph.research.evidence_stage import AGENT_PEAK_PRICING
from private_client_graph.research.metrics import estimate_cost
from private_client_graph.research.provider import TokenUsage
from private_client_graph.research.semantic_evidence import reporting
from private_client_graph.workbench.architecture_baseline_api import read_architecture_leaderboard
from private_client_graph.workbench.dense_experiment import _mean_deltas
from private_client_graph.workbench.hybrid_study import read_hybrid_study, read_imported_hybrid
from private_client_graph.workbench.workspaces import read_record
from private_client_graph.workbench.lexical_dense_leaderboard import read_paired_report

from historical_v4 import historical_studies
from latency import hybrid_child_timing, reconstruct
from sources import Sources, complete_sum, select


DESIGNS = {
    'extractor-v1': ('Single-pass', 'Hackathon extraction'),
    'extractor-v2': ('Single-pass', 'Evidence-focused extraction'),
    'extractor-v1-generative-resolver': ('Resolution', 'Extraction + Name Resolution'),
    'parallel-discovery': ('Discovery', 'Parallel Discovery'),
    'reasoned-reconciliation': ('Reconciliation', 'Reasoned Reconciliation'),
    'hybrid-reconciliation': ('Reconciliation', 'Full-context Hybrid'),
    'parallel-discovery-reflector': ('Reflection', 'Discovery + Exact-Edge Reflector'),
    'bm25-hybrid-reconciliation': ('Retrieval', 'BM25 Hybrid'),
    'dense-hybrid-reconciliation': ('Retrieval', 'Dense Hybrid'),
    'lexical-dense-hybrid-reconciliation': ('Retrieval', 'RRF Hybrid'),
    'hybrid-pruning': ('Reflection', 'Hybrid + Pruning'),
    'hybrid-evidence-completeness': ('Reflection', 'Hybrid + Evidence Completeness'),
}
METRICS = ('evidence_adjusted_f1', 'evidence_support', 'proof_completion', 'multi_source_coverage')
TOKEN_FIELDS = ('input_tokens', 'output_tokens', 'cached_tokens')


def export_v4(sources: Sources, custody) -> dict:
    runs = sources.runs
    base = runs / 'benchmark-v4-architecture-baseline'
    execution = base / 'execution-v1'
    bm25 = select(runs, 'bm25-hybrid-proposal-2026-12-04/*/authorized-execution')
    bm25_sealed = bm25 / 'semantic-followup-execution/workbench-leaderboard'
    dense = runs / 'dense-workbench-runtime-274/canonical-leaderboard'
    rrf = runs / 'lexical-dense-workbench-runtime/canonical-leaderboard'
    retained = runs / 'parallel-discovery-2026-11-30'
    owner = runs / 'benchmark-v4-owner/artifacts'
    board = read_architecture_leaderboard(execution, bm25_sealed, dense, rrf)
    base_seal = sources.read(execution / 'consolidated-results-sha256.json')
    sources.read(execution / 'consolidated-results.json', base_seal)
    projections = {}
    for path in (bm25_sealed, dense, rrf):
        seal = sources.read(path / 'projection-sha256.json')
        projections[path] = sources.read(path / 'projection.json', seal)
    rrf_path = rrf / 'paired-report.json'
    rrf_report = read_paired_report(rrf_path.read_bytes())
    sources.read(rrf_path, projections[rrf]['paired_report_sha256'])
    dense_report = sources.read(dense / 'paired-report.json', projections[dense]['paired_report_sha256'])
    bm25_report = sources.sealed(bm25, 'benchmark-report.json')
    matrix = sources.sealed(base / 'preapproval-v1', 'inventory-and-execution-matrix.json')
    if sources.digests[sources.label(base / 'preapproval-v1/inventory-and-execution-matrix.json')] != board.campaign.matrix_sha256:
        raise ValueError('The Condition matrix is not the one bound by the Workbench campaign')
    frozen = {row['run_id']: row for row in matrix['run_matrix']}
    main, conditions, proof_targets = [], [], []
    workload = load_workload(custody)
    sample_ids = {item.id.lower(): item.sample_id for item in workload.roster.inputs}
    for model in board.rows:
        row = model.model_dump(mode='json')
        run_id = row['run_id']
        frozen_row = frozen.get(run_id)
        bundle = sources.runs.parent / frozen_row['custody'] if frozen_row else retained / run_id
        manifest_seal = (frozen_row['manifest_sha256'] if frozen_row
                         else sources.read(bundle / 'manifest-checksum.json'))
        manifest = sources.read(bundle / 'manifest.json', manifest_seal)
        plan = manifest['plan']
        lineage = plan.get('retained_input_lineage') or plan.get('retained_discovery_lineage')
        operations = row['operations']
        if (lineage or {}).get('run_id') != operations['graph']['origin_run_id']:
            raise ValueError(f'Sealed Run lineage differs for {run_id}')
        timing = reconstruct(operations['graph'], row['architecture'], bundle, sources)
        projection_path = {
            'bm25-hybrid-reconciliation': bm25_sealed / 'projection.json',
            'dense-hybrid-reconciliation': dense / 'projection.json',
            'lexical-dense-hybrid-reconciliation': rrf / 'projection.json',
        }.get(row['architecture'], execution / 'consolidated-results.json')
        arm = _arm(row, timing=timing, cost=_reference_cost(operations['reference_rate_cost']),
                   source=sources.label(projection_path))
        arm.update({'architecture_usage': _graph_usage(operations['graph']),
                    'manifest_sha256': sources.digests[sources.label(bundle / 'manifest.json')],
                    'design_commitment': (frozen_row['agent_design_commitment'] if frozen_row
                                          else plan['agent_design']),
                    'operations': operations, 'lineage_source': sources.label(bundle / 'manifest.json'),
                    'implementation_commit': manifest.get('provenance', {}).get('git_sha'),
                    'origin_plan_sha256': (lineage or {}).get('plan_digest')})
        main.append(arm)
        observations = _retained_observations(bundle, sources)
        if frozen_row:
            run_conditions = _matrix_conditions(arm, frozen_row)
        else:
            upstream = {entry['condition']: entry for entry in conditions if entry['run_id'] == arm['origin_run_id']}
            run_conditions = _retrieval_conditions(arm, observations, workload, upstream)
        for entry in run_conditions:
            sample_id = sample_ids[entry['condition'].lower()]
            sample = observations.get(sample_id, {})
            entry['measurements'] = _condition_measurements(arm, sample_id, sample)
        conditions.extend(run_conditions)
        proof_targets.extend(_run_proofs(arm, execution / 'phases' / run_id, retained, sources))
    _append_hybrid_children(sources, owner, main, conditions, proof_targets)
    evaluator = board.evaluation.model_dump(mode='json')
    return {
        'evaluation_contract': evaluator,
        'roster': board.roster.model_dump(mode='json'),
        'arms': main, 'designs': _design_means(main), 'conditions': conditions,
        'proof_targets': proof_targets,
        'progression': _progression(bm25_report, dense_report, rrf_report, main),
        'retrieval_savings': _savings(bm25_report, dense_report, rrf_report),
        'historical_studies': historical_studies(sources, retained, main, evaluator),
        'campaign_evaluation_overhead': board.campaign.model_dump(mode='json'),
        'research_bm25_workbench_clocks': [{'arm': row['arm'], **row['latency']} for row in bm25_report['arms']],
        'paired_comparisons': [row.model_dump(mode='json') for row in board.comparisons],
    }


def _arm(row: dict, *, timing: dict, cost: dict, source: str) -> dict:
    family, label = DESIGNS[row['architecture']]
    return {
        **{key: row[key] for key in ('run_id', 'architecture', 'version', 'arm', 'qualified_graph', 'u8')},
        'label': label, 'family': family, 'origin_run_id': row['operations']['graph']['origin_run_id'],
        'metrics': row['semantic']['score_bounds'], 'semantic_state': row['semantic']['state'],
        'semantic_warnings': row['semantic'].get('warnings', []), 'cost': cost,
        'timing': timing, 'source': source,
    }


def _reference_cost(reference: dict) -> dict:
    stages = [stage for stage in reference.values() if stage is not None]
    known = sum(Decimal(str(stage['known_estimated_usd'])) for stage in stages)
    unknown = [stage for stage in stages if stage['usage_unknown']]
    caps = complete_sum([
        Decimal(stage['additional_unknown_usage_peak_bound_usd'])
        if stage.get('additional_unknown_usage_peak_bound_usd') is not None else None for stage in unknown
    ])
    return {'lower': float(known), 'upper': float(known + caps) if caps is not None else None,
            'unpriced_attempts': sum(len(stage['usage_unknown']) for stage in unknown),
            'basis': 'whole graph architecture at frozen cache-aware reference peak tariff USD',
            'invoice_confirmed': None}


def _matrix_conditions(arm: dict, frozen: dict) -> list[dict]:
    rows = [_condition(arm, row['condition'], row['matter'], row['outcome'], row['graph'],
                       row['expected_edges'], row.get('failure_detail')) for row in frozen['qualified_conditions']]
    rows.append(_consensus(arm))
    return rows


def _retained_observations(bundle, sources):
    rows = [sources.read(path) for path in sorted((bundle / 'results').glob('*.json'))]
    observations = {row['sample_id'].removesuffix('_fresh_01'): row for row in rows}
    if len(observations) != len(rows):
        raise ValueError(f'Duplicate retained slot for {bundle.name}')
    return observations


def _condition_measurements(arm, sample_id, result):
    return {
        **{key: result.get(key) for key in ('provider_seconds', 'resolution_seconds', 'edit_seconds',
                                            'graph_seconds', 'evaluation_seconds')},
        'native_result_usage': result.get('usage'),
        'retrieval_seconds': arm['timing'].get('retrieval_seconds_by_sample', {}).get(sample_id),
    }


def _retrieval_conditions(arm, by_sample, workload, upstream) -> list[dict]:
    """Re-score retained predictions and reconcile all counts against the sealed arm."""
    roster = workload.roster.inputs
    if set(by_sample) != {row.sample_id for row in roster}:
        raise ValueError(f'Condition result coverage differs for {arm["run_id"]}')
    predictions = {}
    from private_client_graph.models import SourcedExtractionResult

    for item in roster:
        result = by_sample[item.sample_id]
        if result.get('sourced_extraction') is not None:
            predictions[item.id] = SourcedExtractionResult.model_validate(result['sourced_extraction'])
        else:
            status = result['status']
            inherited = upstream.get(item.id, {})
            outcome = {'provider_error': 'provider_failure', 'edit_error': 'parse_failure',
                       'graph_error': 'validation_failure', 'parse_error': 'parse_failure',
                       'uncertain': 'uncertain'}.get(status)
            if status == 'unavailable' and inherited.get('outcome') != 'scored':
                outcome = inherited.get('outcome')
            if outcome is None:
                raise ValueError(f'Unmapped delivery outcome {item.id}: {status}')
            predictions[item.id] = UnavailablePrediction(outcome, result.get('error_type'))
    scored = evaluate_benchmark_v4(workload, predictions, observation_origin='live', complete=True)
    if (scored.summary.qualified.model_dump(mode='json') != arm['qualified_graph']
            or scored.summary.consensus_evidence.matched_citations != arm['u8']['matched_citations']):
        raise ValueError(f'Retrieval Condition scores disagree with the sealed arm {arm["run_id"]}')
    rows = [_condition(arm, row.condition, row.family, row.outcome, row.graph.model_dump() if row.graph else None,
                       row.expected_edges, row.failure_detail) for row in scored.qualified.conditions.values()]
    rows.append(_consensus(arm))
    return rows


def _condition(arm, identity, matter, outcome, graph, expected_edges, failure):
    return {'run_id': arm['run_id'], 'design': arm['architecture'], 'arm': arm['arm'],
            'condition': identity, 'matter': matter, 'scope': 'qualified', 'outcome': outcome,
            'published': outcome == 'scored', 'expected_edges': expected_edges, 'failure': failure,
            **{key: graph.get(key) if graph else None for key in ('tp', 'fp', 'fn', 'f1')}}


def _consensus(arm):
    u8 = arm['u8']
    return {**_condition(arm, 'u8', 'U', u8['outcome'], u8, None, None), 'scope': 'consensus',
            'matched_citations': u8['matched_citations'], 'reference_citations': u8['reference_citations']}


def _run_proofs(arm, phase, retained, sources):
    """Only export target details when their aggregate agrees with the plotted projection."""
    for path in (phase, retained / 'semantic-evidence' / arm['run_id']):
        if not (path / 'plan.json').is_file():
            continue
        try:
            report = reporting.report(path)
        except (OSError, ValueError) as error:
            arm.setdefault('target_projection_notes', []).append(f'{path.parent.name}: {type(error).__name__}')
            continue
        if not _same_bounds(report.get('score_bounds') or {}, arm['metrics']):
            arm.setdefault('target_projection_notes', []).append(f'{path.parent.name}: different aggregate bounds')
            continue
        sources.read(path / 'plan.json')
        arm['target_source'] = sources.label(path / 'plan.json')
        return _target_rows(arm['run_id'], report)
    return []


def _same_bounds(left, right):
    return all(left.get(key, {}).get(edge) == right[key][edge] for key in METRICS for edge in ('lower', 'upper'))


def _target_rows(run_id, report):
    rows = []
    for target in report['targets']:
        bounds = target.get('coverage_bounds')
        if bounds is None and target.get('routes') and 'possible_semantic_members' in target:
            lower = float(reporting._best_coverage(target, exact_only=False))
            upper = float(reporting._best_coverage(reporting._with_possible_credit(target), exact_only=False))
            bounds = {'lower': lower, 'upper': upper, 'determinate': lower == upper}
        rows.append({
            'run_id': run_id, 'condition': target['condition'], 'target_id': target['id'],
            'status': target['status'], 'coverage_bounds': bounds,
            'multi_source_eligible': target.get('deterministic', {}).get('joint_only'),
            'exact_member_count': len(target.get('exact_matches', [])),
            'semantic_member_count': len(target.get('semantic_members', [])),
            'unresolved_member_count': len(target.get('possible_semantic_members', [])),
        })
    return rows


def _append_hybrid_children(sources, owner, arms, conditions, targets):
    study = read_hybrid_study(owner)
    if study is None:
        raise ValueError('The verified Hybrid Reflection import is required')
    final = sources.runs / 'hybrid-child-semantic-final-2026-12-04'
    report = sources.sealed(final, 'full-evaluation-final.json')
    settled = {row['id']: row for row in report['runs']}
    workspace = owner / 'experiments' / study.experiment_id
    parents = {row['run_id']: row for row in arms}
    for row in study.rows:
        member_path = workspace / 'runs' / f'{row.run_id}.json'
        sources.read(member_path)
        member = read_record(member_path)
        detail = read_imported_hybrid(owner, study.experiment_id, row.run_id, member)
        detail_path = workspace / 'hybrid' / row.run_id / 'detail.json'
        sources.read(detail_path, member['detail_sha256'])
        result = settled[row.run_id]
        parent = parents[row.findings.parent_run_id]
        if result['parent'] != parent['run_id'] or not _same_bounds(
                result['child_metrics']['semantic'], row.semantic.model_dump()):
            raise ValueError(f'Hybrid Reflection closeout differs for {row.run_id}')
        receipts = result['receipt_accounting']
        graph = result['canonical_evaluation']
        u8 = result['u8']
        operations = {'graph': {'incremental': {'tokens': _child_usage(receipts)},
                                'inherited_extraction': parent['operations']['graph']['full_pipeline']},
                      'graph_receipt_phases': receipts, 'judge': result['semantic_evaluation_operations']}
        arm = _arm({
            'run_id': row.run_id, 'architecture': detail.agent_design.id, 'version': detail.agent_design.version,
            'arm': parent['arm'], 'qualified_graph': graph['qualified'],
            'u8': {'outcome': next(iter(graph['consensus']['outcomes'])),
                   'f1': row.u8_f1, 'matched_citations': u8['matched_citations'],
                   'reference_citations': u8['reference_citations']},
            'operations': {'graph': {'origin_run_id': parent['run_id']}},
            'semantic': {'state': result['semantic_state'], 'score_bounds': row.semantic.model_dump()},
        }, timing=hybrid_child_timing(parent['timing'], receipts),
           cost=_child_cost(parent['cost'], receipts), source=sources.label(final / 'full-evaluation-final.json'))
        child_attempts = sum(row['attempts'] for row in receipts.values())
        known_child_tokens = _child_usage(receipts)
        parent_usage = parent['architecture_usage']
        unknown_child = sum(row['unpriced_attempts'] for row in receipts.values())
        arm['architecture_usage'] = {
            'attempts': parent_usage['attempts'] + child_attempts,
            'tokens': _sum_usage([parent_usage['tokens'], known_child_tokens]) if not unknown_child
            else dict.fromkeys(TOKEN_FIELDS),
            'known_child_tokens': known_child_tokens,
        }
        arm.update({'operations': operations, 'design_commitment': detail.agent_design.model_dump(),
                    'lineage_source': sources.label(member_path), 'findings': row.findings.model_dump(),
                    'documentary_verdict_counts': result['documentary_verdict_counts']})
        arms.append(arm)
        for observation in detail.observations:
            entry = observation.benchmark
            if entry.role == 'consensus':
                condition = _consensus(arm)
            else:
                condition = _condition(arm, entry.condition, entry.family, entry.outcome,
                                       entry.graph.model_dump() if entry.graph else None,
                                       entry.expected_edges, entry.failure_detail)
            result = observation.result.model_dump(mode='json') if observation.result else {}
            condition['measurements'] = _condition_measurements(arm, observation.sample_id, result)
            conditions.append(condition)
        semantic_name = f'semantic-{row.run_id}.json'
        if (final / semantic_name).is_file():
            semantic = sources.sealed(final, semantic_name)
        else:
            semantic_path = workspace / 'hybrid' / row.run_id / 'semantic.json'
            semantic = sources.read(semantic_path, member['semantic_sha256'])
        arm['semantic_warnings'] = semantic.get('warnings', [])
        target_path = final / semantic_name if (final / semantic_name).is_file() else semantic_path
        arm['target_source'] = sources.label(target_path)
        targets.extend(_target_rows(arm['run_id'], semantic))


def _graph_usage(operations: dict) -> dict:
    if not operations.get('evidence_assessment'):
        full = operations['full_pipeline']
        return {key: full[key] for key in ('attempts', 'tokens')}
    # Native graph accounting for retrieved reconciliation contains the judge
    # assessment in full_pipeline. Select its two graph-only stages instead.
    stages = [operations['inherited_extraction'], operations['reconciliation']]
    return {'attempts': sum(stage['attempts'] for stage in stages),
            'tokens': _sum_usage([stage['tokens'] for stage in stages])}


def _sum_usage(usages):
    return {field: complete_sum(row.get(field) for row in usages) for field in TOKEN_FIELDS}


def _child_usage(receipts):
    return _sum_usage([row['tokens'] for row in receipts.values()])


def _child_cost(parent_cost, receipts):
    cost = estimate_cost(TokenUsage.model_validate(_child_usage(receipts)), AGENT_PEAK_PRICING)
    unknown = sum(row['unpriced_attempts'] for row in receipts.values())
    # The closeout totals only metered child usage. Unknown slots add no known cost.
    return {**parent_cost,
            'lower': parent_cost['lower'] + (cost or 0),
            'upper': parent_cost['upper'] + cost if not unknown and cost is not None
            and parent_cost['upper'] is not None else None,
            'unpriced_attempts': parent_cost['unpriced_attempts'] + unknown}


def _design_means(arms):
    designs = []
    for architecture in DESIGNS:
        rows = [row for row in arms if row['architecture'] == architecture]
        if [row['arm'] for row in rows] != ['A', 'B']:
            raise ValueError(f'Expected both qualified arms for {architecture}')
        left, right = rows
        if left['version'] != right['version']:
            raise ValueError(f'Design versions differ for {architecture}')
        # Use the Workbench paired reporting helper for averaging interval endpoints.
        metrics = _mean_deltas(*[
            {key: bound for key, bound in row['metrics'].items() if None not in (bound['lower'], bound['upper'])}
            for row in rows
        ])
        cost = {
            edge: (None if any(row['cost'][edge] is None for row in rows)
                   else mean(row['cost'][edge] for row in rows)) for edge in ('lower', 'upper')
        }
        stages = {stage: _mean_available([row['timing']['stages'][stage] for row in rows])
                  for stage in left['timing']['stages']}
        designs.append({
            **{key: left[key] for key in ('architecture', 'version', 'label', 'family')},
            'run_ids': [row['run_id'] for row in rows], 'qualified_conditions_per_arm': left['qualified_graph']['inputs'],
            'graphs_published': sum(row['qualified_graph']['valid_graphs'] for row in rows),
            'graph_f1': mean(row['qualified_graph']['f1'] for row in rows),
            'metrics': metrics, 'cost': cost,
            'reconstructed_operational_seconds': _mean_available([row['timing']['seconds'] for row in rows]),
            'stages': stages,
        })
    return designs


def _mean_available(values):
    return None if None in values else mean(values)


def _progression(bm25, dense, rrf, arms):
    verdicts = [
        {'architecture': 'bm25-hybrid-reconciliation', 'gate': 'Q8', **bm25['progression']},
        {'architecture': 'dense-hybrid-reconciliation', 'gate': 'Q8', **dense['dense_q8']},
        {'architecture': 'lexical-dense-hybrid-reconciliation', 'gate': 'Q8', **rrf['lexical_dense_q8']},
    ]
    for row in arms:
        if row.get('findings'):
            verdicts.append({'architecture': row['architecture'], 'arm': row['arm'],
                             'gate': 'Hybrid child progression', 'run_id': row['run_id'], **row['findings']})
    return verdicts


def _savings(bm25, dense, rrf):
    def row(architecture, comparator, metric, bound, arm='equal_arm_mean'):
        if isinstance(bound, dict):
            lower, upper = bound['lower'], bound['upper']
        elif isinstance(bound, list):
            lower, upper = bound
        else:
            lower = upper = bound
        return {'architecture': architecture, 'comparator': comparator, 'metric': metric, 'arm': arm,
                'lower': float(lower) if lower is not None else None,
                'upper': float(upper) if upper is not None else None}

    result = []
    for key, metric in [('normalized_cache_aware_stage_savings', 'cache_aware_reconciliation_usd'),
                        ('normalized_uncached_stage_savings', 'uncached_reconciliation_usd'),
                        ('matched_input_tokens', 'matched_input_tokens')]:
        result.append(row('BM25', 'Full context', metric, bm25['equal_weight_savings'][key]))
    for arm in bm25['arms']:
        result.append(row('BM25', 'Full context', 'matched_input_tokens', arm['matched_input']['savings'], arm['arm']))
    for comparator, savings in dense['observed_operating_savings'].items():
        for metric in ('cache_aware_reconciliation_usd', 'uncached_reconciliation_usd'):
            result.append(row('Dense', comparator, metric, savings[metric]['equal_arm_mean']))
            for arm, bound in savings[metric]['by_arm'].items():
                result.append(row('Dense', comparator, metric, bound, arm))
    for comparator, savings in rrf['equal_arm_cost_savings'].items():
        for key, bound in savings.items():
            metric = 'uncached_reconciliation_usd' if key.startswith('uncached') else 'cache_aware_reconciliation_usd'
            result.append(row('RRF', comparator, metric, bound))
    for name, report, field in [('Dense', dense, 'equal_arm_matched_input_token_savings_vs_hybrid'),
                                ('RRF', rrf, 'equal_arm_matched_input_saving_vs_full_context')]:
        result.append(row(name, 'Full context', 'matched_input_tokens', report[field]))
    for entry in result:
        entry['comparator'] = {'hybrid': 'Full context', 'bm25': 'BM25', 'dense': 'Dense'}.get(
            entry['comparator'], entry['comparator'])
    return result
