"""Conservative V5-only comparison of documentary casing variants."""
from collections import defaultdict
import re
from typing import Literal

from benchmark_v3.exploratory_consensus import Review
from private_client_graph.graph import ENDPOINT_TYPES
from private_client_graph.models.source import Source


def documentary_vote_reviews(reviews: dict[str, Review], sources: tuple[Source, ...]) -> dict[str, Review]:
    """Project labels for comparison while leaving reviewer observations in custody."""
    uses = defaultdict(set)
    groups = defaultdict(set)
    cited_labels: dict[tuple[str, str, str, str], set[tuple[str, str]]] = defaultdict(set)
    bodies = {source.id: source.text for source in sources}
    for seat, review in reviews.items():
        for opinion in review.relationships:
            source, predicate, target = opinion.edge
            for label, kind, other in ((source, ENDPOINT_TYPES[predicate][0], target),
                                       (target, ENDPOINT_TYPES[predicate][1], source)):
                groups[label.casefold()].add((label, kind))
                uses[label].add((seat, predicate, other))
                cited_labels[predicate, other, label.casefold(), kind].update(
                    (citation.quote, citation.source_id) for route in opinion.routes for citation in route.members
                    if citation.quote in bodies.get(citation.source_id, ''))
    documents = {source.id: f'{source.title}\n{source.text}' for source in sources}
    occurrences = {label: {key for key, text in documents.items() if _has_name(label, text)}
                   for label in uses}
    notes = [note for review in reviews.values() for note in (*review.unresolved, *review.contradictions)]
    aliases = {}
    for group in groups.values():
        if len(group) != 2:
            continue
        (first, first_type), (second, second_type) = sorted(group)
        if (first_type != second_type or not all(label.isascii() and len(label.split()) >= 2 for label in (first, second))
                or not first.isupper() or second.isupper() or second.islower()):
            continue
        if (_linked_variants(first, second, first_type, uses, occurrences, cited_labels, notes, bodies)
                and not _conflicting_identifiers(first, second, first_type, bodies)):
            aliases[first] = second
    if not aliases:
        return reviews
    return {seat: review.model_copy(update={'relationships': [
        opinion.model_copy(update={'source': aliases.get(opinion.source, opinion.source),
                                   'target': aliases.get(opinion.target, opinion.target)})
        for opinion in review.relationships
    ]}) for seat, review in reviews.items()}


def _linked_variants(first: str, second: str, kind: str, uses: dict, occurrences: dict,
                     cited_labels: dict, notes: list[str], bodies: dict[str, str]) -> bool:
    first_docs, second_docs = occurrences[first], occurrences[second]
    if not first_docs or not second_docs or first_docs & second_docs:
        return False
    if {seat for seat, _, _ in uses[first]} & {seat for seat, _, _ in uses[second]}:
        return False
    if any(_has_name(first.casefold(), note.casefold()) for note in notes):
        return False
    shared_roles = {(predicate, other) for _, predicate, other in uses[first]} & {
        (predicate, other) for _, predicate, other in uses[second]}
    for predicate, other in shared_roles:
        if other.casefold() == first.casefold():
            continue
        citations = cited_labels[predicate, other, first.casefold(), kind]
        first_cited = {source for quote, source in citations if _has_name(first, quote)}
        second_cited = {source for quote, source in citations if _has_name(second, quote)}
        for left in sorted(first_cited & occurrences[other]):
            for right in sorted(second_cited & occurrences[other]):
                if _documentary_link(first, second, predicate, bodies[left], bodies[right]):
                    return True
    return False


_ID_PATTERNS = (
    re.compile(r'\b(?:born(?: on)?|date of birth\s*:)\s+(\d{4}-\d{2}-\d{2}|\d{1,2} [a-z]+ \d{4})', re.I),
    re.compile(r'\b(?:company|registered|registration) number\s*:?\s*([a-z0-9-]+)', re.I),
)


def _identity_markers(label: str, text: str, marker: Literal['birth', 'company']) -> set[str]:
    pattern = _ID_PATTERNS[0 if marker == 'birth' else 1]
    return {value.casefold() for line in text.splitlines() if _has_name(label, line)
            for value in pattern.findall(line)}


def _documentary_link(first: str, second: str, predicate: str, left: str, right: str) -> bool:
    if (_identity_markers(first, left, 'birth') & _identity_markers(second, right, 'birth')
            or _identity_markers(first, left, 'company') & _identity_markers(second, right, 'company')):
        return True
    if predicate == 'settlor_of':
        return (_same_dated_settlement(first, second, left, right)
                or _same_dated_settlement(second, first, right, left))
    if predicate == 'trustee_of' and re.search(r'\b(?:ltd|limited|plc|llp)\.?$', first, re.I):
        # A corporate sign-off can attest the registered company in the earlier record.
        return (bool(_identity_markers(first, left, 'company')) and second in {line.strip() for line in right.splitlines()}) or (
            bool(_identity_markers(second, right, 'company')) and first in {line.strip() for line in left.splitlines()})
    return False


_DATED_DEED = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?(?: day of)? ([a-z]+) (\d{4})\b", re.I)


def _same_dated_settlement(origin_name: str, current_name: str, origin: str, current: str) -> bool:
    header = origin.splitlines()[:4]
    if not any('trust deed' in line.casefold() for line in header):
        return False
    if not any(_has_name(origin_name, line) and 'settlor' in line.casefold() for line in origin.splitlines()):
        return False
    dates = {(int(day), month.casefold(), year) for day, month, year in _DATED_DEED.findall(' '.join(header))}
    return any(dates & {(int(day), month.casefold(), year) for day, month, year in _DATED_DEED.findall(line)}
               for line in current.splitlines()
               if _has_name(current_name, line) and 'trust deed dated' in line.casefold()
               and 'settlor' in line.casefold())


def _conflicting_identifiers(first: str, second: str, kind: str, bodies: dict[str, str]) -> bool:
    if kind != 'person':
        return False
    text = '\n'.join(bodies.values())
    for marker in ('birth', 'company'):
        left = _identity_markers(first, text, marker)
        right = _identity_markers(second, text, marker)
        if left and right and left.isdisjoint(right):
            return True
    return False


def _has_name(label: str, text: str) -> bool:
    return re.search(rf'(?<!\w){re.escape(label)}(?!\w)', text) is not None
