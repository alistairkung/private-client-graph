"""Owner pytest entry point, executed only in the immutable baseline container."""
import json
import sys
from types import ModuleType

import pytest
from pydantic import ValidationError

from private_client_graph.models import SourcedExtractionResult
from private_client_graph.models.canonical_state import CanonicalState

_wire = sys.stdout


def _write(packet: dict) -> None:
    print(json.dumps(packet), file=_wire, flush=True)


def _analyze(sources, client):
    _write({'kind': 'analyze', 'sources': [source.model_dump(mode='json') for source in sources]})
    while True:
        packet = json.loads(sys.stdin.readline())
        if packet['kind'] != 'complete':
            break
        try:
            response = client.post('https://api.deepseek.com/chat/completions', json=packet['body'])
            payload = response.json()
        except Exception:
            _write({'kind': 'fixture_rejected'})
            sys.stdin.readline()
            raise
        _write({'kind': 'response', 'response': payload})
    if packet['kind'] == 'analyzed':
        return (SourcedExtractionResult.model_validate(packet['extraction']),
                CanonicalState.model_validate(packet['state']))
    if packet.get('error') == 'validation':
        raise ValidationError.from_exception_data('Candidate validation', [])
    if packet.get('error') == 'runtime':
        raise RuntimeError('Candidate rejected the extraction')
    raise AssertionError('Owner test received an unsupported observation')


class _Recorder:
    # Count results inside owner pytest. Candidate stdout is never routed here.
    def pytest_terminal_summary(self, terminalreporter):
        self.passed = len(terminalreporter.stats.get('passed', []))


def main() -> None:
    module = ModuleType('private_client_graph.candidate')
    module.__dict__['analyze'] = _analyze
    sys.modules[module.__name__] = module
    recorder = _Recorder()
    recorder.passed = 0
    sys.stdout = sys.stderr
    exit_code = pytest.main(
        ['-s', '--disable-plugin-autoload', '--noconftest', '-p', 'no:cacheprovider',
         '-c', '/seed/pyproject.toml', '/seed/tests'], plugins=[recorder],
    )
    _write({'kind': 'report', 'exit_code': int(exit_code), 'passed': recorder.passed})


if __name__ == '__main__':
    main()
