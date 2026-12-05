"""Uncaptioned plot panels for the FTEC5660 quantitative poster assets."""
from functools import partial

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator, PercentFormatter

from quantitative_data import AVAIL, COLLABORATION, EAF, GRAPH, HYBRID, MULTI, PROOF, RETRIEVAL
from quantitative_style import FAMILY_COLORS, INK, MUTED, family_legend
from replication_data import archive_timing

NAMES = {GRAPH: 'Graph F1', EAF: 'Evidence-Adjusted F1', PROOF: 'Proof Completion',
         MULTI: 'Multi-Source Coverage', AVAIL: 'Availability'}
ACCENT = {GRAPH: 1, EAF: .43, PROOF: .65}
KEY_DESIGNS = {'extractor-v1', HYBRID, RETRIEVAL[2]}


def inventory(data, overlay=None):
    rows = _group(data['architecture']['designs'])
    historical = archive_timing(rows, overlay) if overlay else rows
    replication = overlay['designs'] if overlay else ()
    index = {row['design_id']: row for row in rows}
    retrieval = [index[identity] for identity in RETRIEVAL]
    collaboration = [index[identity] for identity in COLLABORATION]
    return {
        'architecture/quality_grouped': partial(quality_bars, rows),
        'architecture/quality_wide': partial(quality_wide, rows),
        **{f'architecture/{field}_vs_{axis}': partial(tradeoff, historical, field, axis, replication)
           for axis in ('cost', 'latency') for field in (GRAPH, EAF)},
        'collaboration/decomposition': partial(quality_bars, collaboration, (GRAPH, EAF, PROOF)),
        'reflection/paired_deltas': partial(paired_deltas, data['reflection']['means'], True),
        'retrieval/quality_deltas': partial(paired_deltas, data['retrieval']['means'], False),
        'retrieval/reconciliation_savings': partial(savings_chart, data['retrieval']['savings']),
        'retrieval/local_and_pipeline_clock': partial(retrieval_clocks, retrieval),
        'live-u8/citation_and_elapsed': partial(live_pair, data['live_u8']['successful_pair']),
        'live-u8/stage_breakdown': partial(live_stages, data['live_u8']['successful_pair']),
        'authoring/qualification_counts': partial(authoring_counts, data['authoring']),
        'rsi/fixed_roster_trajectory': partial(rsi_trajectory, data['rsi']['trajectory']),
    }


def _group(rows):
    return [row for family in FAMILY_COLORS for row in rows if row['family'] == family]


def quality_bars(rows, metrics=(GRAPH, EAF)):
    fig, ax = plt.subplots(figsize=(8.8, 1.85 + .41 * len(rows)))
    fig.subplots_adjust(left=.31, right=.965, bottom=.18 if len(rows) > 5 else .37, top=.975)
    _metric_bars(ax, rows, metrics)
    handles = [Patch(facecolor=INK, alpha=ACCENT[metric], label=NAMES[metric]) for metric in metrics]
    fig.legend(handles=handles, ncol=len(metrics), loc='lower center', bbox_to_anchor=(.6, .055), fontsize=9)
    fig.legend(handles=family_legend(rows), ncol=min(3, len({row['family'] for row in rows})), loc='lower center',
               bbox_to_anchor=(.61, .008), fontsize=8)
    return fig


def quality_wide(rows):
    fig, axes = plt.subplots(1, 2, figsize=(12.3, 1.45 + .34 * len(rows)))
    fig.subplots_adjust(left=.24, right=.976, bottom=.157, top=.97, wspace=.11)
    for index, (ax, metric) in enumerate(zip(axes, (GRAPH, EAF), strict=True)):
        _metric_bars(ax, rows, (metric,), hide_names=index > 0)
        ax.set_xlabel(NAMES[metric])
    fig.legend(handles=family_legend(rows), loc='lower center', bbox_to_anchor=(.6, .009), ncol=3, fontsize=8)
    return fig


