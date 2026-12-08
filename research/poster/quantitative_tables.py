"""Compact editable tables derived from the same data as the poster plots."""
from collections import Counter
from dataclasses import dataclass
from statistics import mean
from textwrap import fill

import matplotlib.pyplot as plt

from quantitative_data import EAF, GRAPH, MULTI, PROOF, RETRIEVAL
from quantitative_style import FAMILY_COLORS, INK, SHORT_FAMILY
from replication_data import archive_timing

DASH = '—'


@dataclass
class Table:
    headers: tuple[str, ...]
    rows: list[tuple[str, ...]]
    widths: tuple[float, ...]
    label_colors: list[str] | None = None
    width: float = 11.4


def inventory(data, overlay=None):
    return {
        'architecture/results': architecture_table(data['architecture']['designs'], overlay),
        'reflection/matched_results': reflection_table(data['reflection']['means']),
        'retrieval/comparison': retrieval_table(data),
        'retrieval/whole_provider_savings': whole_provider_savings_table(data['retrieval']['pairs']),
        'live-u8/paired_comparison': u8_table(data['live_u8']['successful_pair']),
        'authoring/objective_trials': objective_trials(data['authoring']['attempts']),
        'authoring/cohort_outcomes': authoring_cohorts(data['authoring']),
        'rsi/hypotheses_and_findings': rsi_table(data['rsi']['trajectory']),
        'rsi/decision_checkpoints': checkpoint_table(data['rsi']['checkpoints']),
    }


def architecture_table(designs, overlay=None):
    if overlay is not None:
        designs = archive_timing(designs, overlay)
    rows = [row for family in FAMILY_COLORS for row in designs if row['family'] == family]
    replicated = overlay['designs'] if overlay else []
    rows += replicated
    headers = ('Agent Design', 'Pattern family', 'Graph\nF1', 'E-Adj.\nF1', 'Proof\nCompletion',
               'Multi-Source\nCoverage', 'Provider\ncost (USD)', 'Pipeline\ntime (s)', 'Graphs\npublished')
    widths = (.223, .159, .068, .078, .079, .084, .116, .086, .107)
    records = [_architecture_record(row) for row in rows]
    if replicated:
        headers = (*headers[:6], 'Provider cost\n(USD / run)', 'Reconstructed\nruntime (s / run)',
                   headers[-1], 'Series')
        widths = (.223, .155, .068, .078, .079, .084, .113, .108, .098, .102)
        records = [(*record, row.get('series', 'Historical')) for row, record in zip(rows, records, strict=True)]
    return Table(headers, records, widths, [FAMILY_COLORS[row['family']] for row in rows],
                 width=14.1 if replicated else 12.8)


def _architecture_record(row):
    return (row['label'], _table_family(row['family']),
            *(_percent(row['scores'].get(metric)) for metric in (GRAPH, EAF, PROOF, MULTI)), _cost(row['cache_aware_cost']),
            _number(row['reconstructed_seconds'], '.0f'), f'{row["published"]}/{row["qualified_conditions"]}')


def _table_family(family):
    label = SHORT_FAMILY[family]
    return 'Parallelization /\nCollaboration' if label.startswith('Parallelization') else label


def reflection_table(rows):
    return Table(
        ('Intervention', 'Matched control', 'Evidence basis', 'Δ Graph F1\n(pp)', 'Δ E-Adj. F1\n(pp)',
         'Δ Proof\n(pp)', 'Δ Multi-Source\n(pp)', 'Δ Published\ngraphs'),
        [(row['label'], row['control'], row['evidence_basis'].replace('supplementary paired semantic', 'Supplementary\nsemantic'),
          *(_delta(row['scores'].get(key)) for key in (GRAPH, EAF, PROOF, MULTI)), f'{row["published_delta"]:+d}')
         for row in rows],
        (.225, .15, .14, .095, .104, .085, .108, .093), width=12.3,
    )


def retrieval_table(data):
    rows = [row for row in data['architecture']['designs'] if row['design_id'] in RETRIEVAL]
    return Table(
        ('Agent Design', 'Graph\nF1', 'E-Adj.\nF1', 'Proof\nCompletion', 'Multi-Source\nCoverage', 'Graphs\npublished',
         'Reconcile input\nA / B (tokens)', 'Whole provider\ncost (USD)', 'Local retrieval\n(s / arm)'),
        [(row['label'], *(_percent(row['scores'].get(key)) for key in (GRAPH, EAF, PROOF, MULTI)),
          f'{row["published"]}/{row["qualified_conditions"]}',
          ' / '.join(_number(value, ',d') for value in row['reconciliation_input_by_arm'].values()),
          _cost(row['cache_aware_cost']), _number(row['retrieval_seconds'], '.1f')) for row in rows],
        (.169, .068, .088, .086, .097, .075, .136, .113, .107),
        [FAMILY_COLORS[row['family']] for row in rows], width=12,
    )


