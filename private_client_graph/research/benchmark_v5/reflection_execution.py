"""Admission and ordered Source inspection for an opted-in reflection turn."""
from collections.abc import Callable

from .artifact_tools import ArtifactTools, PASSAGE_FINGERPRINT_CHARACTERS, ReadSource, SOURCE_READ_CHARACTERS
from .construction_tools import decode_tool_call, issue, rejected_submission
from .contracts import MatterPlan
from .providers import Packet, ProviderResponse, input_fits, packet_wire_input


def decode_reflection(response: ProviderResponse, names: list[str], maximum: int, *,
                      proportionate: bool = False) -> tuple[list[dict], list[dict]]:
    if response.finish_reason not in {None, 'tool_calls', 'stop'}:
        return [], [issue([], 'incomplete_response', f'Provider completion ended with {response.finish_reason}')]
    calls = response.tool_calls
    count = len(calls) if isinstance(calls, list) else 0
    if not 1 <= count <= maximum:
        return [], [issue(['tool_calls'], 'tool_call_count',
                          f'Received {count} calls. Return one action or up to {maximum} inspect_source calls')]

    decisions = []
    errors: list[dict] = []
    for index, call in enumerate(calls):
        decision, invalid = decode_tool_call(call, names, index, strict=True, proportionate=proportionate)
        if decision is None:
            errors.extend(invalid)
        elif count > 1 and decision['action'] != 'inspect':
            name = call['function']['name']
            errors.append(issue(['tool_calls', index, 'function', 'name'], 'singleton_required',
                                f'{name} must be the only action in its response'))
        else:
            decisions.append(decision)
    return ([], errors) if errors else (decisions, [])


def inspect_sources(reads: list[ReadSource], follow_up: Packet, *,
                    admit: Callable[[int, dict, list[dict]], dict | None] | None = None) -> tuple[dict, list[dict]]:
    """Check every Source and reserve result context before calling the existing read handler."""
    documents = {source['id']: source['text'] for source in follow_up.payload['sources']}
    errors = []
    projections: list[dict] = []
    for index, read in enumerate(reads):
        text = documents.get(read.source_id)
        if text is None:
            errors.append(issue(['tool_calls', index, 'arguments', 'source_id'],
                                'unknown_source', 'Choose a Source in this draft'))
        elif read.offset >= len(text):
            errors.append(issue(['tool_calls', index, 'arguments', 'offset'],
                                'source_offset', f'Choose an offset below {len(text)}'))
        else:
            projection = _project_passage(read, len(text))
            if admit is not None and (rejection := admit(index, projection, projections)) is not None:
                errors.append(rejection)
            projections.append(projection)
    if errors:
        return {}, errors
    if not _feedback_fits(follow_up, _observation(projections)):
        return {}, [issue(['tool_calls'], 'result_context_limit',
                          'The combined excerpts may exceed the next request budget. Choose fewer reads')]

    tools = ArtifactTools('reflect', MatterPlan, documents, False)
    return _observation([tools.apply(read, {}, None).details for read in reads]), []


def reflection_rejection(response: ProviderResponse, errors: list[dict], slot: str, follow_up: Packet) -> tuple[dict, dict]:
    full = {**rejected_submission(response, errors), 'response_slot': slot}
    if _feedback_fits(follow_up, full):
        return full, full
    compact = {key: value for key, value in full.items() if key != 'latest_rejected_submission'}
    compact['submission_omitted_for_context'] = True
    if len(errors) > 1 and not _feedback_fits(follow_up, compact):
        compact.update(errors=errors[:1], omitted_error_count=len(errors) - 1)
    return full, compact


def _feedback_fits(packet: Packet, feedback: dict) -> bool:
    next_packet = packet.model_copy(update={'payload': {**packet.payload, 'feedback': feedback}})
    return input_fits(next_packet, *packet_wire_input(next_packet))


def _observation(passages: list[dict]) -> dict:
    return {'status': 'observed', 'results': [
        {'index': index, 'tool': 'inspect_source', 'result': {'status': 'observed', **passage}}
        for index, passage in enumerate(passages)
    ]}


def _project_passage(read: ReadSource, length: int) -> dict:
    start = read.offset
    end = min(length, start + SOURCE_READ_CHARACTERS)
    fingerprint = '0' * PASSAGE_FINGERPRINT_CHARACTERS
    # The JSON encoder can consume six bytes per escaped character. No Source text is read here.
    return {'source_id': read.source_id, 'start': start, 'end': end,
            'passage_id': f'{read.source_id}:{start}:{end}:{fingerprint}', 'text': '\0' * (end - start)}
