"""Render the numbered functional chart inventory from the canonical export."""
from collections import Counter
from functools import partial
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator, PercentFormatter

from style import FAMILIES, STAGE_COLORS

GRAPH = 'graph_f1'
EAF = 'evidence_adjusted_f1'
SUPPORT = 'evidence_support'
PROOF = 'proof_completion'
MULTI = 'multi_source_coverage'
QUALITY_LABELS = {GRAPH: 'Graph F1', EAF: 'Evidence-Adjusted F1', SUPPORT: 'Evidence Support',
                  PROOF: 'Proof Completion', MULTI: 'Multi-Source Coverage'}
HYBRID = 'hybrid-reconciliation'
RETRIEVAL = (HYBRID, 'bm25-hybrid-reconciliation', 'dense-hybrid-reconciliation',
             'lexical-dense-hybrid-reconciliation')
LATENCY = 'reconstructed_operational_seconds'
V4_SCOPE = 'Benchmark v4 · 34 qualified Conditions per arm · equal-weight Arms A and B'
TIMING_SCOPE = 'Benchmark v4 · reconstructed 35-slot stage sums · research evaluation excluded'
COST_LABEL = 'Whole graph architecture, reference peak USD per 35-slot arm'
LATENCY_LABEL = 'Reconstructed pipeline seconds per 35-slot arm'


def score(row, metric):
    if metric == GRAPH:
        return row[GRAPH], row[GRAPH]
    bound = row['metrics'].get(metric, {})
    return bound.get('lower'), bound.get('upper')


def _page(number, title, subtitle, *, size=(11.5, 6.5), cols=1, width_ratios=None):
    fig, axes = plt.subplots(1, cols, figsize=size, squeeze=False,
                             gridspec_kw={'width_ratios': width_ratios} if width_ratios else None)
    fig.text(.035, .965, f'{number:02d}   {title}', fontsize=18, weight='bold', va='top')
    fig.text(.035, .904, subtitle, fontsize=10, va='top', color='#4d606c')
    return fig, list(axes[0])


def _bounds(ax, bounds, position, color, *, vertical=False, marker='o'):
    low, high = bounds
    plot = (lambda xx, yy, **style: ax.plot(yy, xx, **style)) if vertical else ax.plot
    if low is None:
        return
    if high is None:
        plot(low, position, marker='>', color=color, linestyle='none', markersize=8)
    elif low == high:
        plot(low, position, marker=marker, color=color, linestyle='none', markersize=6)
    else:
        plot([low, high], [position, position], color=color, linewidth=2.2)
        plot([low, high], [position, position], marker='_' if vertical else '|', linestyle='none',
             color=color, markersize=9)


def _score_grid(number, title, rows, metrics, subtitle=V4_SCOPE, *, availability=False, focused=False):
    panels = len(metrics) + availability
    height = max(4.3, 2.3 + .37 * len(rows))
    fig, axes = _page(number, title, subtitle, size=(max(10, 4.1 + 2.4 * panels), height), cols=panels)
    fig.subplots_adjust(left=.29 if panels > 1 else .32, right=.98, top=.76, bottom=.2, wspace=.21)
    n = len(rows)
    for column, (metric, ax) in enumerate(zip(metrics, axes)):
        for index, row in enumerate(rows):
            bound = score(row, metric)
            _bounds(ax, bound, index, FAMILIES[row['family']])
            if bound[0] is None:
                ax.text(.02, index, 'Unavailable', va='center', color='#596975', fontsize=9)
            elif focused:
                label = (f'{bound[0]:.1%}' if bound[0] == bound[1]
                         else f'{100 * bound[0]:.1f}–{100 * bound[1]:.1f}%')
                ax.annotate(label, (bound[0], index), xytext=(-7, 0), textcoords='offset points',
                            va='center', ha='right', fontsize=8)
        ax.set_xlabel(QUALITY_LABELS[metric], fontsize=10)
        ax.set_xlim(0, 1.04)
        ax.set_xticks([0, .5, 1] if panels > 2 else [0, .25, .5, .75, 1])
        ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.grid(axis='x')
        _row_labels(ax, rows, column == 0)
    if availability:
        ax = axes[-1]
        maximum = 2 * rows[0]['qualified_conditions_per_arm']
        for index, row in enumerate(rows):
            value = row['graphs_published']
            ax.barh(index, value, color=FAMILIES[row['family']], height=.42)
            ax.text(value - 1, index, f'{value}/{maximum}', color='white', ha='right', va='center', fontsize=9)
        ax.set_xlim(0, maximum)
        ax.set_xlabel('Qualified graphs published', fontsize=10)
        ax.xaxis.set_major_locator(MaxNLocator(4, integer=True))
        _row_labels(ax, rows, False)
    for ax in axes:
        ax.set_ylim(n - .54, -.53)
    present = {row['family'] for row in rows}
    fig.legend(handles=[Line2D([0], [0], color=color, marker='o', lw=0, label=family)
                        for family, color in FAMILIES.items() if family in present],
               loc='lower center', bbox_to_anchor=(.55, .03), ncol=len(present), fontsize=9)
    return fig