def whole_provider_savings_table(pairs):
    rows = []
    for design in RETRIEVAL[1:]:
        left, right = sorted((row for row in pairs if row['design_id'] == design), key=lambda row: row['arm'])
        values = [row['whole_architecture_cache_saving'] for row in (left, right)]
        whole_saving = {edge: mean(item[edge] for item in values)
                        if all(item[edge] is not None for item in values) else None for edge in ('lower', 'upper')}
        rows.append((left['label'], *(_percent(value) for value in values), _percent(whole_saving)))
    return Table(('Retrieval treatment', 'Arm A saving', 'Arm B saving', 'Equal-arm saving'),
                 rows, (.34, .20, .20, .26), width=7.0)


def u8_table(arms):
    return Table(
        ('Private analysis', 'Graph\nF1', 'Reference\nrelationships', 'Exact reference\ncitations', 'Extra exact\ncitations',
         'Observed time\n(s)', 'Provider cost\n(off-peak USD)'),
        [('Standard single-pass' if arm['arm'] == 'standard' else 'Dense RAG',
          _percent({'lower': arm['graph_f1'], 'upper': arm['graph_f1']}),
          f'{arm["adjudicated_recovered"]}/{arm["adjudicated_reference"]}',
          f'{arm["exact_reference_citations"]}/{arm["reference_citations"]}',
          f'{arm["additional_exact_reference_citations"]:+d}', _number(arm['observed_wall_seconds'], '.2f'),
          _number(arm['completed_off_peak_usd'], '.6f')) for arm in arms],
        (.205, .095, .139, .15, .114, .135, .162), width=8.9,
    )


def objective_trials(cases):
    detailed = [row for row in cases if row['detailed_report']]
    columns = []
    for row in detailed:
        criteria = {value['criterion']['unit']: value for value in row['criteria']}
        sources = criteria['sources']
        proofs = criteria['formal_targets']
        panel = (f'{row["valid_reviewer_seats"]}/{len(row["planned_reviewer_models"])} valid'
                 if row['reached_review_panel'] else 'Not reached')
        majority = (f'{row["majority_support"]} cleared threshold\n{row["unanimous_support"]}/{row["propositions_voted"]} unanimous'
                    if row['majority_support'] is not None else DASH)
        columns.append((
            'Relationship coverage',
            f'{sources["criterion"]["minimum"]}–{sources["criterion"]["maximum"]} Sources\n≥{proofs["criterion"]["minimum"]} approved proof',
            f'1 / {int(row["generated_frozen_case"])}',
            panel, majority,
            f'{sources["actual"]} Sources / {proofs["actual"]} proofs',
            (row['documentary_realism'] or 'Unmeasured').capitalize(),
            row['disposition'].capitalize(), (row['goal_status'] or 'Unmeasured').capitalize(),
            str(row['additional_frozen_revisions']), _number(row['elapsed_seconds'], '.1f'),
            _number(float(row['expenditure']), '.5f'),
            'Documentary utility concern' if row['admitted'] else 'Source draft validation failed',
        ))
    observations = ('Owner objective', 'Owner criteria', 'Cases requested / frozen', 'Blind reviewer seats',
                    'Proposition votes', 'Criteria observed', 'Realism assessment', 'Scientific admission',
                    'Goal attainment', 'Additional frozen revisions', 'Elapsed wall time (s)', 'Provider-reported spend (USD)',
                    'Limiting outcome')
    labels = {'v5-objective-driven-proposal': 'Objective-driven attempt',
              'v5-exploratory-completion-cost-proposal': 'Exploratory completion-cost attempt'}
    return Table(('Measure', *(labels[row['study']] for row in detailed)),
                 list(zip(observations, *columns, strict=True)), (.34, .31, .35), width=9.5)


def authoring_cohorts(data):
    rows = []
    for study in data['studies']:
        cases = [row for row in data['attempts'] if row['study'] == study['study']]
        results = Counter(row['disposition'] for row in cases if row.get('disposition'))
        outcome = ', '.join(f'{count} {name.replace("_", " ")}' for name, count in sorted(results.items()))
        rows.append((study['label'], str(study['commissioned']),
                     str(sum(row.get('generated_frozen_case') is True for row in cases)),
                     str(sum(row.get('reached_review_panel') is True for row in cases)),
                     str(sum(row.get('admitted') is True for row in cases)), outcome or DASH))
    return Table(('Live cohort', 'Requested', 'Frozen\nSources', 'Review\npanel', 'Admitted', 'Final dispositions'),
                 rows, (.27, .107, .10, .10, .103, .32), width=10.8)


