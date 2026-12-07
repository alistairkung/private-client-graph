"""Independent black-box checks supplied only to the owner evaluator."""
from pathlib import Path
import json
from time import monotonic

from private_client_graph.models.source import Source

from .execution import Admission, execute


def check_retry_contract(repository: Path, admission: Admission) -> dict:
    sources = [Source(id='z-note', title='Note', text='Lin is trustee of Elm Trust.'),
               Source(id='a-note', title='Note', text='Elm Trust is administered locally.')]
    row = {'source_name': 'Lin', 'target_name': 'Elm Trust', 'relationship_type': 'trustee_of',
           'source_id': 'z-note', 'supporting_text': sources[0].text}
    scenarios: list[tuple[str, list[list[dict]], int, bool | None]] = [
        ('empty_then_supported', [[], [row]], 2, True),
        ('empty_twice', [[], []], 2, False),
        ('supported_first', [[row]], 1, True),
        ('invalid_first', [[{**row, 'relationship_type': 'unsupported'}]], 1, None),
    ]
    passed = {}
    for label, responses, count, supported in scenarios:
        pending = iter(responses)

        def substitute(_):
            return _completion(next(pending))

        result = execute(repository, admission, sources, 'deepseek-flash', 3, monotonic() + 20, substitute)
        expected_sources = [item.model_dump() for item in sources]
        observed = [item.request for item in result.exchanges]
        matched = (len(observed) == count and all(
            json.loads(body['messages'][1]['content']) == expected_sources for body in observed))
        if supported is None:
            passed[label] = matched and result.prediction is None
        else:
            expected = [row] if supported else []
            passed[label] = (matched and result.outcome == 'scored' and result.prediction is not None
                             and result.prediction.model_dump() == {'relationships': expected})
    return {'passed': all(passed.values()), 'scenarios': passed}


def substitute_extraction(request: dict, rows: list[dict]) -> dict:
    """Render the same owner fixture in the requested DeepSeek Flash wire format."""
    response_format = request.get('response_format', {'type': 'text'})
    mode = response_format.get('type') if isinstance(response_format, dict) else None
    if mode not in ('text', 'json_object'):
        raise ValueError('Unsupported acceptance response format')
    tool = _fixture_tool(request, prefers_json=mode == 'json_object')
    if tool is not None:
        return _completion(rows, tool)
    content = json.dumps({'relationships': rows} if mode == 'json_object' else rows)
    return _chat_completion({'role': 'assistant', 'content': content}, 'stop')


def _fixture_tool(request: dict, *, prefers_json: bool) -> str | None:
    choice = request.get('tool_choice', 'auto')
    if choice == 'none' or (choice == 'auto' and prefers_json):
        return None
    tools = request.get('tools', [])
    if not isinstance(tools, list):
        raise ValueError('Invalid acceptance tool declarations')
    functions = {}
    for tool in tools:
        function = tool.get('function') if isinstance(tool, dict) and tool.get('type') == 'function' else None
        name = function.get('name') if isinstance(function, dict) else None
        if not isinstance(name, str) or not name or name in functions:
            raise ValueError('Invalid acceptance tool declaration')
        functions[name] = function
    if isinstance(choice, dict):
        function = choice.get('function')
        name = function.get('name') if isinstance(function, dict) else None
        if choice.get('type') == 'function' and isinstance(name, str) and name in functions:
            return name
        raise ValueError('Acceptance tool choice must name a declared function')
    if choice not in ('auto', 'required'):
        raise ValueError('Unsupported acceptance tool choice')
    if len(functions) == 1:
        return next(iter(functions))
    if 'SourcedExtractionResult' in functions:
        return 'SourcedExtractionResult'
    if choice == 'required':
        raise ValueError('Acceptance requires an unambiguous tool choice')
    return None


def _completion(rows: list[dict], tool: str = 'SourcedExtractionResult') -> dict:
    function = {'name': tool, 'arguments': json.dumps({'relationships': rows})}
    message = {'role': 'assistant', 'content': '', 'tool_calls': [
        {'type': 'function', 'id': 'trial', 'function': function}]}
    return _chat_completion(message, 'tool_calls')


def _chat_completion(message: dict, finish_reason: str) -> dict:
    return {'id': 'trial', 'model': 'deepseek-flash', 'choices': [
        {'index': 0, 'message': message, 'finish_reason': finish_reason}]}
