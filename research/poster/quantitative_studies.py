"""Read the extra retained records needed beyond the M1/M2 poster snapshot."""
from collections import Counter
from datetime import datetime

from other_populations import _usd, _worker_timing


def successful_u8(base, sources):
    arms = [arm.copy() for arm in base['arms'] if arm['packet'] == 'comparison-v2']
    if {arm['arm'] for arm in arms if arm['completed']} != {'standard', 'dense'}:
        raise ValueError('Expected the successful paid U8 pair')
    standard, dense = arms
    root, member = standard['source'].split('/', 1)
    archive = sources.runs / root
    report = sources.sealed(archive, member)
    timing = _settled_u8_stages(archive, report['attempts'], sources)
    for arm in arms:
        result = report['arms'][arm['arm']]
        stages = [record for record in base['attempts']
                  if record['packet'] == arm['packet'] and record['arm'] == arm['arm']]
        cost = _usd(stages, 'off_peak_usd')
        if (result['f1'] != arm['graph_f1'] or result['exact_reference_citations'] != arm['exact_reference_citations']
                or result['elapsed_seconds'] != arm['observed_wall_seconds'] or float(cost) != arm['completed_off_peak_usd']):
            raise ValueError(f'Settled U8 measurements disagree for {arm["arm"]}')
        arm.update({'adjudicated_recovered': result['tp'], 'adjudicated_reference': result['tp'] + result['fn'],
                    'formal_proof_completion': None, 'substantive_usefulness': None, 'review_effort': None})
    standard['receipt_extraction_seconds'] = timing['extraction']['span_seconds']
    dense['receipt_reconciliation_seconds'] = timing['reconciliation']['span_seconds']
    dense['receipt_discovery_seconds'], dense['receipt_discovery_basis'] = _worker_timing(
        [timing['graph_worker'], timing['evidence_worker']])
    for arm, names in [(standard, ('extraction',)), (dense, ('graph_worker', 'evidence_worker', 'reconciliation'))]:
        arm['receipt_timing'] = {key: timing[key] for key in names}
    standard['additional_exact_reference_citations'] = 0
    dense['additional_exact_reference_citations'] = report['comparison']['citations_net']
    if dense['exact_reference_citations'] - standard['exact_reference_citations'] != dense['additional_exact_reference_citations']:
        raise ValueError('U8 citation counts and net new matches disagree')
    return arms


def _settled_u8_stages(archive, attempts, sources):
    paid = archive / 'comparison-v2/paid'
    slots = {}
    for name, summary in attempts.items():
        start_path = _one(paid, f'external-invocations/*/attempts/{name}.started.json')
        finish_path = start_path.with_name(f'{name}.finished.json')
        started = sources.sealed(archive, start_path.relative_to(archive).as_posix())
        finished = sources.sealed(archive, finish_path.relative_to(archive).as_posix())
        response = sources.read(paid / f'responses/{name}.json', finished['artifact_sha256'])
        start = datetime.fromisoformat(started['created_at'])
        end = datetime.fromisoformat(finished['finished_at'])
        usage = finished['usage']
        if (finished['outcome'] != 'completed' or response['response']['usage'] != usage
                or (usage['input_tokens'], usage['cached_tokens'], usage['output_tokens'])
                != (summary['input_tokens'], summary['cache_hit_tokens'], summary['output_tokens'])
                or response['elapsed_seconds'] != summary['provider_elapsed_seconds']
                or start != datetime.fromisoformat(summary['started_at_hong_kong'])
                or end != datetime.fromisoformat(summary['ended_at_hong_kong'])):
            raise ValueError(f'Settled U8 receipt and sanitized totals differ for {name}')
        slots[name] = {'started_at': start.isoformat(), 'ended_at': end.isoformat(),
                       'span_seconds': (end - start).total_seconds(), 'usage': usage,
                       'source': sources.label(finish_path)}
    return slots