def rsi_table(rows):
    labels = [
        ('Start · Hackathon Baseline', 'Freeze the starting comparator'),
        ('Baseline recovery', 'Recover semantic assessment for the incumbent'),
        ('R1 · Source pooling', 'Require separate Evidence from each asserting Source'),
        ('R2 · Emit all support', 'Require distinct quotations and resolve local trust references'),
        ('R3 · Mandatory multi-quote', 'Require verbatim support for each contributing clause'),
        ('R2 · Coding recovery', 'Deliver the same R2 prompt intervention for paired evaluation'),
        ('R4 · Confirmed follow-on', 'Append a scoped Evidence and delivery instruction to baseline'),
    ]
    result = []
    for row, (label, hypothesis) in zip(rows, labels, strict=True):
        thresholds = row.get('thresholds')
        gate = (f'≥{100 * thresholds["support_at_least"]:+.2f} pp\n≤{100 * thresholds["disconfirm_at_most"]:+.2f} pp'
                if thresholds else DASH)
        score = row.get('candidate_score') or {}
        incumbent = row['incumbent_score']
        graph = f'{incumbent["graph_f1"]:.1%}'
        candidate_eaf = _percent(score.get('bounds'))
        if score:
            graph += f' /\n{score["graph_f1"]:.1%}'
            graph += f'\n{100 * row["graph_f1_change"]:+.2f} pp'
            candidate_eaf += f'\n{_delta(row["change"])} pp'
        delivered = row.get('candidate_delivery') or row['incumbent_delivery']
        outcomes = fill(row['state'].replace(' · ', '\n'), 18)
        if score:
            outcomes += '\nIncumbent retained'
        result.append((label, fill(hypothesis, 37), 'Hackathon Baseline', gate, _percent(incumbent.get('bounds')),
                       candidate_eaf, graph, f'{delivered.get("scored", 0)}/{sum(delivered.values())}'
                       if not thresholds or score else DASH, outcomes))
    return Table(('Round', 'Hypothesis / intervention', 'Matched\ncomparator', 'Filed Δ gates\nSupport /\ndisconfirm',
                  'Incumbent\nE-Adj. F1', 'Candidate\nE-Adj. F1', 'Graph F1\nI / C', 'Graphs\nscored', 'Outcome'),
                 result, (.152, .255, .118, .116, .082, .081, .077, .066, .124), width=14.4)


def checkpoint_table(rows):
    labels = (
        ('Recursive decision', 'Request limit reached'),
        ('Specialist decision', 'Progress limit after rejected handoff'),
        ('Shared handoff recovery', 'Selected proposal; feasibility review remained'),
        ('Proposal feasibility correction', 'Selected feasible follow-on; evaluation pending'),
    )
    return Table(('Live checkpoint', 'Operational outcome', 'New scientific\nrounds', 'Promotions'),
                 [(label, disposition, str(row['new_scientific_rounds']), str(row['promotion_count']))
                  for row, (label, disposition) in zip(rows, labels, strict=True)],
                 (.27, .49, .14, .10), width=9.2)


def _number(value, form):
    return DASH if value is None else format(value, form)


def _percent(bound):
    if not bound or bound['lower'] is None:
        return DASH
    lower, upper = bound['lower'], bound['upper']
    if lower == upper:
        return f'{lower:.1%}'
    return f'{100 * lower:.1f}–{100 * upper:.1f}%'


def _delta(bound):
    if not bound or bound['lower'] is None:
        return DASH
    lower, upper = (100 * bound[edge] for edge in ('lower', 'upper'))
    if lower == upper:
        return f'{lower:+.2f}' if lower else '0'
    return f'{lower:+.2f}–{upper:+.2f}'


def _cost(bound):
    lower, upper = bound['lower'], bound['upper']
    if lower is None:
        return DASH
    if upper is None:
        return f'≥{lower:.3f}'
    return f'{lower:.3f}' if lower == upper else f'{lower:.3f}–{upper:.3f}'


def render_table(data):
    heights = [max(value.count('\n') + 1 for value in row) for row in [data.headers, *data.rows]]
    fig, ax = plt.subplots(figsize=(data.width, .22 + sum(heights) * .28))
    ax.axis('off')
    normalized_widths = [value / sum(data.widths) for value in data.widths]
    table = ax.table(cellText=data.rows, colLabels=data.headers, colWidths=normalized_widths,
                     cellLoc='left', colLoc='left', bbox=(0, 0, 1, 1))
    table.auto_set_font_size(False)
    table.set_fontsize(9.4)
    for (row, column), cell in table.get_celld().items():
        cell.set_height(heights[row] / sum(heights))
        cell.set_edgecolor('#d7dfe3')
        cell.set_linewidth(.55)
        cell.PAD = .045
        cell.set_facecolor('#e7eef0' if row == 0 else '#f2f5f6' if row % 2 == 0 else 'white')
        cell.get_text().set_color(data.label_colors[row - 1] if data.label_colors and row and not column else INK)
        if row == 0:
            cell.get_text().set_weight('bold')
    fig.subplots_adjust(left=.014, right=.986, bottom=.028, top=.978)
    return fig


def write_markdown(path, data):
    def line(fields):
        escaped = [value.replace('|', '\\|').replace('\n', '<br>') for value in fields]
        return '| ' + ' | '.join(escaped) + ' |'

    values = [line(data.headers), line(['---'] * len(data.headers)), *(line(row) for row in data.rows)]
    path.write_text('\n'.join(values) + '\n')
