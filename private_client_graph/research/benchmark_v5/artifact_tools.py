"""Typed V5 task actions and their documentary mutation boundaries."""
from collections.abc import Callable
from copy import deepcopy
from difflib import SequenceMatcher
import re
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar

from benchmark_v3.exploratory_consensus import Opinion
from pydantic import BaseModel, Field, ValidationError

from private_client_graph.research.retained_inputs import value_digest

from .contracts import Contract, Stage, Text
from .providers import ProviderResponse, _parse_content
from .remediation import (
    ArtifactIssue, Diagnostic, RemediationFailure, _inspect, _permitted_action, _validate_scope, invalid_quotations,
)
from .reviewer import ReviewerResponse, canonicalize_review


T = TypeVar('T', bound=BaseModel)
SOURCE_READ_CHARACTERS = 800
PASSAGE_FINGERPRINT_CHARACTERS = 16


class Inspect(Contract):
    tool: Literal['inspect']


class ReadSource(Contract):
    tool: Literal['read_source']
    source_id: Text
    offset: int = Field(ge=0)


class SearchSources(Contract):
    tool: Literal['search_sources']
    query: str = Field(min_length=1, max_length=160)


class Validate(Contract):
    tool: Literal['validate']


class SourceSpan(Contract):
    source_id: Text
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class PassageSelection(Contract):
    passage_id: str = Field(min_length=1, max_length=160)


class QuoteEdit(Contract):
    path: list[str | int] = Field(min_length=1, max_length=16)
    selection: SourceSpan | PassageSelection


class CorrectQuotations(Contract):
    tool: Literal['correct_quotations']
    edits: list[QuoteEdit] = Field(min_length=1, max_length=32)


class CitationSelection(Contract):
    citation: str = Field(min_length=1, max_length=16)
    passage_id: str = Field(min_length=1, max_length=160)


class SelectQuotations(Contract):
    tool: Literal['select_quotations']
    edits: list[CitationSelection] = Field(min_length=1, max_length=32)


class Consolidate(Contract):
    tool: Literal['consolidate']


class Reconsider(Contract):
    tool: Literal['reconsider']
    opinions: list[Opinion]
    unresolved: list[Text]


class Restore(Contract):
    tool: Literal['restore_structure']
    artifact_json: Text


class DeclareInability(Contract):
    tool: Literal['declare_inability']
    reason: Text


Tool = Inspect | ReadSource | SearchSources | Validate | CorrectQuotations | Consolidate | Reconsider | Restore | DeclareInability


class AgentReflection(Contract):
    reflection: str = Field(min_length=1, max_length=1600, pattern=r'\S')


class AgentTurn(AgentReflection):
    action: Tool


class ReviewerSelectionTurn(AgentReflection):
    action: Tool | SelectQuotations


class RejectedAction(ValueError):
    """A prevented action with no effect on the draft or campaign authority."""

    def __init__(self, reason: str, *, diagnostic: Diagnostic | None = None):
        super().__init__(reason)
        self.diagnostic = diagnostic


@dataclass(frozen=True)
class ToolResult:
    status: Literal['observed', 'applied', 'declined']
    details: dict
    draft: dict