def _row_labels(ax, rows, visible):
    ax.set_yticks(range(len(rows)), [row['label'] for row in rows] if visible else [''] * len(rows))
    ax.tick_params(axis='y', length=0)


def _tradeoff(number, title, rows, x_field, y_field):
    subtitle = V4_SCOPE
    timing = x_field == LATENCY or y_field == LATENCY
    if timing:
        subtitle = TIMING_SCOPE
    fig, (ax,) = _page(number, title, subtitle, size=(12, 6.7))
    fig.subplots_adjust(left=.085, right=.69, top=.83, bottom=.18)
    x_values, y_values = [], []
    for index, row in enumerate(rows, start=1):
        x = _value(row, x_field)
        y = _value(row, y_field)
        color = FAMILIES[row['family']]
        if x[0] is None or y[0] is None:
            continue
        xpos = (x[0] + x[1]) / 2 if x[1] is not None else x[0]
        ypos = (y[0] + y[1]) / 2 if y[1] is not None else y[0]
        x_values.extend(value for value in x if value is not None)
        y_values.extend(value for value in y if value is not None)
        _bounds(ax, x, ypos, color)
        _bounds(ax, y, xpos, color, vertical=True, marker='')
        # Point numbers are positioned via the key so near-identical results remain readable.
        dx, dy = _number_offset(index, x_field, y_field)
        ax.annotate(str(index), (xpos, ypos), xytext=(dx, dy), textcoords='offset points', fontsize=8,
                    color=color, weight='bold', ha='center', va='center',
                    bbox={'boxstyle': 'round,pad=.11', 'facecolor': 'white', 'edgecolor': 'none', 'alpha': .87},
                    arrowprops={'arrowstyle': '-', 'color': color, 'linewidth': .55, 'shrinkB': 3})
    _scatter_axis(ax, 'x', x_field, x_values)
    _scatter_axis(ax, 'y', y_field, y_values)
    if x_field == GRAPH and y_field == EAF:
        ax.plot([0, 1], [0, 1], color='#aeb9bd', linewidth=1, ls='--', zorder=0)
    ax.grid()
    for index, row in enumerate(rows, start=1):
        missing = _value(row, x_field)[0] is None or _value(row, y_field)[0] is None
        label = f'{index:>2}   {row["label"]}' + ('  [missing]' if missing else '')
        fig.text(.715, .798 - (index - 1) * .044, label, color=FAMILIES[row['family']], fontsize=9.5, va='top')
    if 'cost' in (x_field, y_field):
        foot = 'Capped mark = retained cost bounds.'
        if x_field == 'cost':
            foot += ' Right arrow = known subtotal with no verified upper bound.'
        fig.text(.085, .06, foot,
                 fontsize=9, color='#4d606c')
    elif timing:
        fig.text(.085, .06, 'Measured provider and local stages are composed across the roster. See chart 10 for coverage.',
                 fontsize=9, color='#4d606c')
    return fig


def _number_offset(index, x, y):
    # Layout offsets are independent of the numerical data and keep the 12 stable IDs readable.
    if x == GRAPH:
        offsets = [(-18, -12), (-10, 15), (15, -7), (-15, 13), (-28, -13), (-7, 25),
                   (7, -16), (-26, 17), (22, -8), (17, 18), (-12, -13), (28, 7)]
    elif x == LATENCY and y != 'cost':
        offsets = [(-12, -13), (13, 13), (13, 12), (-13, 11), (12, 12), (6, 15),
                   (-12, -14), (-15, 4), (16, 8), (8, -13), (-12, -12), (12, 11)]
    elif x == 'cost':
        offsets = [(-12, -12), (-10, -15), (17, 14), (-13, 11), (12, 12), (-8, 33),
                   (15, 10), (-15, -12), (15, 13), (18, -11), (12, -12), (26, 13)]
    else:
        offsets = [(-12, -12), (13, 12), (12, -10), (-13, 11), (12, 12), (-8, 33),
                   (-12, -14), (-15, -12), (15, 13), (18, -11), (12, -12), (26, 13)]
    return offsets[index - 1]


