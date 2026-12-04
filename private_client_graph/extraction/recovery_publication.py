"""Validate scoped documentary changes, then publish or fall back atomically."""
from collections import Counter
from collections.abc import Sequence
from typing import Literal

from pydantic import Field

from private_client_graph.extraction.final_supported_relationships import RelationshipTriple, relationship_key
from private_client_graph.graph import build_canonical_state
from private_client_graph.models import SourcedExtractionResult, SourcedRelationshipCandidate
from private_client_graph.models.canonical_state import CanonicalState
from private_client_graph.models.source import Source

from .evidence_recovery import (
    RecoveryConfirm, RecoveryFlag, RecoveryModel, RecoveryReassessmentPacket,
    RecoveryReassessmentResponse, RecoveryUnresolved,
)
from .reasoned_reconciliation import ReconciledRelationship
from .recovery_search import recovery_source_hashes, verify_recovery_spans


class ValidatedRecoveryAttachment(RecoveryModel):
    flag_id: str
    missing_fact: str
    passage_id: str
    source_id: str
    quotation: str
    start: int
    end: int
    explanation: str
    receipt_id: str
    already_attached: bool


class ValidatedRecoveryChange(RecoveryModel):
    flag_id: str
    relationship: ReconciledRelationship
    status: Literal['confirm', 'remove', 'unresolved']
    rationale: str
    passage_ids: list[str]
    attachments: list[ValidatedRecoveryAttachment]


class RecoveryPublication(RecoveryModel):
    graph: CanonicalState
    candidates: SourcedExtractionResult
    status: Literal['fully_recovered', 'partially_recovered', 'unchanged', 'fallback', 'no_flags']
    remaining_flag_ids: list[str]
    applied_flag_ids: list[str]
    diagnostics: dict[str, str] = Field(default_factory=dict)
    proposals: list[ValidatedRecoveryChange]


def validate_recovery_change(packet: RecoveryReassessmentPacket, response: RecoveryReassessmentResponse,
                             sources: Sequence[Source], *, receipt_id: str) -> ValidatedRecoveryChange:
    """Reject the entire flag proposal if any citation or attachment is invalid."""
    verify_recovery_spans(packet.search, sources)
    _verify_flag_quotes(packet.flag, sources)
    decision = response.decision
    if decision.flag_id != packet.flag.flag_id:
        raise ValueError('Reassessment response does not match flag ID')
    passages = {passage.id: passage for passage in packet.search.passages}
    if len(set(decision.passage_ids)) != len(decision.passage_ids):
        raise ValueError('Duplicate reassessment passage ID')
    if set(decision.passage_ids) - passages.keys():
        raise ValueError('Unknown reassessment passage ID')
    if not passages and not (isinstance(decision, RecoveryUnresolved) and decision.reason == 'no_passages'):
        raise ValueError('Empty search requires unresolved/no_passages')
    if passages and isinstance(decision, RecoveryUnresolved) and decision.reason == 'no_passages':
        raise ValueError('no_passages contradicts returned passages')
    attachments = []
    if isinstance(decision, RecoveryConfirm):
        attachments = _validate_attachments(packet, decision, sources, receipt_id)
    return ValidatedRecoveryChange(flag_id=decision.flag_id, relationship=packet.flag.relationship,
        status=decision.status, rationale=decision.rationale, passage_ids=decision.passage_ids, attachments=attachments)


def publish_recovery(parent: CanonicalState, merged: SourcedExtractionResult,
                     flags: Sequence[RecoveryFlag], changes: Sequence[ValidatedRecoveryChange]) -> RecoveryPublication:
    """Keep unrelated valid changes and reject colliding proposals before aggregate construction."""
    flag_ids = [flag.flag_id for flag in flags]
    if len(set(flag_ids)) != len(flag_ids):
        raise ValueError('Duplicate recovery flag ID')
    original = _attachments(parent)
    by_id = {flag.flag_id: flag for flag in flags}
    for flag in flags:
        if _key(flag.relationship) not in original:
            raise ValueError('Flag target absent from reflected graph')
        _verify_flag_quotes(flag, parent.sources)
        if {(quote.source_id, quote.quotation) for quote in flag.existing_evidence} != original[_key(flag.relationship)]:
            raise ValueError('Flag must include every original attributed attachment')
    if any(change.flag_id not in by_id for change in changes):
        raise ValueError('Change refers to unknown recovery flag')
    diagnostics: dict[str, str] = {}
    counts = Counter(change.flag_id for change in changes)
    target_counts = Counter(_key(change.relationship) for change in changes if change.status != 'unresolved')
    accepted = []
    for change in changes:
        flag = by_id[change.flag_id]
        if counts[change.flag_id] > 1 or target_counts[_key(change.relationship)] > 1:
            diagnostics[change.flag_id] = 'Conflicting proposals for a canonical target'
        elif change.relationship != flag.relationship:
            diagnostics[change.flag_id] = 'Change targets a different relationship'
        elif change.status != 'unresolved':
            accepted.append(change)
    try:
        extraction, state = _construct_recovery(parent, merged, by_id, accepted, original)
    except Exception as error:
        return RecoveryPublication(graph=parent.model_copy(deep=True), candidates=merged.model_copy(deep=True),
            status='fallback', remaining_flag_ids=flag_ids, applied_flag_ids=[],
            diagnostics={**diagnostics, 'publication': f'{type(error).__name__}: {error}'}, proposals=list(changes))
    applied = {change.flag_id for change in accepted}
    remaining = [identity for identity in flag_ids if identity not in applied]
    status: Literal['fully_recovered', 'partially_recovered', 'unchanged', 'no_flags'] = (
              'no_flags' if not flags else 'fully_recovered' if not remaining else
              'partially_recovered' if applied else 'unchanged')
    return RecoveryPublication(graph=state, candidates=extraction, status=status, remaining_flag_ids=remaining,
        applied_flag_ids=[identity for identity in flag_ids if identity in applied], diagnostics=diagnostics,
        proposals=list(changes))


