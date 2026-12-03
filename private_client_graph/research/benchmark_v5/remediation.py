"""Bounded correction of an isolated, committed V5 artifact."""
from collections import Counter, defaultdict
from collections.abc import Callable
from copy import deepcopy
import re
from typing import Any, Literal, TypedDict, TypeVar

from benchmark_v3.exploratory_consensus import Opinion
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, ValidationError, create_model

from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.research.artifacts import BudgetExceeded

from .contracts import Contract, DisputeDisposition, Ruling, Stage
from .providers import Packet, ProviderResponse, _parse_content, input_fits, packet_wire_input
from .reviewer import ReviewerContractError, ReviewerResponse
from .storage import (
    AttemptFailure, Cancelled, DefinitiveConnectionFailure, Journal, JournalIntegrityError,
    ProviderAuthorityFailure, RouteCommitmentFailure, UncertainAttempt, put_record, read_record,
)


T = TypeVar('T', bound=BaseModel)
Issue = Literal['structural', 'truncated', 'quotation', 'endpoint_representation', 'reviewer_conflict',
                'documentary', 'connection', 'provider', 'uncertain_attempt', 'integrity', 'authority', 'cancelled']
Action = Literal['unwrap_exact_json', 'resubmit_artifact', 'correct_quotations', 'reconsider_own_review',
                 'reconnect', 'stop']
PathPart = int | str


class ValidationDetail(Contract):
    path: tuple[PathPart, ...]
    code: str
    message: str


class Diagnostic(Contract):
    kind: Issue
    reason: str
    paths: tuple[tuple[PathPart, ...], ...] = ()
    edges: tuple[SemanticEdge, ...] = ()
    errors: tuple[ValidationDetail, ...] = Field(default=(), exclude_if=lambda value: not value)
    omitted_errors: int = Field(default=0, exclude_if=lambda value: not value)


class ArtifactIssue(ValueError):
    def __init__(self, diagnostic: Diagnostic):
        super().__init__(diagnostic.reason)
        self.diagnostic = diagnostic


class OutputContractFailure(ValueError):
    def __init__(self, reason: str, *, retryable: bool, paths: tuple[tuple[PathPart, ...], ...] = ()):
        super().__init__(reason)
        self.retryable = retryable
        self.paths = paths


class RemediationFailure(ValueError):
    def __init__(self, reason: str, *, diagnostic: bool = False, hard_stop: bool = False):
        super().__init__(reason)
        self.diagnostic = diagnostic
        self.hard_stop = hard_stop


class RemediationState(TypedDict, total=False):
    previous: ProviderResponse
    diagnostic: Diagnostic
    action: Action
    artifact: dict
    reflection: str
    terminal: str
    exclusion: bool
    hard_stop: bool
    remaining_diagnostic: dict