def _metric_bars(ax, rows, metrics, *, hide_names=False):
    for index, row in enumerate(rows):
        color = FAMILY_COLORS[row['family']]
        for j, metric in enumerate(metrics):
            offset = (j - (len(metrics) - 1) / 2) * .69 / len(metrics)
            score = row['scores'].get(metric, {})
            value, upper = score.get('lower'), score.get('upper')
            y = index + offset
            if value is None:
                ax.text(.025, y, 'Unavailable', color=MUTED, fontsize=8, va='center')
                continue
            ax.barh(y, value, height=.62 / len(metrics), color=color, alpha=ACCENT[metric])
            if upper != value:
                ax.plot([value, upper], [y, y], color=color, marker='|', lw=1.3, ms=7)
            label = f'{value:.1%}' if upper == value else f'{100 * value:.1f}–{100 * upper:.1f}%'
            ax.annotate(label, (upper, y), xytext=(4, 0), textcoords='offset points', va='center', fontsize=8)
    _labels(ax, rows if not hide_names else [{} for _ in rows])
    for tick, row in zip(ax.get_yticklabels(), rows, strict=True):
        if row['design_id'] in KEY_DESIGNS:
            tick.set_fontweight('bold')
    ax.set_xlim(0, 1.17)
    ax.set_xticks([0, .25, .5, .75, 1])
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.grid(axis='x')
    ax.set_ylim(len(rows) - .45, -.56)


def _labels(ax, rows):
    ax.set_yticks(range(len(rows)), [row.get('label', '') for row in rows])
    ax.tick_params(axis='y', length=0, labelsize=9)


def _bounds(ax, at, bound, color, *, vertical=False, marker='o', zorder=2):
    lower, upper = bound['lower'], bound['upper']
    if lower is None:
        return
    plot = (lambda values, positions, **kw: ax.plot(positions, values, **kw)) if vertical else ax.plot
    if upper is None:
        plot(lower, at, marker='^' if vertical else '>', color=color, linestyle='none', ms=7, zorder=zorder)
    elif lower == upper:
        if marker:
            plot(lower, at, marker=marker, color=color, linestyle='none', ms=5, zorder=zorder)
    else:
        plot([lower, upper], [at, at], color=color, marker='_' if vertical else '|', lw=1.6, ms=7, zorder=zorder)


def tradeoff(rows, metric, xkind, replication=()):
    fig, ax = plt.subplots(figsize=(10.2, 5))
    fig.subplots_adjust(left=.085, right=.68, bottom=.17, top=.95)
    cost = xkind == 'cost'
    limits = []
    positions = []
    indices = {row['design_id']: i for i, row in enumerate(rows, 1)}
    for row in [*rows, *replication]:
        i = indices[row['design_id']]
        is_replication = row.get('series') == 'Replication'
        x = row['cache_aware_cost'] if cost else dict.fromkeys(('lower', 'upper'), row['reconstructed_seconds'])
        y = row['scores'].get(metric, {})
        x_low, x_high = x['lower'], x['upper']
        y_low, y_high = y.get('lower'), y.get('upper')
        color = FAMILY_COLORS[row['family']]
        present = x_low is not None and y_low is not None
        if present:
            center_x = x_low if x_high is None else (x_low + x_high) / 2
            center_y = (y_low + y_high) / 2
            marker = 'D' if row['design_id'] in KEY_DESIGNS else 'o'
            if is_replication:
                ax.plot(center_x, center_y, marker=marker, ls='none', markerfacecolor='white',
                        markeredgecolor=color, markeredgewidth=1.4, ms=6.5, zorder=5)
            else:
                _bounds(ax, center_y, x, color, marker=marker)
            _bounds(ax, center_x, y, color, vertical=True, marker='', zorder=6 if is_replication else 2)
            limits.extend(value for value in x.values() if value is not None)
            positions.append((f'{i}R' if is_replication else i, center_x, center_y, color))
        if not is_replication:
            fig.text(.705, .903 - (i - 1) * .0475,
                     f'{i:>2}   {row["label"]}' + ('' if present else '  ·  n/a'),
                     fontsize=8.8, color=color, va='center',
                     weight='bold' if row['design_id'] in KEY_DESIGNS else 'normal')
    if replication:
        fig.text(.705, .17, 'Outlined markers (R) · replication', color=MUTED, fontsize=9)
    maximum = max(limits)
    ax.set_xlim(0, maximum * 1.14)
    ax.set_ylim(0, 1.02)
    ax.set_ylabel(NAMES[metric])
    ax.set_xlabel('Provider cost (reference USD / benchmark run)' if cost
                  else 'Reconstructed runtime (s / benchmark run)')
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.grid()
    _tradeoff_labels(ax, positions)
    if cost:
        ax.legend(handles=[Line2D([0], [0], marker='|', color=MUTED, label='Bounded cost'),
                           Line2D([0], [0], marker='>', lw=0, color=MUTED, label='Known subtotal')],
                  loc='lower right', fontsize=8)
    return fig