def _construct_recovery(parent: CanonicalState, merged: SourcedExtractionResult,
                        flags: dict[str, RecoveryFlag], changes: Sequence[ValidatedRecoveryChange],
                        original: dict[RelationshipTriple, set[tuple[str, str]]]
                        ) -> tuple[SourcedExtractionResult, CanonicalState]:
    _verify_parent_candidates(parent, merged)
    expected = {key: set(pairs) for key, pairs in original.items()}
    removals = {_key(change.relationship) for change in changes if change.status == 'remove'}
    for key in removals:
        expected.pop(key)
    candidates = [item.model_copy(deep=True) for item in merged.relationships
                  if relationship_key(item.source_name, item.relationship_type, item.target_name) not in removals]
    for change in changes:
        if change.status == 'confirm':
            _apply_additions(change, flags[change.flag_id], parent.sources, expected, candidates)
    extraction = SourcedExtractionResult(relationships=candidates)
    state = build_canonical_state(extraction.relationships, sources=parent.sources)
    if state.sources != parent.sources or recovery_source_hashes(state.sources) != recovery_source_hashes(parent.sources):
        raise ValueError('Recovery must preserve ordered frozen Sources')
    if _attachments(state) != expected:
        raise ValueError('Recovery must preserve exact relationships and Source–quotation attachments')
    return extraction, state


def _validate_attachments(packet: RecoveryReassessmentPacket, decision: RecoveryConfirm,
                          sources: Sequence[Source], receipt_id: str) -> list[ValidatedRecoveryAttachment]:
    passages = {passage.id: passage for passage in packet.search.passages}
    source_text = {source.id: source.text for source in sources}
    prior = {(quote.source_id, quote.quotation) for quote in packet.flag.existing_evidence}
    seen = set()
    result = []
    for attachment in decision.attachments:
        if attachment.passage_id not in passages or attachment.passage_id not in decision.passage_ids:
            raise ValueError('Attachment must reference a cited returned passage')
        passage = passages[attachment.passage_id]
        offset = passage.text.find(attachment.quotation)
        if offset < 0:
            raise ValueError('Attachment quotation is not verbatim in passage')
        start = passage.start + offset
        end = start + len(attachment.quotation)
        if source_text[passage.source_id][start:end] != attachment.quotation:
            raise ValueError('Attachment quotation does not match original Source offsets')
        pair = passage.source_id, attachment.quotation
        if pair in seen:
            raise ValueError('Duplicate proposed attachment')
        seen.add(pair)
        result.append(ValidatedRecoveryAttachment(flag_id=packet.flag.flag_id, missing_fact=packet.plan.missing_fact,
            passage_id=passage.id, source_id=passage.source_id, quotation=attachment.quotation, start=start, end=end,
            explanation=attachment.explanation, receipt_id=receipt_id, already_attached=pair in prior))
    return result


def _apply_additions(change: ValidatedRecoveryChange, flag: RecoveryFlag, sources: Sequence[Source],
                     expected: dict[RelationshipTriple, set[tuple[str, str]]],
                     candidates: list[SourcedRelationshipCandidate]) -> None:
    source_text = {source.id: source.text for source in sources}
    key = _key(change.relationship)
    for item in change.attachments:
        if item.flag_id != flag.flag_id or item.passage_id not in change.passage_ids:
            raise ValueError('Validated attachment flag or citation mismatch')
        if item.source_id not in source_text or item.start < 0 or item.end <= item.start:
            raise ValueError('Validated attachment Source or offsets invalid')
        if source_text[item.source_id][item.start:item.end] != item.quotation or not item.quotation.strip():
            raise ValueError('Validated attachment no longer matches original Source')
        pair = item.source_id, item.quotation
        if pair not in expected[key]:
            expected[key].add(pair)
            candidates.append(SourcedRelationshipCandidate(**flag.relationship.model_dump(),
                source_id=item.source_id, supporting_text=item.quotation))


def _verify_flag_quotes(flag: RecoveryFlag, sources: Sequence[Source]) -> None:
    texts = {source.id: source.text for source in sources}
    for quote in [*flag.citations, *flag.existing_evidence]:
        if quote.source_id not in texts or quote.quotation not in texts[quote.source_id]:
            raise ValueError('Recovery flag requires exact attributed quotations')


def _key(relationship: ReconciledRelationship) -> RelationshipTriple:
    return relationship_key(relationship.source_name, relationship.relationship_type, relationship.target_name)


def _verify_parent_candidates(parent: CanonicalState, merged: SourcedExtractionResult) -> None:
    if _attachments(build_canonical_state(merged.relationships, sources=parent.sources)) != _attachments(parent):
        raise ValueError('Reflected candidates do not reproduce the parent attachments')


def _attachments(state: CanonicalState) -> dict[RelationshipTriple, set[tuple[str, str]]]:
    names = {entity.id: entity.name for entity in state.entities}
    evidence = {item.id: (item.source_id, item.supporting_text) for item in state.evidence}
    return {relationship_key(names[edge.source], edge.type, names[edge.target]):
            {evidence[identity] for identity in edge.evidence_ids} for edge in state.relationships}