def execute_task(journal: Journal, slot: str, packet: Packet, contract: type[T], *,
                 validate: Callable[[T], None] | None = None) -> T:
    """Resume a task by its immutable initial, corrective and decision receipts."""
    policy = journal.limits.remediation
    assert policy is not None and packet.stage in policy.stages
    texts = {source['id']: source['text'] for source in packet.payload.get('sources', ())}

    def check(value: T) -> None:
        if validate and packet.stage == 'review':
            validate(value)
        paths = invalid_quotations(value, texts) if packet.stage in {'review', 'adjudicate', 'triage'} else ()
        if paths:
            raise ArtifactIssue(Diagnostic(kind='quotation', reason='Citations must quote an exact frozen Source',
                                           paths=paths))
        if validate and packet.stage != 'review':
            validate(value)

    def initial(state: RemediationState) -> RemediationState:
        try:
            response = journal.attempt(slot, packet)
        except DefinitiveConnectionFailure as error:
            return {'diagnostic': Diagnostic(kind='connection', reason=str(error)), 'action': 'reconnect'}
        except (AttemptFailure, BudgetExceeded, Cancelled, ValueError) as error:
            failure = _execution_fault(error)
            _retain(journal, slot, {'diagnostic': failure.model_dump(mode='json'), 'action': 'stop'})
            raise
        issue, artifact = _inspect(response, contract, check, packet.stage, texts)
        if issue is None:
            assert artifact is not None
            return {'artifact': artifact.model_dump(mode='json')}
        unwrapped = _unwrap(response)
        if unwrapped is not None:
            clean = response.model_copy(update={'output': unwrapped, 'output_error': None})
            underlying, value = _inspect(clean, contract, check, packet.stage, texts)
            if underlying is None and value is not None:
                return {'previous': response, 'diagnostic': issue, 'action': 'unwrap_exact_json',
                        'artifact': value.model_dump(mode='json')}
            assert underlying is not None
            response, issue = clean, underlying
        action = _permitted_action(issue, reviewer_reconsideration=policy.reviewer_reconsideration, texts=texts)
        return {'previous': response, 'diagnostic': issue, 'action': action}

    def decide(state: RemediationState) -> RemediationState:
        issue = state['diagnostic']
        _retain(journal, slot, {'diagnostic': issue.model_dump(mode='json'), 'action': state['action']})
        if state['action'] == 'stop':
            return {'terminal': issue.reason, 'exclusion': _scientific(issue, packet),
                    'hard_stop': issue.kind in {'integrity', 'authority'}}
        return {}

    def correct(state: RemediationState) -> RemediationState:
        issue = state['diagnostic']
        action = state['action']
        correction_slot = corrected_slot(slot)
        reflection = ''
        try:
            if action == 'reconnect':
                corrected = journal.attempt(correction_slot, packet)
            else:
                envelope = create_model('Correction', __base__=Contract, reflection=(str, Field(min_length=1, pattern=r'\S')),
                                        action=(Literal['resubmit_artifact', 'correct_quotations',
                                                        'reconsider_own_review'], ...), artifact=(contract, ...))
                corrective = _corrective_packet(packet, envelope, state['previous'], issue, action)
                if not input_fits(corrective, *packet_wire_input(corrective)):
                    raise BudgetExceeded('Corrective request exceeds its committed input envelope')
                reply = journal.attempt(correction_slot, corrective)
                selected = reply.output.get('action')
                if selected is not None and selected != action:
                    raise RemediationFailure('Proposed remediation action was not authorized', hard_stop=True)
                proposal = validate_stage_output(reply, envelope).model_dump(mode='json')
                reflection = proposal['reflection']
                artifact = proposal['artifact']
                baseline = state['previous'].output
                if action in {'correct_quotations', 'reconsider_own_review'}:
                    baseline = contract.model_validate(baseline).model_dump(mode='json')
                _validate_scope(baseline, artifact, issue, action, texts, packet.stage)
                corrected = ProviderResponse(output=artifact)
            remaining, value = _inspect(corrected, contract, check, packet.stage, texts)
            if remaining is not None:
                return {'terminal': remaining.reason, 'exclusion': _scientific(remaining, packet),
                        'reflection': reflection, 'remaining_diagnostic': remaining.model_dump(mode='json')}
            assert value is not None
            return {'artifact': value.model_dump(mode='json'), 'reflection': reflection}
        except (RouteCommitmentFailure, ProviderAuthorityFailure, JournalIntegrityError, BudgetExceeded, Cancelled, UncertainAttempt) as error:
            _retain(journal, slot, {'terminal': _execution_fault(error).model_dump(mode='json')}, suffix='terminal')
            raise
        except RemediationFailure as error:
            return {'terminal': str(error), 'reflection': reflection, 'hard_stop': True}
        except (AttemptFailure, OutputContractFailure) as error:
            return {'terminal': str(error), 'reflection': reflection}

    graph = StateGraph(RemediationState)
    graph.add_node('attempt_and_validate', initial)
    graph.add_node('authorize_remediation', decide)
    graph.add_node('correct_and_validate', correct)
    graph.add_edge(START, 'attempt_and_validate')
    graph.add_conditional_edges('attempt_and_validate', lambda state: (
        'authorize_remediation' if 'diagnostic' in state else END))
    graph.add_conditional_edges('authorize_remediation', lambda state: (
        'correct_and_validate' if state['action'] not in {'stop', 'unwrap_exact_json'} else END))
    graph.add_edge('correct_and_validate', END)
    result = graph.compile().invoke({})
    if 'diagnostic' in result:
        _retain(journal, slot, {key: result[key] for key in ('artifact', 'terminal', 'reflection', 'exclusion', 'hard_stop',
                                                               'remaining_diagnostic')
                                if key in result}, suffix='terminal')
    if 'terminal' in result:
        raise RemediationFailure(result['terminal'], diagnostic=result.get('exclusion', False),
                                 hard_stop=result.get('hard_stop', False))
    return contract.model_validate(result['artifact'])


def corrected_slot(slot: str) -> str:
    return f'correct-{slot}'