def authoring(base, sources):
    """Keep commissioning, generated records, vote agreement and admission distinct."""
    result = []
    for retained in base['qualification']:
        if not retained['source']:
            result.append(retained)
            continue
        path = sources.runs / retained['source']
        case = sources.read(path)
        study = path.parents[2]
        report_path, plan_path = study / 'verified-experiment-report.json', study / 'case-plan.json'
        detailed = report_path.is_file() and plan_path.is_file()
        report = sources.read(report_path) if detailed else {}
        plan = sources.read(plan_path)['request'] if detailed else {}
        if detailed and report['case_id'] != retained['case_id']:
            raise ValueError('Authoring report references a different retained Case')
        references = [sources.read(item) for item in sorted(path.parent.glob('sources-*.json'))]
        panels = case.get('panels') or []
        panel = panels[-1] if panels else {}
        seats = panel.get('seats') or {}
        votes = [item['counts'] for item in panel.get('votes', [])]
        outcome = case.get('objective_outcome') or {}
        admission = case.get('admission') or {}
        reference = admission.get('reference') or {}
        utility = outcome.get('utility') or {}
        threshold = (plan.get('qualification') or admission.get('qualification') or {}).get('threshold')
        if threshold is None and (path.parent / 'submission.json').is_file():
            submission = sources.read(path.parent / 'submission.json')
            threshold = submission.get('plan', {}).get('request', {}).get('qualification', {}).get('threshold')
        valid = sum(state == 'valid' for state in seats.values())
        result.append({
            **retained, 'objective': plan.get('objective'), 'criteria': case.get('criteria'),
            'cases_requested': 1, 'generated_frozen_case': bool(references or reference),
            'frozen_source_versions': len(references), 'additional_frozen_revisions': max(0, len(references) - 1),
            'reached_review_panel': bool(panels), 'qualification_rounds': outcome.get('qualification_rounds'),
            'valid_reviewer_seats': valid if panels else None, 'recorded_reviewer_seats': len(seats) if panels else None,
            'vote_threshold': threshold, 'propositions_voted': len(votes) if panels else None,
            'planned_reviewer_models': [seat['route']['model'] for seat in
                                        (plan.get('qualification') or {}).get('seats', [])],
            'observed_reviewer_models': dict(Counter(item['model'] for item in report.get('provider_attempts', [])
                                                     if item['stage'] in ('reviewer', 'review') and item['model'])),
            'paid_attempts': report.get('resource_usage', {}).get('attempts', case.get('attempts')),
            'unanimous_support': (sum(item['support'] == valid for item in votes) if valid else None),
            'majority_support': (sum(item['support'] >= threshold for item in votes) if threshold and panels else None),
            'admitted_edges': len(reference['graph_edges']) if reference else None,
            'formal_proofs': len(reference['proofs']) if reference else None,
            'documentary_realism': utility.get('documentary_realism'), 'natural_evidence': utility.get('natural_evidence'),
            'portfolio_contribution': utility.get('portfolio_contribution'),
            'criteria_met': outcome.get('criteria_met'), 'goal_status': outcome.get('status'),
            'elapsed_seconds': report.get('wall_seconds_from_execution_start'),
            'expenditure': report.get('resource_usage', {}).get('known_usd', case.get('reported_usd')),
            'detailed_report': sources.label(report_path) if detailed else None,
        })
    return result


