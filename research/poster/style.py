"""Neutral functional styling shared by the chart definitions."""
import matplotlib as mpl

FAMILIES = {
    'Single-pass': '#276288', 'Resolution': '#6856a2', 'Discovery': '#296e65',
    'Reconciliation': '#ad501e', 'Reflection': '#9d466a', 'Retrieval': '#397747',
}
STAGE_COLORS = {
    'extraction': '#276288', 'name_resolution': '#6856a2', 'parallel_discovery': '#296e65',
    'retrieval': '#67a073', 'reconciliation': '#bf6b36', 'reflection': '#9d466a', 'local_graph': '#9a9ea5',
}


def configure() -> None:
    mpl.rcParams.update({
        'figure.facecolor': 'white', 'axes.facecolor': 'white', 'axes.spines.top': False,
        'axes.spines.right': False, 'axes.edgecolor': '#a0a9b1', 'text.color': '#182a36',
        'axes.labelcolor': '#182a36', 'xtick.color': '#374955', 'ytick.color': '#374955',
        'font.family': 'DejaVu Sans', 'font.size': 11, 'axes.titlesize': 13,
        'axes.axisbelow': True, 'grid.color': '#dce2e5', 'grid.linewidth': 0.8,
        'legend.frameon': False, 'savefig.dpi': 170, 'svg.hashsalt': 'pcg-ftec-poster-functional',
        'svg.fonttype': 'path',
    })
