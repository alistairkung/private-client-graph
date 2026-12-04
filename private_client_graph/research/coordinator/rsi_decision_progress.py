"""Decision-only RSI adapter for the shared transcript progress policy."""

from collections.abc import Sequence
from dataclasses import dataclass

from private_client_graph.research.progress import Progress, ProgressEvent, ProgressLimits, ProgressMode, actions_for
from private_client_graph.research.retained_inputs import value_digest

from .context import bounded
from .notebook import READ_TOOLS, Notebook


_DECISION = ('commit_round', 'select_retained_intervention', 'finish')
_TOOLS = (*_DECISION, 'record_research', 'inspect_continuation', 'inspect_notebook',
          'inspect_document', 'inspect_fixed_case', 'check_capability')
_COMPLETION_CALLS = 3
_EXPLORATION_CALLS = 3


@dataclass(frozen=True)
class DecisionWindow:
    mode: ProgressMode
    tools: tuple[str, ...]
    progress: Progress
    used: int
    ceiling: int

    def context(self, inherited: list[dict], notebook: Notebook) -> dict:
        current = [{**entry, 'observation': bounded(entry['observation'], 550)}
                   for entry in list(notebook.reads.values())[-5:]]
        notes = [entry['research_note'] for entry in notebook.entries.values() if 'research_note' in entry]
        questions = notes[-1]['remaining_gaps'] if notes else [
            'What can the completed comparison establish, and what remains uncertain?',
            'How does the result change the case for the available alternatives?',
        ]
        return {
            'mode': self.mode, 'attempts_remaining': max(0, self.ceiling - self.used),
            'protected_completion_attempts': min(_COMPLETION_CALLS, max(0, self.ceiling - self.used)),
            'unproductive_turns': self.progress.drift, 'consecutive_corrections': self.progress.corrections,
            'acquired_evidence': [bounded(record, 1000) for record in inherited],
            'outstanding_decision': 'Select a retained untested intervention, propose a falsifiable comparison, or explain why none is informative and feasible.',
            'checkpoint_evidence': current,
            'open_questions': bounded(questions, 700),
        }

    @property
    def feedback(self) -> str:
        if self.mode == 'explore':
            return ('The retained comparison is already available. Spend an inspection only on a specific gap '
                    'that could change your choice. Reuse retained observations and state what the result changes.')
        if self.mode == 'decide':
            return ('Synthesize the completed result, remaining uncertainty and alternatives now. Record the '
                    'next comparison or explain why no informative experiment is feasible. Use any offered '
                    'additional inspection only if it could change that decision.')
        return ('Use one decision tool now. Ground the rationale in the retained comparison, explain how it '
                'changes your view, and give the strongest alternative or limitation. Use finish with an '
                'evidence-based explanation if no informative experiment is feasible. Correct any reported '
                'validation issue before submitting again.')


def decision_window(inherited: Sequence[dict], outcomes: Sequence[dict], ceiling: int, *,
                    completion_only: bool = False) -> DecisionWindow:
    """Credit new verified reads and reserve the final calls for submission and correction."""
    used = len(outcomes)
    progress = Progress()
    for outcome in (*inherited, *outcomes):
        progress = progress.apply(_event(outcome))
    limits = ProgressLimits(ceiling=ceiling, discretionary=min(_EXPLORATION_CALLS, ceiling - _COMPLETION_CALLS),
                            stagnation=ceiling, completion=_COMPLETION_CALLS)
    mode = limits.mode(progress, used=used, needs_decision=progress.drift >= 2,
                       completion_only=completion_only)
    focused: tuple[str, ...] = (*_DECISION, 'record_research')
    if used == _EXPLORATION_CALLS and progress.drift < 2:
        focused += ('inspect_continuation',)
    return DecisionWindow(mode, actions_for(mode, _TOOLS, {'decide': focused, 'close': _DECISION}),
                          progress, used, ceiling)


def _event(outcome: dict) -> ProgressEvent:
    status, tool = outcome.get('status'), outcome.get('tool')
    if status != 'accepted':
        return ProgressEvent(rejected=status in ('rejected', 'provider_attempt_unavailable'))
    arguments = outcome.get('arguments', {})
    if tool == 'inspect_document':
        excerpt = outcome.get('result', {}).get('excerpt', '').strip()
        if not excerpt:
            return ProgressEvent()
        key = value_digest([tool, arguments.get('candidate'), arguments.get('path'), excerpt])
    elif tool in READ_TOOLS:
        key = Notebook.read_key(tool, arguments)
    else:
        return ProgressEvent()
    return ProgressEvent(observation_ids=(key,))