def _value(row, field):
    if field == 'cost':
        return row[field]['lower'], row[field]['upper']
    if field == LATENCY:
        return row[field], row[field]
    return score(row, field)


def _scatter_axis(ax, direction, field, values):
    setter = ax.set_xlim if direction == 'x' else ax.set_ylim
    label = ax.set_xlabel if direction == 'x' else ax.set_ylabel
    axis = ax.xaxis if direction == 'x' else ax.yaxis
    if field in QUALITY_LABELS:
        setter(0, 1.02)
        axis.set_major_formatter(PercentFormatter(1, decimals=0))
        label(QUALITY_LABELS[field])
    else:
        setter(0, max(values, default=1) * 1.14)
        label(COST_LABEL if field == 'cost' else LATENCY_LABEL)


def _timing_chart(rows):
    fig, (ax,) = _page(10, 'Execution-stage time and coverage', TIMING_SCOPE, size=(12, 7.55))
    fig.subplots_adjust(left=.28, right=.95, top=.81, bottom=.22)
    names = {'parallel_discovery': 'Parallel Discovery pair', 'local_graph': 'Local edit / graph'}
    for index, row in enumerate(rows):
        start = 0
        for stage, color in STAGE_COLORS.items():
            seconds = row['stages'].get(stage)
            if seconds is not None:
                ax.barh(index, seconds, left=start, height=.57, color=color)
                start += seconds
        if row[LATENCY] is None:
            ax.plot(start, index, marker='>', color='#354653')
            ax.annotate('partial', (start, index), xytext=(6, 0), va='center',
                        textcoords='offset points', fontsize=9, color='#354653')
    _row_labels(ax, rows, True)
    ax.invert_yaxis()
    ax.set_xlabel(LATENCY_LABEL)
    ax.set_xlim(left=0, right=ax.get_xlim()[1] * 1.1)
    ax.grid(axis='x')
    fig.legend(handles=[Line2D([0], [0], color=color, lw=6, label=names.get(stage, stage.replace('_', ' ').title()))
                        for stage, color in STAGE_COLORS.items()], loc='lower center', bbox_to_anchor=(.55, .075),
               ncol=4, fontsize=9)
    fig.text(.28, .05, 'Partial bars show known components. Child graph finalization was not timed.',
             fontsize=9, color='#4d606c')
    return fig


def _savings_chart(savings):
    fig, axes = _page(14, 'Retrieval input and provider cost savings',
                      'Benchmark v4 · reconciliation stage relative to matched full-context Hybrid',
                      size=(13, 5.1), cols=3, width_ratios=[.9, 1.24, 1.24])
    fig.subplots_adjust(left=.135, right=.98, top=.74, bottom=.22, wspace=.27)
    names = ('BM25', 'Dense', 'RRF')
    panels = [('matched_input_tokens', 'Matched input tokens'), ('cache_aware_reconciliation_usd', 'Cache-aware cost'),
              ('uncached_reconciliation_usd', 'Uncached cost scenario')]
    for ax, (metric, label) in zip(axes, panels, strict=True):
        values = {row['architecture']: row for row in savings if row['metric'] == metric
                  and row['arm'] == 'equal_arm_mean' and row['comparator'] == 'Full context'}
        for i, name in enumerate(names):
            row = values.get(name, {})
            _bounds(ax, (row.get('lower'), row.get('upper')), i, FAMILIES['Retrieval'])
            if row.get('lower') is None:
                ax.text(.03, i, 'Unavailable', color='#4d606c', va='center', fontsize=9)
        ax.axvline(0, color='#9daab0', lw=1)
        ax.set_ylim(2.55, -.55)
        ax.set_yticks(range(3), names if ax is axes[0] else [''] * 3)
        ax.tick_params(axis='y', length=0)
        ax.set_xlabel(label)
        ax.xaxis.set_major_locator(MaxNLocator(5))
        ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.grid(axis='x')
        if metric == 'matched_input_tokens':
            ax.set_xlim(0, .23)
    fig.text(.135, .07, 'Negative savings mean higher cost. Intervals include unknown usage. Horizontal scales differ by panel.',
             fontsize=9, color='#4d606c')
    return fig