def _inspect(response: ProviderResponse, contract: type[T],
             check: Callable[[T], None], stage: Stage, texts: dict[str, str]) -> tuple[Diagnostic | None, T | None]:
    try:
        value = validate_stage_output(response, contract)
        check(value)
    except ArtifactIssue as error:
        return error.diagnostic, None
    except ReviewerContractError as error:
        review_kind: Issue = ('endpoint_representation' if error.code == 'source_id_endpoint'
                       else 'reviewer_conflict' if error.edge else 'documentary')
        assert isinstance(value, ReviewerResponse)
        edges = _affected_review_edges(value, review_kind, texts)
        return Diagnostic(kind=review_kind, reason=str(error), edges=edges), None
    except OutputContractFailure as error:
        if stage == 'design' and isinstance(error.__cause__, ValidationError):
            return _design_validation_error(error.__cause__, 'Matter plan validation failed'), None
        kind: Issue = ('truncated' if response.finish_reason == 'length'
                       else 'integrity' if response.output_error == 'duplicate_json_key'
                       else 'provider' if response.finish_reason not in {None, 'stop'}
                       else 'structural' if error.retryable else 'documentary')
        if (not response.output_error and response.finish_reason in {None, 'stop'}
                and not error.retryable and stage == 'design'):
            kind = 'structural'
        return Diagnostic(kind=kind, reason=str(error), paths=error.paths), None
    except ValueError as error:
        return Diagnostic(kind='documentary', reason=str(error)), None
    return None, value


def _design_validation_error(error: ValidationError, reason: str) -> Diagnostic:
    entries = error.errors(include_url=False, include_input=False, include_context=False)
    details = tuple(ValidationDetail(path=item['loc'], code=item['type'], message=item['msg'])
                    for item in entries[:24])
    return Diagnostic(kind='structural', reason=reason, paths=tuple(item.path for item in details),
                      errors=details, omitted_errors=len(entries) - len(details))


def _affected_review_edges(value: ReviewerResponse, kind: Issue, texts: dict[str, str]) -> tuple[SemanticEdge, ...]:
    assertions: dict[SemanticEdge, set[tuple[str, str]]] = defaultdict(set)
    for opinion in value.relationships:
        assertions[opinion.edge].add((opinion.position, opinion.timing))
    if kind == 'endpoint_representation':
        return tuple(edge for edge in assertions if len(_known_endpoints(edge, texts)) != 2)
    if kind == 'reviewer_conflict':
        return tuple(edge for edge, observations in assertions.items() if len(observations) > 1)
    return ()


def _permitted_action(issue: Diagnostic, *, reviewer_reconsideration: bool, texts: dict[str, str]) -> Action:
    if issue.kind in {'structural', 'truncated'}:
        return 'resubmit_artifact'
    if issue.kind == 'quotation':
        return 'correct_quotations'
    if reviewer_reconsideration and issue.kind == 'reviewer_conflict':
        return 'reconsider_own_review'
    if reviewer_reconsideration and issue.kind == 'endpoint_representation':
        if issue.edges and all(_known_endpoints(edge, texts) for edge in issue.edges):
            return 'reconsider_own_review'
    return 'stop'


def _execution_fault(error: ValueError) -> Diagnostic:
    kind: Issue = ('authority' if isinstance(error, (BudgetExceeded, ProviderAuthorityFailure))
                   else 'cancelled' if isinstance(error, Cancelled)
                   else 'uncertain_attempt' if isinstance(error, UncertainAttempt)
                   else 'provider' if isinstance(error, AttemptFailure) and not isinstance(error, RouteCommitmentFailure)
                   else 'integrity')
    return Diagnostic(kind=kind, reason=str(error))


def _scientific(issue: Diagnostic, packet: Packet) -> bool:
    return packet.stage in {'review', 'adjudicate', 'triage'} and issue.kind in {
        'documentary', 'reviewer_conflict', 'endpoint_representation', 'quotation'}


def _retain(journal: Journal, slot: str, value: dict, *, suffix: str = 'remediation') -> None:
    path = journal.directory / 'attempts' / f'{slot}.{suffix}.json'
    if journal.replay:
        if not path.exists() or read_record(path) != value:
            raise ValueError('Retained remediation decision differs from replay')
    else:
        put_record(path, value)


