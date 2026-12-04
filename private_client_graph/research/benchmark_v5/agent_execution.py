"""Run a bounded, replayable tool loop inside one isolated Case role."""
from collections.abc import Callable
import time
from typing import Literal, TypedDict, TypeVar

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ValidationError

from .artifact_tools import AgentTurn, ArtifactTools, RejectedAction, Restore, ReviewerSelectionTurn
from .contracts import ToolTaskLimits
from .providers import Packet, ProviderResponse, input_fits, packet_wire_input
from .remediation import (
    Diagnostic, OutputContractFailure, RemediationFailure, _design_validation_error, _scientific, _unwrap,
    portable_schema, validate_stage_output,
)
from .storage import (
    AttemptFailure, DefinitiveConnectionFailure, InputEnvelopeExceeded, Journal, JournalIntegrityError, ProviderAuthorityFailure,
    RouteCommitmentFailure, read_record,
)


T = TypeVar('T', bound=BaseModel)


class AgentState(TypedDict, total=False):
    turn: int
    actions: int
    draft: dict
    issue: Diagnostic | None
    original_fragment: str | None
    feedback: dict
    latest_rejected_submission: dict
    terminal: str
    accepted: bool
    classification: Literal['individual_budget', 'provider_failure', 'declined']


def execute_tool_task(journal: Journal, slot: str, packet: Packet, contract: type[T], *,
                      validate: Callable[[T], None] | None = None, citation_selection: bool = False) -> T:
    """Reconstruct drafts and decisions from the initial and subsequent immutable receipts."""
    policy = journal.limits.tool_execution
    assert policy is not None and packet.stage in policy.stages
    limits = policy.limits_for(packet.stage)
    turns = limits.payable_turns(journal.maximum_input_route(packet.route))
    tools = ArtifactTools(packet.stage, contract,
                          {source['id']: source['text'] for source in packet.payload.get('sources', ())},
                          policy.reviewer_reconsideration, validate)

    def initial(state: AgentState) -> AgentState:
        try:
            response = journal.attempt(slot, packet)
        except DefinitiveConnectionFailure as error:
            connection = Diagnostic(kind='connection', reason=str(error))
            journal.retain(f'{slot}.agent-initial.json', {'diagnostic': _diagnostic(connection), 'draft': {}})
            return _draft_state({}, connection)
        except (ProviderAuthorityFailure, RouteCommitmentFailure):
            raise
        except InputEnvelopeExceeded as error:
            return {'terminal': str(error), 'classification': 'individual_budget'}
        except AttemptFailure as error:
            return {'terminal': str(error), 'classification': 'provider_failure'}
        issue, artifact = tools.assess(response)
        original_issue = issue
        unwrapped = _unwrap(response) if issue is not None else None
        if unwrapped is not None:
            issue, artifact = tools.assess(response.model_copy(update={'output': unwrapped, 'output_error': None}))
            response = response.model_copy(update={'output': unwrapped})
        draft = artifact.model_dump(mode='json') if artifact is not None else response.output
        journal.retain(f'{slot}.agent-initial.json', {
            'draft': draft, 'diagnostic': _diagnostic(issue), 'original_diagnostic': _diagnostic(original_issue),
            'deterministic_unwrap': unwrapped is not None,
        })
        state = _draft_state(draft, issue)
        if issue is None:
            state['terminal'] = 'accepted initial artifact'
            state['accepted'] = True
        elif issue.kind in {'provider', 'integrity'}:
            state['terminal'] = issue.reason
            state['classification'] = 'provider_failure'
        elif not draft and response.raw_content:
            state['original_fragment'] = response.raw_content
        return state

    def act(state: AgentState) -> AgentState:
        if state['turn'] >= turns or state['actions'] >= limits.tool_actions:
            return {'terminal': 'Individual task turn, action, or token budget exhausted', 'classification': 'individual_budget'}
        turn = state['turn'] + 1
        attempt = f'agent-{slot}-{turn}'
        if _time_exhausted(journal, slot, attempt, limits.seconds):
            return {'terminal': 'Individual task elapsed time exhausted', 'classification': 'individual_budget'}

        issue = state.get('issue')
        select = citation_selection and issue is not None and issue.kind == 'quotation'
        turn_contract = ReviewerSelectionTurn if select else AgentTurn
        request = _action_packet(packet, state, turns, limits, turn_contract=turn_contract)
        if select:
            assert issue is not None
            enriched = _with_citation_choices(request, tools, state['draft'], issue, journal)
            if enriched is None:
                turn_contract = AgentTurn
                request = _action_packet(packet, state, turns, limits)
            else:
                request = enriched
        try:
            reply = journal.attempt(attempt, request)
        except (ProviderAuthorityFailure, RouteCommitmentFailure):
            raise
        except InputEnvelopeExceeded as error:
            return {'terminal': str(error), 'classification': 'individual_budget'}
        except DefinitiveConnectionFailure as error:
            feedback = {'status': 'rejected', 'reason': str(error)}
            journal.retain(f'{attempt}.tool.json', {'feedback': feedback, 'draft': state['draft']})
            return {'turn': turn, 'feedback': feedback}
        except AttemptFailure as error:
            return {'terminal': str(error), 'classification': 'provider_failure'}
        return _apply_turn(journal, attempt, tools, state, turn, reply, turn_contract)

    graph: StateGraph[AgentState, None, AgentState, AgentState] = StateGraph(AgentState)
    graph.add_node('initial', initial)
    graph.add_node('act', act)
    graph.add_edge(START, 'initial')
    for node in ('initial', 'act'):
        graph.add_conditional_edges(node, lambda state: END if 'terminal' in state else 'act')
    result = graph.compile().invoke({}, config={'recursion_limit': turns + 4})
    terminal = result['terminal']
    if result.get('accepted'):
        journal.retain(f'{slot}.terminal.json', {'artifact': result['draft'], 'agent_outcome': terminal})
        return contract.model_validate(result['draft'])
    issue = result.get('issue')
    journal.retain(f'{slot}.terminal.json', {
        'terminal': terminal, 'draft': result.get('draft'), 'diagnostic': _diagnostic(issue),
        'agent_outcome': result['classification'],
    })
    raise RemediationFailure(terminal, diagnostic=issue is not None and _scientific(issue, packet))