def _u8_panels(number, title, subtitle, rows, *, height=4.9):
    fig, axes = _page(number, title, subtitle, size=(10.8, height), cols=2)
    fig.subplots_adjust(left=.09, right=.965, top=.74, bottom=.22, wspace=.25)
    for i, ax in enumerate(axes, start=1):
        pair = [row for row in rows if row['packet'] == f'comparison-v{i}']
        ax.set_title('Original prompt' if i == 1 else 'Revised Discovery prompt', loc='left', pad=10)
        ax.set_xticks([0, 1], ['Standard', 'Dense'])
        ax.set_xlim(-.6, 1.6)
        ax.grid(axis='y')
        yield fig, ax, pair


def _u8_citations(rows):
    reference = max(row['reference_citations'] for row in rows)
    for fig, ax, pair in _u8_panels(15, 'Exact reference citation coverage',
                                   'Live U8 integration · two separate packets on the same 65-Source snapshot', rows):
        for index, row in enumerate(pair):
            matches = row['exact_reference_citations']
            if matches is None:
                ax.text(index, reference * .075, 'Unavailable\nDiscovery failed', ha='center', fontsize=9)
                continue
            ax.bar(index, matches, width=.53, color=_u8_color(row))
            ax.text(index, matches + reference * .025, f'{matches}/{reference}', ha='center', fontsize=10)
        ax.set_ylim(0, reference)
        ax.set_yticks(range(0, reference + 1, 20))
        ax.set_ylabel('Matched exact citations')
    fig.text(.09, .06, 'Denominator is the frozen citation reference. Exact overlap measures citation identity.',
             fontsize=9, color='#4d606c')
    return fig


def _u8_color(row):
    return FAMILIES['Single-pass' if row['arm'] == 'standard' else 'Retrieval']


def _u8_timing(rows):
    maximum = max(row['observed_wall_seconds'] for row in rows)
    for fig, ax, pair in _u8_panels(16, 'Observed U8 elapsed time and stage components',
                                    'Live U8 integration · elapsed to private result or terminal failure', rows, height=5.8):
        for index, row in enumerate(pair):
            top = row['observed_wall_seconds']
            state = 'result' if row['completed'] else 'failure'
            ax.bar(index, top, width=.56, color='#e1e5e8', edgecolor='#536674',
                   hatch=None if row['completed'] else '///')
            start = 0
            for key, color in [('extraction_seconds', STAGE_COLORS['extraction']),
                               ('discovery_worker_seconds', STAGE_COLORS['parallel_discovery']),
                               ('reconciliation_seconds', STAGE_COLORS['reconciliation'])]:
                seconds = row[key]
                if seconds is not None:
                    ax.bar(index, seconds, width=.43, color=color, bottom=start)
                    start += seconds
            ax.text(index, top + maximum * .045, f'{top:.2f} s to {state}', ha='center', fontsize=9)
        ax.set_ylim(0, maximum * 1.23)
        ax.set_ylabel('Seconds')
    handles = [Line2D([0], [0], lw=6, color=color, label=name) for color, name in [
        (STAGE_COLORS['extraction'], 'Extraction call'),
        (STAGE_COLORS['parallel_discovery'], 'Discovery worker span / proxy'),
        (STAGE_COLORS['reconciliation'], 'Reconciliation call'), ('#d5dde1', 'Other elapsed time')]]
    fig.legend(handles=handles, loc='lower center', bbox_to_anchor=(.52, .11), ncol=4, fontsize=9)
    fig.text(.09, .055, 'Discovery uses receipt span in v1 and longest call in v2. Other time includes untimed local stages and orchestration.',
             color='#4d606c', fontsize=9)
    return fig


