"""Enforce the active tool menu on the completion OpenCode can execute."""

from hashlib import sha256
import json


def enforce_tools(payload: bytes, offered: list[dict], phase: str) -> tuple[bytes, bool]:
    """Keep the provider receipt intact and give OpenCode safe correction feedback."""
    frames = _frames(payload)
    allowed = {row['function']['name'] for row in offered}
    if _allowed_calls(frames, allowed):
        return payload, False

    usage_frame, = (frame for frame in frames if frame.get('usage') is not None)
    head = {key: usage_frame[key] for key in ('id', 'object', 'created', 'model') if key in usage_frame}
    if allowed:
        delta = {'role': 'assistant', 'tool_calls': [{
            'index': 0, 'type': 'function', 'id': 'rsi-blocked-' + sha256(payload).hexdigest()[:16],
            'function': {'name': 'invalid', 'arguments': json.dumps({
                'tool': 'coding tool', 'error': f'The {phase} phase blocked a tool action before execution. '
                f'Use one of {", ".join(sorted(allowed))}, or finish with the blocker.',
            })},
        }]}
        finish = 'tool_calls'
    else:
        delta = {'role': 'assistant', 'content': f'The {phase} phase blocked a tool action before execution.'}
        finish = 'stop'
    response = [
        {**head, 'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]},
        {**head, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}], 'usage': usage_frame['usage']},
    ]
    return b''.join(b'data: ' + json.dumps(frame).encode() + b'\n\n' for frame in response) + b'data: [DONE]\n\n', True


def _frames(payload: bytes) -> list[dict]:
    frames = []
    finished = False
    for line in payload.splitlines():
        if not line.strip() or line.startswith(b':'):
            continue
        if finished or not line.startswith(b'data:'):
            raise ValueError('Unexpected coding completion event')
        data = line[5:].strip()
        if data == b'[DONE]':
            finished = True
            continue
        frame = json.loads(data)
        if not isinstance(frame, dict):
            raise ValueError('Invalid coding completion event')
        frames.append(frame)
    if not finished:
        raise ValueError('Incomplete coding completion')
    return frames


def _allowed_calls(frames: list[dict], allowed: set[str]) -> bool:
    name = ''
    started = False
    for frame in frames:
        choices = frame.get('choices', [])
        if not isinstance(choices, list):
            raise ValueError('Invalid coding completion choices')
        for choice in choices:
            if not isinstance(choice, dict) or not isinstance(choice.get('delta', {}), dict):
                raise ValueError('Invalid coding completion delta')
            delta = choice.get('delta', {})
            if choice.get('index') != 0 or 'function_call' in delta or 'message' in choice:
                return False
            calls = delta.get('tool_calls')
            if calls is not None and not isinstance(calls, list):
                raise ValueError('Invalid coding tool call list')
            for call in calls or ():
                if not isinstance(call, dict) or call.get('index') != 0 or call.get('type', 'function') != 'function':
                    return False
                # More than one call cannot share the same index and start a new identity.
                if call.get('id'):
                    if started:
                        return False
                    started = True
                function = call.get('function', {})
                if not isinstance(function, dict):
                    raise ValueError('Invalid coding tool function')
                name += function.get('name') or ''
    return not (started or name) or (started and name in allowed)