def _unwrap(response: ProviderResponse) -> dict | None:
    if response.finish_reason not in {None, 'stop'} or response.output_error == 'duplicate_json_key':
        return None
    value = response.output
    if set(value) == {'json_object', 'type'} and value['type'] == 'json_object':
        return value['json_object'] if isinstance(value['json_object'], dict) else None
    fence = re.fullmatch(r'```(?:json)?\s*\n(.*)\n```\s*', response.raw_content or '', flags=re.DOTALL)
    if fence:
        parsed, error = _parse_content(fence[1], unique_keys=True)
        return parsed if error is None else None
    return None


def _corrective_packet(packet: Packet, envelope: type[BaseModel], previous: ProviderResponse,
                       issue: Diagnostic, action: Action) -> Packet:
    schema = envelope.model_json_schema()
    portable_schema(schema, explicit_fields=True)
    payload = {'original_input': packet.payload, 'remediation': {
        'authorized_action': action, 'diagnostic': issue.model_dump(mode='json'),
        'previous_output': previous.output or previous.raw_content,
    }}
    prompt = (packet.prompt + '\nReview your own invalid artifact using only this original input. Explain the failure '
              'and your proposed correction in reflection, state the authorized action, and supply the corrected '
              'artifact. Preserve judgments and all unrelated fields. For quotation correction change only invalid '
              'citations. For reconsideration change only the affected propositions, verify identity and timing '
              'from the original Sources. For an unavailable endpoint, record uncertainty naming its invalid Source ID. Keep earlier concerns.')
    return packet.model_copy(update={
        'prompt': prompt, 'payload': payload, 'output_schema': schema, 'response_mode': 'json_schema'})


def invalid_quotations(artifact: BaseModel, texts: dict[str, str]) -> tuple[tuple[PathPart, ...], ...]:
    def walk(value: Any, path: tuple[PathPart, ...]):
        if isinstance(value, dict):
            if set(value) == {'source_id', 'quote'}:
                if not value['quote'].strip() or value['quote'] not in texts.get(value['source_id'], ''):
                    yield path
            else:
                for key, item in value.items():
                    yield from walk(item, (*path, key))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                yield from walk(item, (*path, index))
    return tuple(walk(artifact.model_dump(mode='json'), ()))


def _validate_scope(previous: dict, proposed: dict, issue: Diagnostic, action: Action,
                    texts: dict[str, str], stage: Stage) -> None:
    if action == 'resubmit_artifact':
        _preserve_parseable_judgments(previous, proposed, stage)
    if action == 'correct_quotations':
        before, after = deepcopy(previous), deepcopy(proposed)
        try:
            for path in issue.paths:
                earlier, revised = before, after
                for part in path[:-1]:
                    earlier, revised = earlier[part], revised[part]
                citation = earlier[path[-1]]
                correction = revised[path[-1]]
                if citation['source_id'] in texts and citation['source_id'] != correction['source_id']:
                    raise RemediationFailure('Quotation correction changed a known Source identity')
                earlier[path[-1]] = revised[path[-1]] = None
        except (KeyError, IndexError, TypeError) as error:
            raise RemediationFailure('Quotation correction removed or moved a citation') from error
        if before != after:
            raise RemediationFailure('Quotation correction changed fields outside the authorized citations')
    if action == 'reconsider_own_review':
        _validate_review_scope(previous, proposed, issue, texts)


def _preserve_parseable_judgments(previous: dict, proposed: dict, stage: Stage) -> None:
    fields: dict[Stage, tuple[str, type[BaseModel]]] = {
        'review': ('relationships', Opinion), 'adjudicate': ('rulings', Ruling),
        'triage': ('dispositions', DisputeDisposition),
    }
    if stage not in fields:
        return
    if stage == 'review':
        for note_field in ('unresolved', 'contradictions'):
            old_notes = previous.get(note_field)
            if isinstance(old_notes, list) and any(isinstance(note, str) and note not in proposed[note_field]
                                                   for note in old_notes):
                raise RemediationFailure('Format correction removed a parseable reviewer concern')
    key, contract = fields[stage]
    originals = previous.get(key, [])
    if not isinstance(originals, list):
        return
    for row in originals:
        try:
            normalized = contract.model_validate(row).model_dump(mode='json')
        except ValidationError:
            continue
        if normalized not in proposed[key]:
            raise RemediationFailure('Format correction replaced a parseable scientific judgment')


