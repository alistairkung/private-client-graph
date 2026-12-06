"""The coding and research contract for a request for information."""

from collections.abc import Callable
import json
import re

from .contracts import ArchitectureFinding, ImplementationRfi, RfiDecision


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

def _unique_keys(items: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('Duplicate key in architecture finding')
        result[key] = value
    return result


def parse_architecture_finding(text: str) -> ArchitectureFinding | None:
    """Extract one unambiguous report from the worker's terminal text."""
    envelopes = list(re.finditer(r'\{\s*"implementation_rfi"\s*:', text))
    if len(envelopes) != 1:
        return None
    try:
        value, _ = json.JSONDecoder(object_pairs_hook=_unique_keys).raw_decode(text, envelopes[0].start())
        if isinstance(value, dict) and set(value) == {'implementation_rfi'}:
            return ArchitectureFinding.model_validate(value['implementation_rfi'])
    except (ValueError, RecursionError):
        pass
    return None


def _worker_message(receipt: str) -> tuple[str, list[tuple[str, str]]]:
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
    return text, list(calls.values())


def reported_architecture_findings(receipt: str, harness: str) -> list[ArchitectureFinding]:
    text, calls = _worker_message(receipt)
    if harness == 'opencode':
        finding = parse_architecture_finding(text)
        return [finding] if finding else []
    findings = []
    for name, arguments in calls:
        if name != 'request_information':
            continue
        try:
            findings.append(ArchitectureFinding.model_validate(json.loads(arguments, object_pairs_hook=_unique_keys)['rfi']))
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
    return findings


def reported_rfis(receipt: str, harness: str) -> list[ImplementationRfi]:
    text, calls = _worker_message(receipt)
    if harness == 'opencode':
        finding = parse_rfi(text)
        return [finding] if finding else []
    return [finding for name, arguments in calls if name == 'request_information'
            and (finding := _parse_tool(arguments))]


def _parse_tool(arguments: str) -> ImplementationRfi | None:
    try:
        return ImplementationRfi.model_validate(json.loads(arguments)['rfi'])
    except (ValueError, KeyError, TypeError):
        return None