def _draft_state(draft: dict, issue: Diagnostic | None) -> AgentState:
    return {'draft': draft, 'issue': issue, 'turn': 0, 'actions': 0, 'feedback': {}}


def _apply_turn(journal: Journal, attempt: str, tools: ArtifactTools[T], state: AgentState,
                turn: int, reply: ProviderResponse, turn_contract: type[AgentTurn] | type[ReviewerSelectionTurn] = AgentTurn) -> AgentState:
    draft = state['draft']
    issue = state.get('issue')
    proposal: AgentTurn | ReviewerSelectionTurn | None = None
    actions = state['actions']
    updates: AgentState = {}
    try:
        proposal = (validate_stage_output(reply, ReviewerSelectionTurn) if turn_contract is ReviewerSelectionTurn
                    else validate_stage_output(reply, AgentTurn))
        actions += 1
        outcome = tools.apply(proposal.action, draft, issue)
        draft = outcome.draft
        feedback = {'status': outcome.status, 'tool': proposal.action.tool, **outcome.details}
        if outcome.status == 'applied':
            issue, validated = tools.assess(ProviderResponse(output=draft))
            if issue is None:
                assert validated is not None
                draft = validated.model_dump(mode='json')
                feedback['automatic_completion'] = True
                updates = {'terminal': 'accepted validated correction', 'accepted': True}
        elif outcome.status == 'declined':
            updates = {'terminal': outcome.details['reason'], 'classification': 'declined'}
    except (RejectedAction, OutputContractFailure) as error:
        feedback = {'status': 'rejected', 'reason': str(error),
                    'tool': proposal.action.tool if proposal else None}
        if tools.stage == 'design':
            if isinstance(error, RejectedAction) and proposal and isinstance(proposal.action, Restore):
                submission = {'slot': attempt, 'artifact_json': proposal.action.artifact_json,
                              'diagnostic': _diagnostic(error.diagnostic) or {'reason': str(error)}}
                updates['latest_rejected_submission'] = submission
                feedback['submission_diagnostic'] = submission['diagnostic']
            elif isinstance(error.__cause__, ValidationError):
                feedback['action_diagnostic'] = _diagnostic(_design_validation_error(
                    error.__cause__, 'The proposed tool action failed validation'))
    journal.retain(f'{attempt}.tool.json', {
        'proposal': proposal.model_dump(mode='json') if proposal else None,
        'feedback': feedback, 'draft': draft, 'diagnostic': _diagnostic(issue),
    })
    return {'turn': turn, 'actions': actions, 'draft': draft, 'issue': issue, 'feedback': feedback, **updates}


