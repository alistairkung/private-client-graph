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


def _completion(rows: list[dict]) -> dict:
    function = {'name': 'SourcedExtractionResult', 'arguments': json.dumps({'relationships': rows})}
    message = {'role': 'assistant', 'content': '', 'tool_calls': [
        {'type': 'function', 'id': 'trial', 'function': function}]}
    return {'id': 'trial', 'model': 'deepseek-flash', 'choices': [
        {'index': 0, 'message': message, 'finish_reason': 'tool_calls'}]}
