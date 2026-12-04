import sys
from types import SimpleNamespace

import pytest

from private_client_graph.research.agent_designs import LEXICAL_DENSE_HYBRID_RECONCILIATION, get_agent_design
from private_client_graph.research.lexical_dense_contracts import FrozenLexicalDenseRetrievalPlan
from private_client_graph.research.run_plan import RunPlan
from private_client_graph.workbench import historical_retrieval


def test_original_reader_accepts_pre_dense_bm25_verifier(tmp_path, monkeypatch):
    checkout = tmp_path / 'checkout'
    package = checkout / 'private_client_graph'
    for directory in (package / 'research', package / 'workbench'):
        directory.mkdir(parents=True)
        (directory / '__init__.py').touch()
    (package / '__init__.py').touch()
    (package / 'research/artifacts.py').write_text(
        'from types import SimpleNamespace\n'
        'class Bundle:\n'
        '    @staticmethod\n'
        '    def open(path):\n'
        '        return SimpleNamespace(plan=SimpleNamespace(retrieval=path.name))\n')
    (package / 'research/retrieval_run.py').write_text(
        'def verify_retrieval_binding(plan):\n'
        '    assert plan == "sealed"\n')
    (package / 'workbench/artifacts.py').write_text('def artifact_digest(path):\n    return path.name\n')
    (package / 'workbench/workspaces.py').write_text(
        'import json\n'
        'def experiment_path(root, identity):\n'
        '    return root / "experiments" / identity\n'
        'def read_record(path):\n'
        '    return json.loads(path.read_text())\n'
        'def run_is_archived(root, experiment, run_id):\n'
        '    return False\n')
    (package / 'workbench/run_inspection.py').write_text(
        'from types import SimpleNamespace\n'
        'def read_experiment(root, experiment):\n'
        '    raise ValueError("A newer Agent Design is unavailable in this checkout")\n'
        'def read_run(root, experiment, run_id):\n'
        '    assert run_id in read_experiment(root, experiment).run_ids\n'
        '    return SimpleNamespace(model_dump_json=lambda: run_id)\n')
    monkeypatch.setenv('PCG_HISTORICAL_RETRIEVAL_CHECKOUT', str(checkout))
    monkeypatch.setenv('PCG_HISTORICAL_RETRIEVAL_PYTHON', sys.executable)

    bundle = SimpleNamespace(path=tmp_path / 'runs' / 'sealed', plan=None)
    workspace = bundle.path.parent / 'experiments' / 'experiment'
    (workspace / 'runs').mkdir(parents=True)
    (workspace / 'workspace.json').write_text('{"schema_version":1,"id":"experiment"}')
    membership = workspace / 'runs/sealed.json'
    membership.write_text('{"run_id":"sealed","experiment_id":"experiment"}')
    assert historical_retrieval._read_original(bundle, 'detail', 'experiment').strip() == 'sealed'
    membership.write_text('{"run_id":"different","experiment_id":"experiment"}')
    with pytest.raises(ValueError, match='Historical retrieval integrity verification failed'):
        historical_retrieval._read_original(bundle, 'detail', 'experiment')


def test_lexical_dense_replay_uses_its_own_original_runtime(tmp_path, monkeypatch):
    plan = RunPlan.model_construct(agent_design=get_agent_design(LEXICAL_DENSE_HYBRID_RECONCILIATION).commit(),
                                   retrieval=FrozenLexicalDenseRetrievalPlan.model_construct())
    bundle = SimpleNamespace(path=tmp_path / 'runs' / 'sealed', plan=plan)

    def mismatched_binding(_):
        raise ValueError('Runtime differs from the frozen binding')

    monkeypatch.setattr(historical_retrieval, 'verify_registered_binding', mismatched_binding)
    monkeypatch.setenv('PCG_HISTORICAL_RETRIEVAL_CHECKOUT', str(tmp_path))
    monkeypatch.setenv('PCG_HISTORICAL_RETRIEVAL_PYTHON', sys.executable)
    monkeypatch.delenv('PCG_HISTORICAL_LEXICAL_DENSE_CHECKOUT', raising=False)
    assert historical_retrieval._needs_original_verifier(bundle)
    with pytest.raises(historical_retrieval.HistoricalReplayUnavailable):
        historical_retrieval._read_original(bundle, 'detail', 'experiment')

    original = tmp_path / 'lexical-dense'
    original.mkdir()
    monkeypatch.setenv('PCG_HISTORICAL_LEXICAL_DENSE_CHECKOUT', str(original))
    monkeypatch.setenv('PCG_HISTORICAL_LEXICAL_DENSE_PYTHON', sys.executable)

    def archived_verifier(args, *, cwd, env, **_):
        assert cwd == original and args[:3] == [sys.executable, '-I', '-B']
        assert 'DEEPSEEK_API_KEY' not in env and env.get('PCG_RESEARCH_LIVE_ENABLED') is None
        return SimpleNamespace(returncode=0, stdout='verified original')

    monkeypatch.setattr(historical_retrieval.subprocess, 'run', archived_verifier)
    assert historical_retrieval._read_original(bundle, 'detail', 'experiment') == 'verified original'
