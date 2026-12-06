"""Read the live product comparison and Benchmark v5 experiments independently."""
from datetime import datetime
from decimal import Decimal

from sources import Sources, complete_sum, select


def live_u8(sources: Sources) -> tuple[list[dict], list[dict]]:
    archive = sources.runs / 'live-dense-rag-integration-2026-12-04'
    arms, attempts = [], []
    for packet in ('comparison-v1', 'comparison-v2'):
        path = archive / packet / 'paid/results/sanitized-evaluation.json'
        report = sources.sealed(archive, sources.label(path).split('/', 1)[1])
        frozen = sources.read(archive / packet / 'packet.json', report['packet_sha256'])
        observed = sources.sealed(archive, f'{packet}/paid/results/outcome.json')
        if observed != report['outcome']:
            raise ValueError(f'Live U8 terminal outcomes differ for {packet}')
        outcome = observed
        for arm, slots in (('standard', ('extraction',)),
                           ('dense', ('graph_worker', 'evidence_worker', 'reconciliation'))):
            rows = [{'packet': packet, 'arm': arm, 'stage': slot, **report['attempts'][slot]} for slot in slots]
            attempts.extend(rows)
            metrics = report.get('arms', {}).get(arm) or (report['standard_metrics'] if arm == 'standard'
                                                         and 'standard_metrics' in report else {})
            matched = metrics.get('exact_reference_citations', metrics.get('matched_citations'))
            completed = outcome[arm] == 'succeeded'
            spent = [row for row in rows if row.get('provider_elapsed_seconds') is not None]
            peak = _usd(spent, 'peak_uncached_usd')
            off_peak = _usd(spent, 'off_peak_usd')
            if 'charges_usd' in report:
                for rate, total in [('peak_uncached_usd', peak), ('off_peak_usd', off_peak)]:
                    if total != Decimal(report['charges_usd'][rate][arm]):
                        raise ValueError(f'U8 attempt and arm charges differ for {packet}/{arm}')
            worker_seconds, worker_basis = _worker_timing(rows[:2]) if arm == 'dense' else (None, None)
            arms.append({
                'packet': packet, 'packet_sha256': report['packet_sha256'],
                'worker_prompt_version': frozen.get('worker_prompt_version'),
                'source_count': frozen['source_count'], 'source_digest': frozen['source_digest'],
                'reference_sha256': frozen['benchmark_reference_sha256'],
                'arm': arm, 'outcome': outcome[arm], 'completed': completed,
                'failure': outcome.get('failure') if arm == 'dense' else None,
                'terminal_stage': outcome.get('dense_stage') if arm == 'dense' else None,
                'graph_f1': metrics.get('f1'), 'exact_reference_citations': matched,
                'reference_citations': metrics.get('reference_citations', report.get('arms', {}).get('standard', {})
                                                    .get('reference_citations',
                                                         report.get('standard_metrics', {}).get('reference_citations'))),
                'observed_wall_seconds': outcome.get(f'{arm}_seconds'),
                'extraction_seconds': rows[0].get('provider_elapsed_seconds') if arm == 'standard' else None,
                'discovery_worker_seconds': worker_seconds, 'discovery_timing_basis': worker_basis,
                'reconciliation_seconds': rows[-1].get('provider_elapsed_seconds') if arm == 'dense' else None,
                'attempted_off_peak_usd': float(off_peak) if off_peak is not None else None,
                'attempted_peak_uncached_usd': float(peak) if peak is not None else None,
                'completed_off_peak_usd': float(off_peak) if completed and off_peak is not None else None,
                'tokens': {field: complete_sum(row.get(field) for row in spent)
                           for field in ('input_tokens', 'output_tokens', 'cache_hit_tokens')},
                'attempts': len(spent), 'source': sources.label(path),
                'quality_value_signal': report.get('comparison', {}).get('quantitative_quality_value_signal'),
                'practitioner_review': report.get('comparison', {}).get('blinded_practitioner_review'),
            })
    return arms, attempts


