"""The coding and research contract for a request for information."""

from collections.abc import Callable
import json

from .contracts import ImplementationRfi, RfiDecision


AskResearch = Callable[[ImplementationRfi], RfiDecision | None]


def parse_rfi(text: str) -> ImplementationRfi | None:
    """Recognize only a terminal native OpenCode message with the exact envelope."""
    text = text.strip()
    if text.startswith('```json\n') and text.endswith('\n```'):
        text = text[8:-4]
    try:
        envelope = json.loads(text)
        if isinstance(envelope, dict) and set(envelope) == {'implementation_rfi'}:
            return ImplementationRfi.model_validate(envelope['implementation_rfi'])
    except ValueError:
        pass
    return None

def reported_rfis(receipt: str, harness: str) -> list[ImplementationRfi]:
    text = ''
    calls: dict[int, tuple[str, str]] = {}
    for line in receipt.splitlines():
        if not line.startswith('data: ') or line == 'data: [DONE]':
            continue
        for choice in json.loads(line[6:]).get('choices', []):
            delta = choice.get('delta', {})
            text += delta.get('content') or ''
            for call in delta.get('tool_calls') or []:
                index = call['index']
                name, arguments = calls.get(index, ('', ''))
                function = call.get('function', {})
                calls[index] = (name + (function.get('name') or ''), arguments + (function.get('arguments') or ''))
    if harness == 'opencode':
        finding = parse_rfi(text)
        return [finding] if finding else []
    return [finding for name, arguments in calls.values() if name == 'request_information'
            and (finding := _parse_tool(arguments))]


def _parse_tool(arguments: str) -> ImplementationRfi | None:
    try:
        return ImplementationRfi.model_validate(json.loads(arguments)['rfi'])
    except (ValueError, KeyError, TypeError):
        return None