@dataclass(frozen=True)
class ArtifactTools(Generic[T]):
    stage: Stage
    contract: type[T]
    sources: dict[str, str]
    reviewer_reconsideration: bool
    validator: Callable[[T], None] | None = None

    def assess(self, response: ProviderResponse) -> tuple[Diagnostic | None, T | None]:
        if response.output_error == 'duplicate_json_key':
            return Diagnostic(kind='structural', reason='Resume from an artifact with unique JSON keys'), None
        return _inspect(response, self.contract, self._check, self.stage, self.sources)

    def _check(self, value: T) -> None:
        if self.validator and self.stage == 'review':
            self.validator(value)
        if self.stage in {'review', 'adjudicate', 'triage'}:
            paths = invalid_quotations(value, self.sources)
            if paths:
                raise ArtifactIssue(Diagnostic(kind='quotation', reason='Citations must quote an exact frozen Source',
                                               paths=paths))
        if self.validator and self.stage != 'review':
            self.validator(value)

    def apply(self, action: Tool | SelectQuotations, draft: dict, issue: Diagnostic | None) -> ToolResult:
        if isinstance(action, (Inspect, Validate)):
            return ToolResult('observed', {'diagnostic': issue.model_dump(mode='json') if issue else None}, draft)
        if isinstance(action, (ReadSource, SearchSources)):
            return ToolResult('observed', self._documentary_tool(action), draft)
        if isinstance(action, DeclareInability):
            return ToolResult('declined', {'reason': action.reason}, draft)
        if isinstance(action, Consolidate):
            if self.stage != 'review':
                raise RejectedAction('Consolidation is available only for reviews')
            try:
                consolidated = canonicalize_review(ReviewerResponse.model_validate(draft), source_ids=self.sources)
            except ValueError as error:
                raise RejectedAction(str(error)) from error
            return ToolResult('applied', {}, consolidated.model_dump(mode='json'))
        if issue is None:
            raise RejectedAction('The current artifact already validates')
        allowed = _permitted_action(issue, reviewer_reconsideration=self.reviewer_reconsideration, texts=self.sources)
        if isinstance(action, SelectQuotations) and self.stage == 'review' and allowed == 'correct_quotations':
            return self._select_citations(draft, action, issue)
        if isinstance(action, CorrectQuotations) and allowed == 'correct_quotations':
            return self._correct_citations(draft, action.edits, issue)
        if isinstance(action, Reconsider) and self.stage == 'review' and allowed == 'reconsider_own_review':
            return ToolResult('applied', {}, self._reconsider(draft, action, issue))
        if isinstance(action, Restore) and (allowed == 'resubmit_artifact' or issue.kind == 'connection'):
            return ToolResult('applied', {}, self._restore(draft, action, issue))
        raise RejectedAction('This action is outside the authorized scope of the current diagnostic')

    def _select_citations(self, draft: dict, action: SelectQuotations, issue: Diagnostic) -> ToolResult:
        choices = {handle: (path, citation['source_id'])
                   for handle, path, citation in self._citation_handles(draft, issue)}
        edits = []
        for edit in action.edits:
            if edit.citation not in choices:
                raise RejectedAction('Unknown or stale citation handle. Select a handle from the current draft.')
            path, source_id = choices[edit.citation]
            if source_id not in self.sources:
                raise RejectedAction('A same-Source selection requires an existing citation Source ID')
            edits.append(QuoteEdit(path=list(path), selection=PassageSelection(passage_id=edit.passage_id)))
        return self._correct_citations(draft, edits, issue)

    def citation_choices(self, draft: dict, issue: Diagnostic, *, include_passages: bool = True) -> list[dict]:
        choices = []
        for index, (handle, path, citation) in enumerate(self._citation_handles(draft, issue)):
            source_id = citation['source_id']
            passages = []
            if include_passages and index < 24 and source_id in self.sources:
                spans = _rank_passages(self.sources[source_id], citation['quote'])
                passages = [self._passage(SourceSpan(source_id=source_id, start=start, end=end))
                            for start, end in spans]
            choices.append({'citation': handle, 'path': list(path), 'source_id': source_id, 'passages': passages})
        return choices

    def _citation_handles(self, draft: dict, issue: Diagnostic):
        draft_digest = value_digest(draft)
        for index, path in enumerate(issue.paths):
            citation = draft
            for part in path:
                citation = citation[part]
            handle = f'c{index}-{value_digest([draft_digest, path])[:8]}'
            yield handle, path, citation

    def _documentary_tool(self, action: ReadSource | SearchSources) -> dict:
        if isinstance(action, ReadSource):
            text = self.sources.get(action.source_id)
            if text is None or action.offset >= len(text):
                raise RejectedAction('Source or offset is outside this role’s documentary packet')
            end = min(len(text), action.offset + SOURCE_READ_CHARACTERS)
            return self._passage(SourceSpan(source_id=action.source_id, start=action.offset, end=end))
        if not action.query.strip():
            raise RejectedAction('Search requires a literal expression')
        matches = []
        for source_id, text in self.sources.items():
            position = text.find(action.query)
            if position != -1:
                match_end = position + len(action.query)
                span = SourceSpan(source_id=source_id, start=max(0, position-120), end=min(len(text), match_end+120))
                literal = SourceSpan(source_id=source_id, start=position, end=match_end)
                matches.append({**self._passage(span), 'match': self._selection_record(literal)})
            if len(matches) == 4:
                break
        return {'matches': matches}

    def _correct_citations(self, draft: dict, edits: list[QuoteEdit], issue: Diagnostic) -> ToolResult:
        paths = [tuple(item.path) for item in edits]
        if len(set(paths)) != len(paths) or not set(paths) <= set(issue.paths):
            raise RejectedAction('Each quotation edit must address a different diagnosed citation')
        revised = deepcopy(draft)
        selections = []
        for path, edit in zip(paths, edits, strict=True):
            span = self._resolve_selection(edit.selection)
            parent = revised
            for part in path[:-1]:
                parent = parent[part]
            prior = parent[path[-1]]
            if prior['source_id'] in self.sources and prior['source_id'] != span.source_id:
                raise RejectedAction('A quotation edit cannot change a known Source ID')
            quote = self.sources[span.source_id][span.start:span.end]
            if not quote.strip():
                raise RejectedAction('A selected quotation must contain documentary text')
            parent[path[-1]] = {'source_id': span.source_id, 'quote': quote}
            selections.append({'path': edit.path, **self._selection_record(span)})
        return ToolResult('applied', {'selections': selections}, revised)

    def _passage(self, span: SourceSpan) -> dict:
        return {**self._selection_record(span), 'text': self.sources[span.source_id][span.start:span.end]}

    def _selection_record(self, span: SourceSpan) -> dict:
        text = self.sources[span.source_id]
        fingerprint = value_digest([span.source_id, text, span.start, span.end])
        return {**span.model_dump(mode='json'),
                'passage_id': f'{span.source_id}:{span.start}:{span.end}:{fingerprint[:PASSAGE_FINGERPRINT_CHARACTERS]}'}

    def _resolve_selection(self, selection: SourceSpan | PassageSelection) -> SourceSpan:
        if isinstance(selection, PassageSelection):
            try:
                source_id, start, end, _ = selection.passage_id.rsplit(':', 3)
                span = SourceSpan(source_id=source_id, start=int(start), end=int(end))
            except ValueError as error:
                raise RejectedAction('Invalid passage identifier') from error
        else:
            span = selection
        text = self.sources.get(span.source_id)
        if text is None or not 0 <= span.start < span.end <= len(text):
            raise RejectedAction('Quotation selection is outside an authorized Source body')
        if (isinstance(selection, PassageSelection)
                and self._selection_record(span)['passage_id'] != selection.passage_id):
            raise RejectedAction('Passage identifier does not match the frozen Source text')
        return span

    def _reconsider(self, draft: dict, action: Reconsider, issue: Diagnostic) -> dict:
        original = ReviewerResponse.model_validate(draft)
        affected = set(issue.edges)
        revised = original.model_copy(update={
            'relationships': [item for item in original.relationships if item.edge not in affected] + action.opinions,
            'unresolved': [*original.unresolved, *action.unresolved],
        }).model_dump(mode='json')
        self._scope(draft, revised, issue, 'reconsider_own_review')
        return revised

    def _restore(self, draft: dict, action: Restore, issue: Diagnostic) -> dict:
        try:
            parsed, parse_failure = _parse_content(action.artifact_json, unique_keys=True)
        except RecursionError as error:
            raise RejectedAction('The replacement artifact has excessive nesting') from error
        if parse_failure:
            if self.stage == 'design':
                diagnostic, _ = self.assess(ProviderResponse(output={}, output_error=parse_failure))
                assert diagnostic is not None
                raise RejectedAction(diagnostic.reason, diagnostic=diagnostic)
            raise RejectedAction('The replacement must be one complete JSON artifact with unique keys')
        if self.stage == 'design':
            diagnostic, validated = self.assess(ProviderResponse(output=parsed))
            if diagnostic:
                raise RejectedAction(diagnostic.reason, diagnostic=diagnostic)
            assert validated is not None
        else:
            try:
                validated = self.contract.model_validate(parsed)
            except ValidationError as error:
                raise RejectedAction('The replacement does not meet the original artifact schema') from error
        revised = validated.model_dump(mode='json')
        self._scope(draft, revised, issue, 'resubmit_artifact')
        return revised

    def _scope(self, draft: dict, revised: dict, issue: Diagnostic,
               action: Literal['resubmit_artifact', 'reconsider_own_review']) -> None:
        try:
            _validate_scope(draft, revised, issue, action, self.sources, self.stage)
        except RemediationFailure as error:
            raise RejectedAction(str(error)) from error


def _rank_passages(text: str, quote: str) -> list[tuple[int, int]]:
    # Similarity only presents choices. Selected text always comes from the frozen Source.
    expected = ' '.join(re.findall(r"\w+", quote.casefold()))
    if not expected:
        return []
    terms = set(expected.split())
    ranked = []
    for line in re.finditer(r'[^\n]+', text):
        for sentence in re.finditer(r'[^.!?]+(?:[.!?](?=\s|$)|$)', line.group()):
            start, end = (line.start() + offset for offset in sentence.span())
            start += len(text[start:end]) - len(text[start:end].lstrip())
            end -= len(text[start:end]) - len(text[start:end].rstrip())
            if not 0 < end - start <= 480:
                continue
            words = re.findall(r"\w+", text[start:end].casefold())
            overlap = len(terms.intersection(words))
            if overlap >= min(len(terms), 2):
                similarity = SequenceMatcher(None, expected, ' '.join(words), autojunk=False).ratio()
                ranked.append((-similarity, -overlap, start, end))
    return [(start, end) for _, _, start, end in sorted(ranked)[:2]]