def _tradeoff_labels(ax, points):
    # Choose deterministic offsets using display distances, leaving the data marks in place.
    ax.figure.canvas.draw()
    in_points = 72 / ax.figure.dpi
    transformed = [ax.transData.transform((x, y)) * in_points for _, x, y, _ in points]
    used = []
    offsets = [(dx, dy) for dx, dy in [(10, 10), (10, -10), (-10, 10), (-10, -10), (0, 17), (0, -17),
                                         (19, 8), (19, -8), (-19, 8), (-19, -8), (13, 22), (-13, 22),
                                         (13, -22), (-13, -22), (26, 19), (26, -19), (-26, -19), (-26, 19)]]
    for (i, x, y, color), anchor in zip(points, transformed, strict=True):
        for dx, dy in offsets:
            center = (anchor[0] + dx, anchor[1] + dy)
            if any(abs(center[0] - px) < 9 and abs(center[1] - py) < 8 for px, py in transformed):
                continue
            if any(abs(center[0] - px) < 13 and abs(center[1] - py) < 12 for px, py in used):
                continue
            break
        used.append(center)
        ax.annotate(str(i), (x, y), xytext=(dx, dy), textcoords='offset points', ha='center', va='center',
                    color=color, fontsize=8, weight='bold',
                    bbox={'boxstyle': 'square,pad=.04', 'facecolor': 'white', 'edgecolor': 'none'},
                    arrowprops={'arrowstyle': '-', 'color': color, 'linewidth': .65, 'shrinkB': 3})


def paired_deltas(rows, reflection):
    metrics = (GRAPH, EAF, PROOF, MULTI, AVAIL)
    fig, axes = plt.subplots(1, len(metrics), figsize=(12.9, 3.25 if reflection else 2.55))
    fig.subplots_adjust(left=.25 if reflection else .14, right=.985, bottom=.32, top=.93, wspace=.22)
    labels = [row['label'] + (' (exact)' if row['evidence_basis'].startswith('exact-only') else '') for row in rows]
    by_metric = {key: [row['scores'].get(key) for row in rows] for key in metrics}
    # The scale is shared within a figure so sign and magnitude can be compared across metrics.
    visible = [abs(value) for bounds in by_metric.values() for b in bounds if b
               for value in b.values() if value is not None]
    extent = max(visible) * 1.28
    for i, (ax, metric) in enumerate(zip(axes, metrics, strict=True)):
        for y, (row, bound) in enumerate(zip(rows, by_metric[metric], strict=True)):
            if bound:
                color = FAMILY_COLORS['Reflection' if reflection else 'Knowledge Retrieval']
                _bounds(ax, y, {edge: value * 100 for edge, value in bound.items()}, color,
                        marker='s' if row['evidence_basis'].startswith('exact-only') else 'o')
        ax.axvline(0, color='#87949d', lw=1)
        ax.set_xlim(-100 * extent, 100 * extent)
        ax.set_ylim(len(rows) - .48, -.5)
        ax.set_xlabel(NAMES[metric].replace('Evidence-Adjusted F1', 'Evidence-\nAdjusted F1')
                      .replace('Multi-Source Coverage', 'Multi-Source\nCoverage'), fontsize=9.5)
        ax.xaxis.set_major_locator(MaxNLocator(3))
        ax.set_yticks(range(len(rows)), labels if i == 0 else [''] * len(rows))
        ax.tick_params(axis='y', length=0, labelsize=8.8)
        ax.grid(axis='x')
    fig.text(.6 if reflection else .55, .025, 'Treatment − matched control (percentage points)',
             color=MUTED, ha='center', fontsize=9.5)
    return fig