def _usd(attempts: list[dict], metric: str) -> Decimal | None:
    return complete_sum(Decimal(row[metric]) if row.get(metric) is not None else None for row in attempts)


def _worker_timing(workers: list[dict]) -> tuple[float | None, str | None]:
    if all(row.get('started_at') and row.get('ended_at') for row in workers):
        start = min(datetime.fromisoformat(row['started_at']) for row in workers)
        finish = max(datetime.fromisoformat(row['ended_at']) for row in workers)
        return (finish - start).total_seconds(), 'worker receipt timestamp span'
    elapsed = [row.get('provider_elapsed_seconds') for row in workers]
    if None not in elapsed:
        return max(elapsed), 'longest paired provider call (component proxy)'
    return None, None


def benchmark_v5(sources: Sources) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Use retained outcomes from the standalone batch, Coordinator and fixed-roster RSI studies."""
    runs = sources.runs
    qualification = []
    studies = []
    for name, label in [
        ('benchmark-v5-deepseek-case-generation-live', 'Standalone DeepSeek batch'),
        ('research-coordinator-first-study-live', 'Coordinator first study'),
        ('research-coordinator-progress-study-live', 'Coordinator progress study'),
    ]:
        root = runs / name
        if name.startswith('research-coordinator'):
            path = root / 'accounting-summary.json'
            summary = sources.read(path)
            commissioned = set(summary['cases'])
            terminal = summary['terminal_reason']
        else:
            path = root / 'post-run-accounting-and-qualification.json'
            summary = sources.read(path)['batch']
            commissioned = set(summary['case_ids'])
            terminal = summary['state']
        if commissioned != {path.name for path in (root / 'v5-cases').glob('*') if path.is_dir()}:
            raise ValueError(f'Qualification roster differs from the retained study: {name}')
        studies.append({'study': name, 'label': label, 'commissioned': len(commissioned),
                        'terminal': terminal, 'source': sources.label(path)})
        for case_id in sorted(commissioned):
            qualification.append(_qualification_case(sources, root, case_id))


    _add_feasibility_studies(sources, studies, qualification)

    trajectory = []
    assessments = {}
    for phase, name in enumerate(('rsi-baseline-evaluation-recovery', 'rsi-research-progress-continuation',
                                  'rsi-coding-recovery'), start=1):
        directory = (runs / name)
        path = select(directory, '*/live-study-replay-confirmation.json')
        replay = sources.read(path)
        evidence_path = path.with_name('live-study-report-evidence.json')
        evidence = sources.read(evidence_path)
        status = replay['status']
        baseline = replay.get('fixed_baseline')
        if baseline:
            _add_assessment(assessments, baseline, sources.label(path))
        progress = status['round_progress']
        for identity, round_ in replay.get('rounds', {}).items():
            comparison = round_.get('comparison')
            if comparison:
                for side in ('left', 'right'):
                    _add_assessment(assessments, comparison[side], sources.label(path))
            detail = progress.get(identity, {}) if isinstance(progress, dict) else {}
            trajectory.append({
                'phase': phase, 'study': name, 'round': identity,
                'status': detail.get('status', 'evaluated' if comparison else 'no paired evaluation'),
                'verdict': round_.get('verdict'), 'graph_f1_delta': comparison['deltas'].get('graph_f1')
                if comparison else None, 'primary_metric': round_.get('primary_metric'),
                'primary_metric_delta_bound': round_.get('bounds'),
                'hypothesis_disposition': round_.get('hypothesis_disposition'),
                'promotion_eligibility': round_.get('promotion_eligibility'),
                'baseline_run_id': round_.get('baseline'), 'treatment_run_id': round_.get('treatment'),
                'candidate': round_.get('candidate'), 'lineage': round_.get('lineage'),
                'terminal': status['terminal']['reason'], 'promotions': len(evidence['incumbent_promotions']),
                'source': sources.label(path),
            })
        if not replay.get('rounds'):
            trajectory.append({'phase': phase, 'study': name, 'round': None,
                               'status': 'baseline only', 'terminal': status['terminal']['reason'],
                               'promotions': len(evidence['incumbent_promotions']), 'source': sources.label(path)})
    return studies, qualification, trajectory, list(assessments.values())


def _add_feasibility_studies(sources, studies, qualification):
    pilots = (
        ('v5-feasibility-2026-12-03', 'Standalone feasibility', '*-execution.json', 'case_id'),
        ('v5-feasibility-retest-2026-12-03', 'Feasibility retest', 'dispatch-summary.json', 'results'),
        ('v5-tool-execution-feasibility-2026-12-03', 'Tool execution', 'dispatch-summary.json', 'results'),
        ('v5-designer-coverage-feasibility-2026-12-03', 'Designer coverage', 'dispatch-summary.json', 'results'),
        ('v5-objective-driven-proposal', 'Objective-driven Case', 'verified-experiment-report.json', 'case_id'),
        ('v5-exploratory-completion-cost-proposal', 'Exploratory completion cost',
         'verified-experiment-report.json', 'case_id'),
    )
    for name, label, register, field in pilots:
        root = sources.runs / name
        paths = sorted(root.glob(register))
        if not paths:
            raise ValueError(f'Missing live authoring register for {name}')
        registered = set()
        for path in paths:
            value = sources.read(path)[field]
            registered.update(value if isinstance(value, dict) else [value])
        retained = {path.name for path in (root / 'v5-cases').glob('*') if path.is_dir()}
        if registered != retained:
            raise ValueError(f'Qualification roster differs from the retained study: {name}')
        studies.append({'study': name, 'label': label, 'commissioned': len(registered),
                        'source': [sources.label(path) for path in paths]})
        qualification.extend(_qualification_case(sources, root, case_id) for case_id in sorted(registered))


def _qualification_case(sources, root, case_id):
    path = root / 'v5-cases' / case_id / 'result.json'
    case = sources.read(path) if path.is_file() else {}
    if case and case['case_id'] != case_id:
        raise ValueError(f'Case result identity differs at {root.name}/{case_id}')
    return {
        'study': root.name, 'case_id': case_id, 'disposition': case.get('disposition'),
        'admitted': case.get('admission') is not None if case else None,
        'final_result_retained': bool(case), 'reason': case.get('reason'), 'attempts': case.get('attempts'),
        'objective_status': (case.get('objective_outcome') or {}).get('status'),
        'reported_usd': case.get('reported_usd'), 'reserved_usd': case.get('reserved_usd'),
        'source': sources.label(path) if case else None,
    }


def _add_assessment(assessments: dict, row: dict, source: str) -> None:
    identity = row['run_id']
    if identity in assessments:
        return
    cases = [{**{key: case.get(key) for key in ('case_id', 'outcome', 'tp', 'operational_failure')},
              'fp': len(case['fp']), 'fn': len(case['fn']),
              'proofs': [{key: proof.get(key) for key in ('target_id', 'state', 'coverage_bounds', 'multi_source')}
                         for proof in case.get('proofs', [])]} for case in row['cases']]
    assessment = row['assessment']
    assessments[identity] = {key: value for key, value in row.items()
                             if key not in ('cases', 'operations', 'assessment')}
    assessments[identity]['assessment'] = {
        key: assessment[key] for key in ('evaluator', 'plan_sha256', 'score_bounds', 'target_summary',
                                         'state', 'reliability_policy', 'campaign_stop') if key in assessment
    } if assessment is not None else None
    operations = {key: value for key, value in row['operations'].items() if key != 'graph_receipts'}
    operations['graph_receipts_count'] = len(row['operations']['graph_receipts'])
    assessments[identity].update({'source': source, 'cases': cases, 'operations': operations})