def _u8_cost(rows):
    maximum = max(row['attempted_peak_uncached_usd'] for row in rows)
    for fig, ax, pair in _u8_panels(17, 'U8 provider cost comparison',
                                    'Live U8 integration · completed and attempted-prefix usage charges', rows, height=5.4):
        for index, row in enumerate(pair):
            for offset, key, alpha in [(-.15, 'attempted_off_peak_usd', 1),
                                       (.15, 'attempted_peak_uncached_usd', .35)]:
                dollars = row[key]
                ax.bar(index + offset, dollars, color=_u8_color(row), width=.26, alpha=alpha,
                       hatch=None if row['completed'] else '///')
            if not row['completed']:
                ax.text(index, maximum * .82, 'Failed prefix', color='#354653', fontsize=9, ha='center')
        ax.set_ylim(0, maximum * 1.16)
        ax.set_ylabel('USD per arm')
    fig.text(.09, .06, 'Dark = off-peak usage charge. Light = peak-uncached scenario. Hatched = attempted calls before failure.',
             color='#4d606c', fontsize=9)
    return fig


def _qualification(studies, qualification):
    fig, (ax,) = _page(18, 'Case authoring qualification funnel',
                       'Benchmark v5 · retained live cohorts · counts per commissioning register', size=(12, 7.4))
    fig.subplots_adjust(left=.25, right=.65, top=.81, bottom=.19)
    colors = {'commissioned': '#276288', 'final outcome': '#678694', 'admitted': '#397747'}
    limit = max(study['commissioned'] for study in studies) * 1.2
    for index, study in enumerate(studies):
        cases = [row for row in qualification if row['study'] == study['study']]
        counts = Counter(row['disposition'] for row in cases)
        for offset, name, count in [(-.22, 'commissioned', study['commissioned']),
                                    (0, 'final outcome', sum(row['final_result_retained'] for row in cases)),
                                    (.22, 'admitted', sum(row['admitted'] is True for row in cases))]:
            ax.barh(index + offset, count, height=.18, color=colors[name])
            ax.text(count + .055, index + offset, str(count), va='center', fontsize=8, color=colors[name])
        disposition = ', '.join(f'{count} {label.replace("_", " ")}' for label, count in sorted(counts.items()) if label)
        if disposition:
            ax.text(1.055, index, disposition, transform=ax.get_yaxis_transform(), va='center', fontsize=9)
    ax.set_xlabel('Cases')
    ax.set_yticks(range(len(studies)), [study['label'] for study in studies])
    ax.set_ylim(len(studies) - .5, -.5)
    ax.set_xlim(0, limit)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.grid(axis='x')
    fig.legend(handles=[Line2D([0], [0], lw=6, color=color, label=label.capitalize())
                        for label, color in colors.items()], loc='lower center', bbox_to_anchor=(.5, .045),
               ncol=3, fontsize=9)
    return fig


def _trajectory(rows):
    fig, (ax,) = _page(19, 'Autonomous architecture improvement trajectory',
                       'Benchmark v5 · fixed development roster · matched baseline deltas when evaluated',
                       size=(12, 5.9))
    fig.subplots_adjust(left=.29, right=.94, top=.80, bottom=.19)
    for index, row in enumerate(rows):
        bound = row.get('primary_metric_delta_bound') or {}
        if bound.get('lower') is not None:
            _bounds(ax, (bound['lower'], bound['upper']), index, '#9d466a')
        if row.get('graph_f1_delta') is not None:
            delta = row['graph_f1_delta']
            _bounds(ax, (delta, delta), index - .19, '#276288', marker='s')
        if bound.get('lower') is None:
            state = 'Baseline evaluated' if row['round'] is None else 'No paired evaluation'
            ax.text(.015, index, state, transform=ax.get_yaxis_transform(), fontsize=9, va='center')
        else:
            ax.text(.98, index, row.get('hypothesis_disposition', '').capitalize(),
                    transform=ax.get_yaxis_transform(), fontsize=9, va='center', ha='right')
    captions = {1: 'Baseline recovery', 2: 'Research continuation', 3: 'Coding recovery'}
    labels = [captions[row['phase']] + (f' · round {row["round"][1]}' if row['round'] else '') for row in rows]
    ax.set_yticks(range(len(rows)), labels)
    ax.set_ylim(len(rows) - .48, -.55)
    ax.set_xlabel('Difference from matched baseline (percentage points)')
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0, symbol=''))
    ax.axvline(0, color='#9daab0', lw=1)
    ax.grid(axis='x')
    ax.legend(handles=[Line2D([0], [0], marker='s', lw=0, color='#276288', label='Graph F1'),
                       Line2D([0], [0], lw=2.2, color='#9d466a', label='Evidence-Adjusted F1 bound')],
              loc='upper center', bbox_to_anchor=(.56, -.19), fontsize=9, ncol=2)
    return fig