def savings_chart(savings):
    fig, axes = plt.subplots(1, 3, figsize=(10.2, 2.55))
    fig.subplots_adjust(left=.092, right=.977, top=.90, bottom=.31, wspace=.27)
    names = ('BM25', 'Dense', 'RRF')
    for i, (ax, (metric, xlabel)) in enumerate(zip(axes, (
        ('matched_input_tokens', 'Input token savings (%)'),
        ('cache_aware_reconciliation_usd', 'Cache-aware cost savings (%)'),
        ('uncached_reconciliation_usd', 'Uncached cost savings (%)'),
    ), strict=True)):
        vals = {row['architecture']: row for row in savings if row['metric'] == metric
                and row['arm'] == 'equal_arm_mean' and row['comparator'] == 'Full context'}
        for j, name in enumerate(names):
            row = vals[name]
            _bounds(ax, j, {edge: row[edge] * 100 if row[edge] is not None else None for edge in ('lower', 'upper')},
                    FAMILY_COLORS['Knowledge Retrieval'])
            if row['lower'] is None:
                ax.text(.03, j, 'Unavailable', transform=ax.get_yaxis_transform(), va='center', fontsize=8.5)
        ax.axvline(0, lw=.9, color='#8899a3')
        ax.set_xlabel(xlabel, fontsize=9)
        ax.set_yticks(range(3), names if i == 0 else [''] * 3)
        ax.tick_params(axis='y', length=0)
        ax.xaxis.set_major_locator(MaxNLocator(4))
        ax.grid(axis='x')
        ax.set_ylim(2.45, -.45)
    return fig


def retrieval_clocks(rows):
    fig, axes = plt.subplots(1, 2, figsize=(9, 2.7))
    fig.subplots_adjust(left=.27, right=.96, top=.94, bottom=.22, wspace=.26)
    for i, (ax, (key, label)) in enumerate(zip(axes, (
        ('retrieval_seconds', 'Measured local retrieval (s / arm)'),
        ('reconstructed_seconds', 'Reconstructed pipeline (s / arm)'),
    ), strict=True)):
        values = [row[key] for row in rows]
        ax.set_xlim(0, max(value for value in values if value is not None) * 1.25)
        for j, (row, value) in enumerate(zip(rows, values, strict=True)):
            if value is None:
                ax.text(.04, j, 'Full context' if row['design_id'] == HYBRID else 'Unavailable',
                        transform=ax.get_yaxis_transform(), fontsize=8.7, va='center', color=MUTED)
                continue
            ax.barh(j, value, height=.50, color=FAMILY_COLORS[row['family']])
            ax.annotate(f'{value:.1f}' if value < 1 else f'{value:.0f}', (value, j),
                        xytext=(4, 0), textcoords='offset points', fontsize=8.6, va='center')
        _labels(ax, rows if i == 0 else [{} for _ in rows])
        ax.grid(axis='x')
        ax.set_ylim(len(rows) - .48, -.5)
        ax.set_xlabel(label, fontsize=9)
    return fig


def live_pair(rows):
    reference = rows[0]['reference_citations']
    fig, axes = plt.subplots(1, 2, figsize=(6.8, 2.4))
    fig.subplots_adjust(left=.24, right=.96, top=.93, bottom=.26, wspace=.26)
    for i, (ax, key, label) in enumerate(zip(axes, ('exact_reference_citations', 'observed_wall_seconds'),
                                           (f'Exact reference citations (of {reference})', 'Time to private result (s)'), strict=True)):
        for j, row in enumerate(rows):
            value = row[key]
            color = list(FAMILY_COLORS.values())[0 if row['arm'] == 'standard' else -1]
            ax.barh(j, value, color=color, height=.44)
            ax.annotate(f'{value:.0f}' if i == 0 else f'{value:.2f}', (value, j),
                        xytext=(4, 0), textcoords='offset points', va='center', fontsize=9)
        ax.set_xlim(0, reference if i == 0 else max(row[key] for row in rows) * 1.25)
        ax.xaxis.set_major_locator(MaxNLocator(4, integer=i == 0))
        ax.set_xlabel(label, fontsize=9.5)
        ax.set_yticks([0, 1], ['Standard', 'Dense RAG'] if i == 0 else ['', ''])
        ax.tick_params(axis='y', length=0)
        ax.grid(axis='x')
        ax.set_ylim(1.5, -.5)
    return fig


