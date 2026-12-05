"""Project durable research observations from the Coordinator's existing transcript."""

from pathlib import Path

from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.progress import Progress, ProgressEvent
from private_client_graph.research.retained_inputs import value_digest

from .context import bounded


INVESTIGATION_TOOLS = frozenset({'inspect_document', 'inspect_history', 'inspect_notebook', 'inspect_continuation'})
READ_TOOLS = INVESTIGATION_TOOLS - {'inspect_notebook'} | {'inspect_case', 'inspect_fixed_case', 'inspect_round', 'diagnose_development', 'check_capability'}
_ADVANCES = frozenset({'commit_round', 'commission', 'await_case', 'assess_case', 'evaluate',
                       'implement_rsi', 'promote_candidate'})


class FixedProgress:
    """Recognize new empirical evidence while bounding each uncommitted research interval."""

    maximum_turns = 28
    _focus_after_turns = 16
    _focus_after_drift = 8
    _focus_after_corrections = 6

    def __init__(self) -> None:
        self.turns = 0
        self.drift = 0
        self.corrections = 0
        self.observations = 0
        self._empirical: set[tuple[str, str, str]] = set()

    def record(self, outcome: dict, *, advanced: bool) -> None:
        if advanced:
            self.turns = self.drift = self.corrections = self.observations = 0
            return
        self.turns += 1
        rejected = outcome.get('status') in ('rejected', 'provider_attempt_unavailable')
        self.corrections = self.corrections + 1 if rejected else 0
        evidence = _empirical_key(outcome)
        if evidence is not None and evidence not in self._empirical:
            self._empirical.add(evidence)
            self.observations += 1
            self.drift = 0
        else:
            self.drift += 1

    @property
    def focus(self) -> bool:
        return (self.turns >= self._focus_after_turns or self.drift >= self._focus_after_drift
                or self.corrections >= self._focus_after_corrections)

    @property
    def closing(self) -> bool:
        return self.turns >= self.maximum_turns

    def context(self) -> dict:
        return {'turns_since_experimental_advance': self.turns, 'unproductive_turns': self.drift,
                'consecutive_corrections': self.corrections, 'new_empirical_observations': self.observations,
                'remaining_turns_before_progress_closure': max(0, self.maximum_turns - self.turns)}


def _empirical_key(outcome: dict) -> tuple[str, str, str] | None:
    if outcome.get('status') != 'accepted':
        return None
    result = outcome['result']
    if outcome['tool'] == 'diagnose_development' and result.get('status') == 'analyzed':
        return ('baseline_failure', result['run_id'], result['case_id'])
    if outcome['tool'] == 'inspect_continuation' and result.get('section') == 'case':
        return ('retained_pair', result['reference'], 'paired')
    if outcome['tool'] == 'inspect_round' and 'parent_failures' in result and 'treatment_failures' in result:
        request = outcome['arguments']
        return ('paired_case', request['round_id'], str(request['index']))
    return None


class Notebook:
    def __init__(self, directory: Path, *, before: int | None = None):
        self.reads: dict[str, dict] = {}
        self.entries: dict[int, dict] = {}
        self.rejections: list[dict] = []
        self.outcomes: list[dict] = []
        self.fixed_progress = FixedProgress()
        self.progress = Progress()
        for path in sorted((directory / 'turns').glob('*/outcome.json')):
            turn = int(path.parent.name)
            if before is not None and turn >= before:
                break
            outcome = read_record(path)
            self.outcomes.append(outcome)
            status = outcome.get('status')
            if status == 'rejected':
                self.rejections.append({'turn': turn, 'reason': outcome['reason'][:300]})
            if status != 'accepted':
                rejected = status in {'rejected', 'provider_attempt_unavailable'}
                self.progress = self.progress.apply(ProgressEvent(rejected=rejected))
                self.fixed_progress.record(outcome, advanced=False)
                continue
            tool, result = outcome['tool'], outcome['result']
            arguments = outcome.get('arguments', {})
            observations: tuple[str, ...] = ()
            if tool in READ_TOOLS:
                key = self.read_key(tool, arguments)
                observations = (key,)
                entry = {'turn': turn, 'tool': tool, 'arguments': arguments, 'observation': result}
                self.reads.setdefault(key, entry)
                self.entries[turn] = entry
            if tool == 'record_research':
                self.entries[turn] = {'turn': turn, 'tool': tool, 'research_note': result}
            advances = (value_digest([tool, arguments, result]),) if tool in _ADVANCES else ()
            self.progress = self.progress.apply(ProgressEvent(advance_ids=advances, observation_ids=observations))
            advanced = self.progress.stalled == 0
            self.fixed_progress.record(outcome, advanced=advanced and _fixed_advance(tool, result))

    @property
    def stalled(self) -> int:
        return self.progress.stalled

    @staticmethod
    def read_key(tool: str, arguments: dict) -> str:
        return value_digest([tool, arguments])

    def recall(self, turn: int) -> dict:
        if turn not in self.entries:
            raise ValueError('Choose a retained observation or research note from the notebook')
        entry = self.entries[turn]
        return {key: bounded(value, 3600) for key, value in entry.items()}

    def context(self) -> dict:
        index = []
        for entry in self.entries.values():
            if 'research_note' in entry:
                note = entry['research_note']
                description = {'topic': note['topic'], 'decision': note['decision'][:200]}
            else:
                description = entry['arguments']
            index.append({'turn': entry['turn'], 'tool': entry['tool'], 'reference': description})
        # Older entries remain available by turn number while the packet stays bounded.
        reads = list(self.reads.values())
        notes = [entry for entry in self.entries.values() if 'research_note' in entry][-5:]
        return {
            'index': index[-28:],
            'earlier_turns': [entry['turn'] for entry in index[:-28]],
            'observations': [{**entry, 'observation': bounded(entry['observation'], 850)} for entry in reads[-8:]],
            'research_notes': [{**entry, 'research_note': bounded(entry['research_note'], 1500)} for entry in notes],
            'recent_rejections': self.rejections[-4:],
        }


def _fixed_advance(tool: str, result: dict) -> bool:
    if tool == 'evaluate':
        return 'hypothesis_disposition' in result
    if tool == 'implement_rsi':
        return (result.get('implementation') or {}).get('disposition') == 'passed'
    return tool in ('commit_round', 'promote_candidate')
