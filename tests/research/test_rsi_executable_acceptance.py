from contextlib import contextmanager
import json
import subprocess
import sys
from time import monotonic
from types import SimpleNamespace

import pytest

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.rsi import execution, test_authority
from private_client_graph.rsi.execution import Admission, Exchange


_TOOL = {'type': 'function', 'function': {'name': 'submit_claims'}}
_TARGET = Admission(candidate='a' * 40, parent='b' * 40, tree='c' * 40, image='d' * 64)


def _scenario():
    return test_authority.AcceptanceScenario(
        sources=({'id': 'fictional', 'title': 'Note', 'text': 'There is no relevant relationship.'},),
        responses=((),), outcome='scored', prediction={'relationships': []}, maximum_calls=2,
    )


@pytest.mark.parametrize(('format_options', 'finish_reason', 'expected'), [
    ({}, 'stop', []),
    ({'response_format': {'type': 'text'}}, 'stop', []),
    ({'response_format': {'type': 'json_object'}}, 'stop', {'relationships': []}),
    ({'tools': [_TOOL], 'tool_choice': 'none'}, 'stop', []),
    ({'tools': [_TOOL], 'response_format': {'type': 'json_object'}}, 'stop', {'relationships': []}),
    ({'tools': [_TOOL]}, 'tool_calls', {'relationships': []}),
    ({'tools': [{'type': 'function', 'function': {'name': 'other'}}, _TOOL],
      'tool_choice': {'type': 'function', 'function': {'name': 'submit_claims'}}},
     'tool_calls', {'relationships': []}),
])
def test_owner_acceptance_substitutes_only_the_candidate_requested_format(
    monkeypatch, tmp_path, format_options, finish_reason, expected,
):
    request = {'model': 'deepseek-flash', **format_options}

    def execute(repository, target, sources, model, cap, deadline, complete):
        assert target == _TARGET and cap == 2
        payload = complete(request)
        assert payload['model'] == model
        choice, = payload['choices']
        assert choice['finish_reason'] == finish_reason
        message = choice['message']
        if finish_reason == 'stop':
            assert 'tool_calls' not in message
            assert json.loads(message['content']) == expected
        else:
            call, = message['tool_calls']
            assert call['type'] == 'function' and call['function']['name'] == 'submit_claims'
            assert json.loads(call['function']['arguments']) == expected
        return SimpleNamespace(outcome='scored', prediction=SourcedExtractionResult(relationships=[]),
                               exchanges=(Exchange(disposition='substituted', request=request, response=payload),))

    monkeypatch.setattr(test_authority, 'execute', execute)
    assert test_authority._passed_scenario(tmp_path, _TARGET, _scenario())


@pytest.mark.parametrize(('outcome', 'prediction', 'exchange_disposition', 'call_count'), [
    ('parse_failure', None, 'substituted', 1),
    ('scored', None, 'substituted', 1),
    ('scored', SourcedExtractionResult(relationships=[]), 'declined', 1),
    ('scored', SourcedExtractionResult(relationships=[]), 'substituted', 3),
])
def test_owner_acceptance_rejects_invalid_external_behaviour(
    monkeypatch, tmp_path, outcome, prediction, exchange_disposition, call_count,
):
    exchange = Exchange(disposition=exchange_disposition, request={'model': 'deepseek-flash'})
    monkeypatch.setattr(test_authority, 'execute', lambda *_: SimpleNamespace(
        outcome=outcome, prediction=prediction, exchanges=(exchange,) * call_count))
    assert not test_authority._passed_scenario(tmp_path, _TARGET, _scenario())



@pytest.mark.parametrize(('classification', 'outcome'), [(False, 'uncertain'), (True, 'execution_failure')])
def test_known_candidate_process_exit_is_recorded_without_a_prediction(monkeypatch, tmp_path, classification, outcome):
    class Worker:
        def exec(self, *_args, **_kwargs):
            return subprocess.Popen(
                [sys.executable, '-c', 'import sys; sys.stdin.readline(); raise SystemExit(7)'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )

    @contextmanager
    def sandbox(*_args):
        yield Worker()

    def deny(_request):
        raise AssertionError('No completion is expected')

    monkeypatch.setattr(execution, '_candidate_sandbox', sandbox)
    observed = execution.execute(tmp_path, _TARGET, list(_scenario().sources), 'deepseek-flash', 1,
                                 monotonic() + 10, deny, classify_process_exit=classification)
    assert observed.outcome == outcome
    assert observed.prediction is None and not observed.exchanges
