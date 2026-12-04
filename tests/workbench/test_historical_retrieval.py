import sys
from types import SimpleNamespace

from private_client_graph.workbench.historical_retrieval import _read_original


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
    (package / 'workbench/run_inspection.py').write_text(
        'from types import SimpleNamespace\n'
        'def read_run(root, experiment, run_id):\n'
        '    return SimpleNamespace(model_dump_json=lambda: run_id)\n')
    monkeypatch.setenv('PCG_HISTORICAL_RETRIEVAL_CHECKOUT', str(checkout))
    monkeypatch.setenv('PCG_HISTORICAL_RETRIEVAL_PYTHON', sys.executable)

    bundle = SimpleNamespace(path=tmp_path / 'runs' / 'sealed')
    assert _read_original(bundle, 'detail', 'experiment').strip() == 'sealed'
