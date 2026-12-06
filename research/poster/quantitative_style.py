"""Functional A0 asset styling, independent of the scientific projections."""
import matplotlib as mpl
from matplotlib.lines import Line2D

from style import configure as configure_base

FAMILY_COLORS = {
    'Single-pass Extraction': '#276288',
    'Prompt Chaining': '#6753a0',
    'Parallelization & Multi-Agent Collaboration': '#24736d',
    'Reflection': '#984567',
    'Knowledge Retrieval': '#84600e',
}
SHORT_FAMILY = {
    'Single-pass Extraction': 'Single-pass',
    'Prompt Chaining': 'Prompt Chaining',
    'Parallelization & Multi-Agent Collaboration': 'Parallelization / Collaboration',
    'Reflection': 'Reflection',
    'Knowledge Retrieval': 'Knowledge Retrieval',
}
INK = '#182a36'
MUTED = '#536674'


def configure():
    configure_base()
    mpl.rcParams.update({'svg.fonttype': 'none', 'font.size': 10.5, 'axes.labelsize': 10.5,
                         'svg.hashsalt': 'ftec-quantitative-assets-v1', 'savefig.dpi': 200})


def family_legend(rows):
    families = {row['family'] for row in rows}
    return [Line2D([0], [0], color=color, lw=5, label=SHORT_FAMILY[family])
            for family, color in FAMILY_COLORS.items() if family in families]
