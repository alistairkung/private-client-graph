"""Project Case reflection evidence from the ordered native decision receipts."""

from collections.abc import Iterable
from dataclasses import dataclass

from private_client_graph.research.progress import Progress, ProgressEvent, ProgressLimits, ProgressMode, actions_for
from private_client_graph.research.retained_inputs import value_digest

from .construction_tools import issue
from .contracts import ConstructionReflection
from .storage import Journal, read_record


@dataclass(frozen=True)
class Passage:
    slot: str
    source_id: str
    start: int
    end: int
    passage_id: str
    aim: str = ''

    def reference(self) -> dict:
        return {'slot': self.slot, 'source_id': self.source_id, 'start': self.start, 'end': self.end,
                **({'passage_id': self.passage_id} if self.passage_id else {}),
                **({'unverified_aim': self.aim} if self.aim else {})}


class ReflectionProgress:
    """A bounded view of documentary work specific to the current draft."""

    def __init__(self, journal: Journal, policy: ConstructionReflection, turn: int, context: dict):
        options = policy.progress
        assert options is not None
        self.drafts: dict[str, list[Passage]] = {}
        self.targeted_reads: set[str] = set()
        self.rejections: list[dict] = []
        self.pending = context['outstanding_findings']
        self.draft = value_digest(context['sources'])
        self.progress = Progress()
        remaining = policy.draft_turns - turn
        self.completion_turns = min(options.completion_turns, remaining + 1)
        self.future_completion_turns = min(options.completion_turns, remaining)
        previous_findings: dict[str, dict] = {}
        for index in range(1, turn):
            slot = f'r0-reflect-{index}'
            record = read_record(journal.directory / 'attempts' / f'{slot}.decision.json')
            previous_findings = self._record(slot, record, previous_findings)
        self.verifications = _repair_observations(self.pending, context['sources'])
        self.verifying_repair = (any(row['changed'] for row in self.verifications) if policy.proportionate
                                 else bool(self.verifications))
        self.passages = self.drafts.get(self.draft, [])
        limits = ProgressLimits(ceiling=policy.draft_turns, discretionary=options.discretionary_turns,
                                stagnation=options.stagnation_turns, completion=options.completion_turns)
        self.mode = limits.mode(self.progress, used=turn - 1, needs_decision=self.verifying_repair)

    def _record(self, slot: str, record: dict, previous_findings: dict[str, dict]) -> dict[str, dict]:
        feedback = record['feedback']
        findings = {row['id']: row for row in record['findings']}
        advances = _advances(slot, feedback, previous_findings, findings)
        observation_ids: list[str] = []
        draft = record['draft_digest']
        passages = self.drafts.setdefault(draft, [])
        for passage in _passages(slot, record):
            if not _coverage(passage.source_id, passage.start, passage.end, passages):
                observation_ids.append(value_digest([draft, passage.source_id, passage.start, passage.end]))
                passages.append(passage)
                if self.draft == draft and record['progress']['mode'] == 'decide':
                    self.targeted_reads.add(passage.source_id)
        event = ProgressEvent(advance_ids=tuple(advances), observation_ids=tuple(observation_ids),
                              rejected=feedback['status'] == 'rejected')
        self.progress = self.progress.apply(event)
        if self.progress.stalled == 0:
            self.targeted_reads.clear()
        if feedback['status'] == 'rejected':
            error = record['rejection']['errors'][0]
            self.rejections.append({'slot': slot, 'code': error['code'], 'path': error['path'],
                                    'message': error['message'][:240]})
        return findings

    def admit_passage(self, index: int, passage: dict, earlier: list[dict]) -> dict | None:
        source_id, start, end = passage['source_id'], passage['start'], passage['end']
        path: list[str | int] = ['tool_calls', index, 'arguments', 'offset']
        projected = [Passage('current_batch', item['source_id'], item['start'], item['end'], '') for item in earlier]
        coverage = _coverage(source_id, start, end, (*self.passages, *projected))
        if coverage:
            return {**issue(path, 'already_observed', 'This Source passage is covered by retained observations.'),
                    'observations': [item.reference() for item in coverage]}
        if self.mode != 'decide':
            return None
        targets = {row['finding']['source_id'] for row in self.pending}
        targets.update(citation['source_id'] for row in self.pending for citation in row['finding']['basis'])
        if (targets and source_id not in targets) or source_id in self.targeted_reads:
            return issue(path, 'focused_inspection_limit', 'Choose a new passage for an outstanding finding or make a decision.')
        if not targets and self.targeted_reads:
            return issue(path, 'focused_inspection_limit', 'Use the retained observation to make a decision.')
        return None

    def context(self) -> dict:
        return {'mode': self.mode, 'turns_without_advance': self.progress.stalled,
                'unproductive_turns': self.progress.drift, 'correction_streak': self.progress.corrections,
                'new_observation_turns': self.progress.observations, 'protected_completion_turns': self.completion_turns,
                'observations': [row.reference() for row in self.passages[-12:]],
                'older_observations': max(0, len(self.passages) - 12), 'recent_rejections': self.rejections[-3:],
                'repair_observations': self.verifications}


def reflection_menu(names: list[str], mode: ProgressMode, *, verifying_repair: bool = False) -> list[str]:
    offered = [name for name in names if not verifying_repair or name != 'repair_draft']
    return list(actions_for(mode, offered, {
        'decide': set(offered) - {'search_sources'},
        'close': {'accept', 'stop', 'disposition_findings'},
    }))


def _coverage(source_id: str, start: int, end: int, passages: Iterable[Passage]) -> list[Passage]:
    intervals = sorted((row for row in passages if row.source_id == source_id), key=lambda row: (row.start, -row.end))
    covered = []
    for row in intervals:
        if row.start > start:
            break
        if row.end > start:
            covered.append(row)
            start = row.end
            if start >= end:
                return covered
    return []


def _advances(slot: str, feedback: dict, previous: dict[str, dict], findings: dict[str, dict]) -> list[str]:
    events = []
    for key, finding in findings.items():
        source = finding['finding']['source_id']
        if finding.get('severity') == 'advisory':
            continue
        # A new ID or revised rationale for the same documentary task cannot buy more exploration.
        if finding['first_seen'] == slot:
            events.append(f'finding:{source}')
        disposition = finding['disposition']
        if disposition and disposition != previous.get(key, {}).get('disposition'):
            events.append(f'disposition:{source}')
    if feedback['status'] == 'authorized':
        events.extend(f'repair:{target}' for target in feedback['targets'])
    return events


def _passages(slot: str, record: dict) -> Iterable[Passage]:
    feedback = record['feedback']
    actions = record['proposed_actions']
    if feedback['status'] == 'observed':
        for result in feedback['results']:
            row = result['result']
            yield Passage(slot, row['source_id'], row['start'], row['end'], row['passage_id'],
                          actions[result['index']]['rationale'][:160])
    elif feedback['status'] == 'investigated':
        for row in feedback['result']['passages']:
            yield Passage(slot, row['source_id'], row['start'], row['end'], row['id'], actions[0]['rationale'][:160])


def _repair_observations(pending: list[dict], sources: list[dict]) -> list[dict]:
    current = {source['id']: value_digest(source['text']) for source in sources}
    observations = []
    for row in pending:
        latest = next((attempt for attempt in reversed(row['attempts']) if attempt['status'] == 'authorized'), None)
        if latest is None:
            continue
        source = row['finding']['source_id']
        before = (latest.get('before_digests') or {}).get(source, row['original_source_digest'])
        observations.append({'finding_id': row['id'], 'source_id': source, 'source_digest': current[source],
                             'changed': current[source] != before})
    return observations
