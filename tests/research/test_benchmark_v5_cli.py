import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from test_benchmark_v5_case import DocumentaryProvider


def test_yaml_preflight_and_recorded_case_use_same_typed_cli(tmp_path):
    root = tmp_path / 'custody'
    request = tmp_path / 'case.yml'
    request.write_text('documentary_brief: PRIVATE COMMISSION\ncriteria:\n  - unit: sources\n    minimum: 1\n')
    fixture = tmp_path / 'recorded.json'
    provider = DocumentaryProvider()
    fixture.write_text(json.dumps({stage: provider(SimpleNamespace(stage=stage, payload={})).model_dump(mode='json')
                                   for stage in ('design', 'author', 'review', 'adjudicate')}))

    def command(*args):
        result = subprocess.run([sys.executable, '-m', 'private_client_graph.research.benchmark_v5',
                                 '--root', str(root), *args], capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    preview = command('preflight', str(request))
    assert len(preview['digest']) == 64
    assert not root.exists()
    result = command('submit', str(request), '--recorded', str(fixture), '--wait', '--request-key', 'case')
    assert result['disposition'] == 'admitted'
    assert result['criteria'][0]['met']
    assert command('verify', result['case_id']) == result
