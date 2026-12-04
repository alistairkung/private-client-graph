import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from test_benchmark_v5_case import DocumentaryProvider


def test_standalone_cli_commissions_publishes_and_verifies_a_benchmark_run(tmp_path):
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

    selection = tmp_path / 'selection.yml'
    selection.write_text(f'case_ids: [{result["case_id"]}]\nrationale: One standalone recorded Case.\n')
    snapshot = command('publish', str(selection))
    assert command('verify', snapshot['digest'], '--kind', 'snapshot')['roster'] == snapshot['roster']
    evaluation = tmp_path / 'evaluation.yml'
    evaluation.write_text(f'snapshot: {snapshot["digest"]}\n')
    candidate = tmp_path / 'candidate.json'
    candidate.write_text(json.dumps({'extraction': {'payload': {'relationships': [{
        'source_name': 'Marta Bell', 'relationship_type': 'trustee_of', 'target_name': 'Alder Trust',
        'source_id': 'deed', 'supporting_text': 'Marta Bell is trustee of Alder Trust.',
    }]}}}))
    run = command('evaluation-submit', str(evaluation), '--request-key', 'recorded-run')['run_id']
    score = command('evaluation-continue', run, '--recorded', str(candidate))
    assert score['graph_f1'] == score['evidence_adjusted_f1'] == score['proof_completion'] == 1
    assert command('verify', run, '--kind', 'evaluation') == score


def test_interactive_cli_saves_explicit_negative_control_without_submitting(tmp_path, monkeypatch, capsys):
    from private_client_graph.research.benchmark_v5.__main__ import main

    request = tmp_path / 'negative-control.yml'
    answers = iter(['negative_control', 'The status of a proposed officeholder', '', '', '', '', '', 'n'])
    monkeypatch.setattr('builtins.input', lambda _prompt: next(answers))
    main(['--root', str(tmp_path / 'custody'), 'interactive', '--save', str(request)])

    preview = json.loads(capsys.readouterr().out)
    assert preview['request']['objective'] == 'negative_control'
    assert 'objective: negative_control' in request.read_text()
    assert not (tmp_path / 'custody').exists()