def inventory(data):
    v4 = data['benchmark_v4']
    rows = v4['designs']
    quality_rows = rows + v4['historical_studies']['supplementary_designs']
    quality_rows = [row for family in FAMILIES for row in quality_rows if row['family'] == family]
    quality_scope = V4_SCOPE + ' · includes two supplementary studies'
    by_id = {row['architecture']: row for row in rows}
    extraction = [row for row in rows if row['family'] == 'Single-pass'] + [by_id[HYBRID]]
    reflection = [by_id[identity] for identity in (HYBRID, 'hybrid-pruning', 'hybrid-evidence-completeness')]
    u8 = data['live_u8']['arms']
    v5 = data['benchmark_v5']
    items = [
        ('01_graph_f1', partial(_score_grid, 1, 'Graph F1 by Agent Design and family', quality_rows, [GRAPH], quality_scope)),
        ('02_evidence_adjusted_f1', partial(_score_grid, 2, 'Evidence-Adjusted F1 by Agent Design and family', quality_rows, [EAF], quality_scope)),
        ('03_graph_vs_evidence_f1', partial(_tradeoff, 3, 'Graph F1 versus Evidence-Adjusted F1', rows, GRAPH, EAF)),
        ('04_evidence_metrics', partial(_score_grid, 4, 'Evidence Support, Proof Completion and Multi-Source Coverage',
                                        quality_rows, [SUPPORT, PROOF, MULTI], quality_scope)),
        ('05_graph_f1_vs_cost', partial(_tradeoff, 5, 'Graph F1 versus whole-architecture provider cost', rows, 'cost', GRAPH)),
        ('06_evidence_f1_vs_cost', partial(_tradeoff, 6, 'Evidence-Adjusted F1 versus provider cost', rows, 'cost', EAF)),
        ('07_graph_f1_vs_latency', partial(_tradeoff, 7, 'Graph F1 versus reconstructed execution time', rows, LATENCY, GRAPH)),
        ('08_evidence_f1_vs_latency', partial(_tradeoff, 8, 'Evidence-Adjusted F1 versus execution time', rows, LATENCY, EAF)),
        ('09_cost_vs_latency', partial(_tradeoff, 9, 'Whole-architecture cost versus execution time', rows, LATENCY, 'cost')),
        ('10_execution_stages', partial(_timing_chart, rows)),
        ('11_extraction_vs_hybrid', partial(_score_grid, 11, 'Single-pass extraction versus full-context Hybrid',
                                           extraction, [GRAPH, EAF, PROOF], availability=True, focused=True)),
        ('12_hybrid_reflection', partial(_score_grid, 12, 'Full-context Hybrid versus its Reflection interventions',
                                        reflection, [GRAPH, EAF, PROOF], availability=True, focused=True)),
        ('13_retrieval_quality', partial(_score_grid, 13, 'Full-context Hybrid versus retrieval treatments',
                                        [by_id[identity] for identity in RETRIEVAL], [GRAPH, EAF, PROOF, MULTI], focused=True)),
        ('14_retrieval_savings', partial(_savings_chart, v4['retrieval_savings'])),
        ('15_u8_citation_coverage', partial(_u8_citations, u8)),
        ('16_u8_latency', partial(_u8_timing, u8)),
        ('17_u8_provider_cost', partial(_u8_cost, u8)),
    ]
    if v5['qualification'] and v5['authoring_studies']:
        items.append(('18_authoring_qualification', partial(_qualification, v5['authoring_studies'], v5['qualification'])))
    if any(row.get('primary_metric_delta_bound') is not None for row in v5['rsi_trajectory']):
        items.append(('19_rsi_trajectory', partial(_trajectory, v5['rsi_trajectory'])))
    return items


def save_figure(fig, path: Path):
    svg = path.with_suffix('.svg')
    fig.savefig(svg, metadata={'Date': None})
    # Matplotlib leaves a trailing space on each SVG path-command line.
    svg.write_bytes(svg.read_bytes().replace(b' \n', b'\n'))
    fig.savefig(path.with_suffix('.png'))
    plt.close(fig)