def _diagnostic(issue: Diagnostic | None) -> dict | None:
    return issue.model_dump(mode='json') if issue else None


def _action_packet(packet: Packet, state: AgentState, turns: int, limits: ToolTaskLimits,
                   *, turn_contract: type[AgentTurn] | type[ReviewerSelectionTurn] = AgentTurn) -> Packet:
    schema = turn_contract.model_json_schema()
    portable_schema(schema, explicit_fields=True)
    _strict_action_literals(schema)
    prompt = (packet.prompt + '\nContinue your own task by returning reflection and exactly one typed action. '
              'Read only the authorized packet and tool results. Rejected actions leave your draft unchanged. '
              'For quotation patches use diagnosed paths and select a returned passage_id or an authorized source_id '
              'with absolute start and end offsets. Offsets count Unicode characters from zero and exclude the end. '
              'The tool builds the verbatim quotation. Only reconsider eligible opinions. '
              'For a Source ID that cannot be resolved, keep it in an added unresolved note as an invalid identifier. '
              'Restore structure only for invalid representations. The task completes as soon as a corrected draft validates. '
              'Use declare_inability when you cannot finish under the authorized bounds.')
    payload = {'original_input': packet.payload, 'task': {
        'draft': state['draft'], 'diagnostic': _diagnostic(state.get('issue')), 'feedback': state['feedback'],
        'turns_remaining': turns-state['turn'], 'actions_remaining': limits.tool_actions-state['actions'],
        'initial_fragment': state.get('original_fragment'),
    }}
    if packet.stage == 'design':
        task = payload['task']
        task['draft_diagnostic'] = task.pop('diagnostic')
        task['latest_rejected_submission'] = state.get('latest_rejected_submission')
        if task['latest_rejected_submission']:
            task['feedback'] = {key: value for key, value in state['feedback'].items() if key != 'submission_diagnostic'}
        prompt += (' For restore_structure, artifact_json must encode the MatterPlan object itself. '
                   'Use no draft wrapper. In each Source, received is a list of strings naming '
                   'earlier-listed Sources available on that Source date. The draft_diagnostic describes '
                   'the unchanged stored draft. If a replacement was rejected, use its own artifact_json '
                   'and diagnostic under latest_rejected_submission to continue the attempted repair.')
    return packet.model_copy(update={'prompt': prompt, 'payload': payload, 'output_schema': schema,
                                     'response_mode': 'json_schema'})


def _with_citation_choices(packet: Packet, tools: ArtifactTools, draft: dict, issue: Diagnostic,
                           journal: Journal) -> Packet | None:
    prompt = (packet.prompt + ' Prefer select_quotations with citation and passage_id handles. Select only a '
              'passage that supports your existing claim. A verbatim passage alone does not establish support. '
              'Use a passage from the displayed choices or a same-Source read or literal search result. '
              'For path-based edits use the citation-object path, without appending quote.')
    for include_passages in (True, False):
        choices = tools.citation_choices(draft, issue, include_passages=include_passages)
        task = {**packet.payload['task'], 'citation_choices': choices}
        proposal = packet.model_copy(update={'prompt': prompt, 'payload': {**packet.payload, 'task': task}})
        bound = proposal.model_copy(update={'route': journal.maximum_input_route(proposal.route)})
        if input_fits(bound, *packet_wire_input(bound)):
            return proposal
    return None


def _strict_action_literals(node: object) -> None:
    if isinstance(node, dict):
        if 'const' in node:
            node['enum'] = [node.pop('const')]
        for child in node.values():
            _strict_action_literals(child)
    elif isinstance(node, list):
        for child in node:
            _strict_action_literals(child)


def _time_exhausted(journal: Journal, slot: str, attempt: str, seconds: int) -> bool:
    directory = journal.directory / 'attempts'
    clock = directory / f'{slot}.agent-clock.json'
    if not clock.exists():
        if journal.replay:
            raise JournalIntegrityError('Retained task clock is missing')
        journal.retain(clock.name, {'started': time.time()})
    stop = directory / f'{attempt}.agent-limit.json'
    if stop.exists():
        journal.retain(stop.name, {'reason': 'individual_elapsed_limit'})
        return True
    if journal.replay or journal.has_attempt(attempt) or (directory / f'{attempt}.stop.json').exists():
        return False
    if time.time() - read_record(clock)['started'] < seconds:
        return False
    journal.retain(stop.name, {'reason': 'individual_elapsed_limit'})
    return True
