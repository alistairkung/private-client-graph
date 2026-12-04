"""Project durable research observations from the Coordinator's existing transcript."""

from pathlib import Path

from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.retained_inputs import value_digest

from .context import bounded


INVESTIGATION_TOOLS = frozenset({'inspect_document', 'inspect_history', 'inspect_notebook'})
READ_TOOLS = INVESTIGATION_TOOLS - {'inspect_notebook'} | {'inspect_case', 'inspect_fixed_case', 'inspect_round', 'diagnose_development', 'check_capability'}
_ADVANCES = frozenset({'commit_round', 'commission', 'await_case', 'assess_case', 'evaluate',
                       'implement_rsi', 'promote_candidate'})


class Notebook:
    def __init__(self, directory: Path):
        self.reads: dict[str, dict] = {}
        self.entries: dict[int, dict] = {}
        self.stalled = 0
        self.rejections: list[dict] = []
        advances = set()
        for path in sorted((directory / 'turns').glob('*/outcome.json')):
            turn = int(path.parent.name)
            outcome = read_record(path)
            self.stalled += 1
            if outcome.get('status') == 'rejected':
                self.rejections.append({'turn': turn, 'reason': outcome['reason'][:300]})
            if outcome.get('status') != 'accepted':
                continue
            tool, result = outcome['tool'], outcome['result']
            arguments = outcome.get('arguments', {})
            if tool in READ_TOOLS:
                key = self.read_key(tool, arguments)
                entry = {'turn': turn, 'tool': tool, 'arguments': arguments, 'observation': result}
                self.reads.setdefault(key, entry)
                self.entries[turn] = entry
            if tool == 'record_research':
                self.entries[turn] = {'turn': turn, 'tool': tool, 'research_note': result}
            if tool in _ADVANCES:
                identity = value_digest([tool, arguments, result])
                if identity not in advances:
                    advances.add(identity)
                    self.stalled = 0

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