def rsi_studies(sources):
    """Keep assessed scientific rounds, advisory decisions and pending work distinct."""
    baseline_path, graph_only = _replay(sources, 'rsi-direct-deepseek-final-readiness', 'live-study-replay-confirmation.json')
    recovered_path, recovered = _replay(sources, 'rsi-baseline-evaluation-recovery', 'live-study-replay-confirmation.json')
    exploratory_path, exploratory = _replay(sources, 'rsi-research-progress-continuation', 'live-study-replay-confirmation.json')
    coding_path, coding = _replay(sources, 'rsi-coding-recovery', 'live-study-replay-confirmation.json')
    initial = graph_only['fixed_baseline']
    baseline = recovered['fixed_baseline']
    incumbent = baseline['snapshot']
    if initial['snapshot'] != incumbent:
        raise ValueError('Initial and recovered RSI baselines use different snapshots')
    results = [{
        'step': 'Baseline graph-only', 'state': 'Incomplete', 'snapshot': incumbent,
        'incumbent_score': _score(initial), 'incumbent_delivery': _delivery(initial),
        'incumbent_run': initial['run_id'], 'source': sources.label(baseline_path),
    }, {
        'step': 'Baseline recovered', 'state': 'Established', 'snapshot': incumbent,
        'incumbent_score': _score(baseline), 'incumbent_delivery': _delivery(baseline),
        'incumbent_run': baseline['run_id'], 'source': sources.label(recovered_path),
    }]
    for name, replay, path in [('rsi-research-progress-continuation', exploratory, exploratory_path),
                               ('rsi-coding-recovery', coding, coding_path)]:
        for key, round_record in replay['rounds'].items():
            plan_path = _one(sources.runs / name / 'study', f'task-ledgers/*/coordinator/rounds/{key}/plan.json')
            plan = sources.read(plan_path)
            left = replay['fixed_baseline']
            if left['snapshot'] != incumbent:
                raise ValueError('RSI round roster differs from the recovered baseline')
            comparison = round_record.get('comparison')
            row = _rsi_decision(plan, sources.label(path), sources.label(plan_path))
            row.update({'snapshot': incumbent, 'incumbent_run': left['run_id'],
                        'incumbent_score': _score(left), 'incumbent_delivery': _delivery(left),
                        'state': ('Inconclusive · harness blocked' if comparison is None
                                  else {'supports': 'Supported', 'disconfirms': 'Disconfirmed',
                                        'inconclusive': 'Inconclusive'}[round_record['verdict']]),
                        'scientific_verdict': round_record['verdict'], 'reason': round_record.get('reason'),
                        'promotion_count': len(replay['promotions'])})
            if comparison:
                if plan['digest'] != round_record['precommitment'] or left['run_id'] != comparison['left']['run_id']:
                    raise ValueError('Completed RSI comparison differs from the retained precommitment')
                right = comparison['right']
                row.update({'candidate_run': right['run_id'], 'candidate_score': _score(right),
                            'candidate_delivery': _delivery(right), 'change': round_record['bounds'],
                            'graph_f1_change': comparison['deltas'].get('graph_f1'),
                            'scientific_verdict': round_record['hypothesis_disposition'],
                            'decision_guardrails': round_record['guardrails'],
                            'delivery_transitions': _rsi_delivery_changes(comparison['left'], right)})
            results.append(row)

    checkpoints = []
    for name, file in (
        ('rsi-recursive-decision', 'live-checkpoint-replay-confirmation.json'),
        ('rsi-progress-aware-decision', 'live-team-replay-confirmation.json'),
        ('rsi-team-handoff-recovery', 'live-recovery-replay-confirmation.json'),
        ('rsi-proposal-feasibility', 'live-correction-verified.json'),
    ):
        path, replay = _replay(sources, name, file)
        decision = replay.get('recursive_decision') or {}
        selected = decision.get('proposal') or {}
        proposal = selected.get('proposal')
        terminal = replay['status']['terminal']
        checkpoints.append({
            'checkpoint': name, 'state': terminal.get('reason'), 'interpretation': terminal.get('interpretation'),
            'new_scientific_rounds': len(replay['rounds']), 'promotion_count': len(replay['promotions']),
            'snapshot': replay['fixed_baseline']['snapshot'], 'proposal': selected.get('round_id'),
            'proposal_digest': (proposal or {}).get('digest'),
            'proposal_thresholds': (proposal or {}).get('plan', {}).get('outcome'),
            'source': sources.label(path),
        })
    latest, replay = _replay(sources, 'rsi-proposal-feasibility', 'live-correction-verified.json')
    follow_on = latest.with_name('frozen-follow-on-experiment-plan.json')
    commitment = sources.read(follow_on)
    proposal = replay['recursive_decision']['proposal']['proposal']
    if proposal['digest'] != commitment['selected_proposal']['digest']:
        raise ValueError('Pending RSI proposal differs from the Coordinator decision')
    row = _rsi_decision(proposal, sources.label(latest), sources.label(follow_on))
    comparator = replay['fixed_baseline']
    if comparator['snapshot'] != incumbent or comparator['run_id'] != commitment['comparator']['run_id']:
        raise ValueError('Pending proposal comparability differs from the fixed baseline')
    prepared = sources.runs / 'rsi-confirmed-follow-on'
    live_results = list((prepared / 'study').glob('*/v5-report.json'))
    if live_results:
        raise ValueError('A newer confirmed follow-on outcome needs review before recording a pending status')
    preflight_path = _one(prepared, 'acb*/native-preflight.json')
    preflight = sources.read(preflight_path)
    row['follow_on_preflight'] = {'source': sources.label(preflight_path), 'revision': preflight['revision']}
    row.update({'state': 'Pending paired evaluation', 'snapshot': incumbent, 'incumbent_run': comparator['run_id'],
                'incumbent_score': _score(comparator), 'incumbent_delivery': _delivery(comparator),
                'promotion_count': len(replay['promotions'])})
    results.append(row)
    return results, checkpoints


def _one(root, pattern):
    paths = sorted(root.glob(pattern))
    if len(paths) != 1:
        raise ValueError(f'Expected one retained artifact in {root.name} matching {pattern}')
    return paths[0]


def _replay(sources, study, file):
    path = _one(sources.runs / study, f'**/{file}')
    return path, sources.read(path)


def _rsi_decision(record, source, commitment):
    plan = record['plan']
    intervention = plan['intervention']
    return {
        'step': plan['round_id'], 'source': source, 'commitment_source': commitment, 'digest': record['digest'],
        'hypothesis': plan['hypothesis']['prediction'], 'intervention': intervention['specification'],
        'comparator': intervention['comparator'], 'architecture_parent': intervention['parent'],
        'thresholds': plan['outcome'], 'guardrails': plan['guardrails'],
    }


def _score(row):
    assessment = row.get('assessment') or {}
    measured = row.get('evidence_adjusted_f1')
    return {'graph_f1': row.get('graph_f1'), 'evidence_adjusted_f1': measured,
            'bounds': (assessment.get('score_bounds') or {}).get('evidence_adjusted_f1') if measured is not None else None}


def _delivery(row):
    return dict(Counter(case['outcome'] for case in row['cases']))


def _rsi_delivery_changes(left, right):
    before = {case['case_id']: case for case in left['cases']}
    after = {case['case_id']: case for case in right['cases']}
    if before.keys() != after.keys():
        raise ValueError('Evaluated RSI comparison has unmatched Conditions')
    return [{'case_id': key, 'before': before[key]['outcome'], 'after': after[key]['outcome'],
             'before_failure': before[key].get('operational_failure'),
             'after_failure': after[key].get('operational_failure')}
            for key in before if before[key]['outcome'] != after[key]['outcome']]