def live_stages(rows):
    fig, ax = plt.subplots(figsize=(7.4, 2.5))
    fig.subplots_adjust(left=.18, right=.95, top=.95, bottom=.37)
    parts = [('receipt_extraction_seconds', 'Extraction span', '#276288'),
             ('receipt_discovery_seconds', 'Discovery pair span', '#24736d'),
             ('receipt_reconciliation_seconds', 'Reconciliation span', '#84600e'),
             ('remainder', 'Other elapsed time', '#c8d2d7')]
    for i, row in enumerate(rows):
        start = 0
        for key, _, color in parts:
            duration = row['observed_wall_seconds'] - start if key == 'remainder' else row.get(key) or 0
            ax.barh(i, duration, left=start, color=color, height=.44)
            start += duration
        ax.annotate(f'{start:.2f}', (start, i), xytext=(4, 0), textcoords='offset points', va='center', fontsize=9)
    ax.set_xlim(0, max(row['observed_wall_seconds'] for row in rows) * 1.14)
    ax.set_yticks([0, 1], ['Standard', 'Dense RAG'])
    ax.tick_params(axis='y', length=0)
    ax.set_ylim(1.5, -.5)
    ax.set_xlabel('Observed time to private result (s)')
    ax.grid(axis='x')
    fig.legend(handles=[Patch(facecolor=color, label=label) for _, label, color in parts],
               ncol=4, loc='lower center', bbox_to_anchor=(.53, .035), fontsize=8.1)
    return fig


def authoring_counts(data):
    cases = data['attempts']
    labels = ['Commissioned', 'Frozen Sources', 'Reached review panel', 'Admitted']
    values = [sum(study['commissioned'] for study in data['studies']),
              sum(row.get('generated_frozen_case') is True for row in cases),
              sum(row.get('reached_review_panel') is True for row in cases),
              sum(row.get('admitted') is True for row in cases)]
    fig, ax = plt.subplots(figsize=(5.25, 2.65))
    fig.subplots_adjust(left=.38, right=.95, top=.96, bottom=.22)
    ax.barh(range(len(values)), values, color='#24736d', height=.50)
    for y, value in enumerate(values):
        ax.annotate(str(value), (value, y), xytext=(4, 0), textcoords='offset points', va='center', fontsize=9)
    ax.set_yticks(range(len(labels)), labels)
    ax.set_ylim(len(labels) - .5, -.5)
    ax.set_xlim(0, max(values) * 1.19)
    ax.set_xlabel('Cases across retained live cohorts')
    ax.xaxis.set_major_locator(MaxNLocator(6, integer=True))
    ax.grid(axis='x')
    ax.tick_params(axis='y', length=0)
    return fig


def rsi_trajectory(rows):
    labels = ['Initial baseline', 'Recovered baseline', 'R1', 'R2', 'R3', 'R2 · recovered', 'R4 · proposed']
    if len(labels) != len(rows):
        raise ValueError('RSI stage labels require updating for the retained trajectory')
    fig, ax = plt.subplots(figsize=(8.4, 3.55))
    fig.subplots_adjust(left=.24, right=.73, bottom=.20, top=.95)
    for y, row in enumerate(rows):
        for field, offset, marker, color in [('incumbent_score', -.12, 'o', '#276288'),
                                            ('candidate_score', .13, 'D', '#984567')]:
            bounds = (row.get(field) or {}).get('bounds') or {}
            if bounds.get('lower') is not None:
                _bounds(ax, y + offset, bounds, color, marker=marker)
        ax.text(1.035, y, row['state'], transform=ax.get_yaxis_transform(), ha='left',
                va='center', fontsize=8.5, color=MUTED)
    ax.set_yticks(range(len(labels)), labels)
    ax.tick_params(axis='y', length=0)
    ax.set_ylim(len(labels) - .47, -.5)
    ax.set_xlim(0, 1.02)
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xlabel('Evidence-Adjusted F1 on the fixed development roster')
    ax.grid(axis='x')
    ax.legend(handles=[Line2D([0], [0], marker='o', lw=0, color='#276288', label='Hackathon incumbent'),
                       Line2D([0], [0], marker='D', lw=0, color='#984567', label='Admitted candidate')],
              loc='lower left', fontsize=8.5)
    return fig