def _validate_review_scope(previous: dict, proposed: dict, issue: Diagnostic, texts: dict[str, str]) -> None:
    original = ReviewerResponse.model_validate(previous)
    revised = ReviewerResponse.model_validate(proposed)
    affected = set(issue.edges)
    kept = [item for item in original.relationships if item.edge not in affected]
    revised_scope = [item for item in revised.relationships if item not in kept]
    if (any(item not in revised.relationships for item in kept)
            or not set(original.unresolved) <= set(revised.unresolved)
            or not set(original.contradictions) <= set(revised.contradictions)):
        raise RemediationFailure('Reconsideration removed an unrelated opinion or prior concern')
    if issue.kind == 'endpoint_representation':
        _validate_endpoint_scope(original, revised, revised_scope, affected, texts)
    elif {item.edge for item in revised_scope} != affected:
        raise RemediationFailure('Reconsideration exceeded the authorized opinion scope')


def _validate_endpoint_scope(original: ReviewerResponse, revised: ReviewerResponse, revised_scope: list[Opinion],
                             affected: set[SemanticEdge], texts: dict[str, str]) -> None:
    limits = Counter(_endpoint_scope(item.edge, texts) for item in original.relationships if item.edge in affected)
    admitted: Counter[tuple[str, int, str]] = Counter()
    for item in revised_scope:
        names = (item.edge[0], item.edge[2])
        scopes = [scope for scope in limits if scope[0] == item.predicate and (
            scope[2] in names if scope[1] == -1 else names[scope[1]] == scope[2])]
        if len(scopes) != 1:
            raise RemediationFailure('Endpoint correction changed unrelated roles or has an ambiguous mapping')
        scope = scopes[0]
        replacement = next(label for label in names if label != scope[2])
        if not any(replacement in body for body in texts.values()):
            raise RemediationFailure('Endpoint correction supplied a name absent from the frozen Source bodies')
        admitted[scope] += 1
    if admitted - limits:
        raise RemediationFailure('Endpoint correction added opinions outside the authorized scope')
    new_concerns = set(revised.unresolved) - set(original.unresolved)
    for edge in affected:
        scope = _endpoint_scope(edge, texts)
        if admitted[scope]:
            continue
        bad_label = next(label for label in (edge[0], edge[2]) if label != scope[2])
        if not any(bad_label in concern for concern in new_concerns):
            raise RemediationFailure('Endpoint correction omitted an affected assessment without recording uncertainty')


def _endpoint_scope(edge: SemanticEdge, texts: dict[str, str]) -> tuple[str, int, str]:
    known = next(iter(_known_endpoints(edge, texts)))
    index = -1 if edge[1] in {'sibling_of', 'spouse_of'} else int(known == edge[2])
    return edge[1], index, known


def _known_endpoints(edge: SemanticEdge, texts: dict[str, str]) -> set[str]:
    identifiers = {identity.casefold() for identity in texts}
    return {label for label in (edge[0], edge[2]) if label.casefold() not in identifiers}


def portable_schema(schema: dict, *, explicit_fields: bool = False) -> None:
    # Wire constraints use a structural subset. Local validation remains authoritative.
    for keyword in ('title', 'minLength', 'minItems', 'maxItems', 'pattern', 'default'):
        schema.pop(keyword, None)
    properties = schema.get('properties', {})
    if explicit_fields and properties:
        schema['required'] = list(properties)
    children = [*properties.values(), *schema.get('$defs', {}).values(), *schema.get('anyOf', ())]
    if 'items' in schema:
        children.append(schema['items'])
    for child in children:
        portable_schema(child, explicit_fields=explicit_fields)


def validate_stage_output(response: ProviderResponse, contract: type[T]) -> T:
    if response.finish_reason not in {None, 'stop'}:
        raise OutputContractFailure(f'Provider completion ended with {response.finish_reason}',
                                    retryable=response.finish_reason == 'length')
    if response.output_error:
        raise OutputContractFailure(f'Provider response violates JSON output contract: {response.output_error}',
                                    retryable=response.output_error != 'duplicate_json_key')
    try:
        return contract.model_validate(response.output)
    except ValidationError as error:
        # Model validators reject invalid identities or conflicting/duplicate canonical positions.
        # Re-sampling those replies could select a different substantive judgment.
        details = error.errors(include_url=False, include_input=False, include_context=False)
        retryable = all(item['type'] != 'value_error' for item in details)
        raise OutputContractFailure(str(error), retryable=retryable,
                                    paths=tuple(item['loc'] for item in details)) from error
