"""Real stored-history browser server; never invokes a stochastic boundary."""
import os
import sys
import tempfile
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from private_client_graph.persistence.database import database_engine
from private_client_graph.workbench.index import rebuild_index
from private_client_graph.workbench.restore import restore_archive

with tempfile.TemporaryDirectory(prefix='pcg-research-browser-') as directory:
    root = Path(directory).resolve()
    for name in ('issue-91-demonstration', 'issue-92-pilot'):
        restore_archive(ROOT / 'research/history' / f'{name}.zip', root / name)
    # Explicit exceptional-state fixtures derived from retained history, in a temporary directory only.
    restore_archive(ROOT / 'research/history/issue-92-pilot.zip', root / 'incomplete-history')
    (root / 'incomplete-history/CHECKSUMS.json').unlink()
    (root / 'incomplete-history/results/case_03_fixture-resolve-3.json').unlink()
    (root / 'corrupt-history').mkdir()
    (root / 'corrupt-history/manifest.json').write_text('{invalid')
    if os.getenv('PCG_BROWSER_LIVE') != '1' and os.getenv('PCG_BROWSER_EXECUTION') != '1':
        from benchmark_workbench_fixture import register_benchmark_browser_fixture

        register_benchmark_browser_fixture(root)
    os.environ['PCG_RESEARCH_ARTIFACTS'] = str(root)
    if os.getenv('PCG_BROWSER_BENCHMARK') == '1':
        from benchmark_live_browser_fixture import install_ci_cost_results, install_leaderboard, install_workload

        os.environ['PCG_BENCHMARK_V4_CUSTODY'] = str(root)
        install_workload()
        install_leaderboard(root)
        install_ci_cost_results(root)
        from private_client_graph.workbench import workspace_execution
        # Preserve the other live browser cases' explicit repository fixture selection.
        workspace_execution.default_benchmark_draft = lambda _: None
    rebuild_index(database_engine(), root)
    from private_client_graph.workbench.api import create_app
    app = create_app()
    if os.getenv('PCG_BROWSER_LIVE') == '1':
        from private_client_graph.research.live_accounting import initialize_task
        import subprocess
        initialize_task(root, 'Substituted provider browser test task')
        os.environ['PCG_RESEARCH_LIVE_ENABLED'] = '1'
        real_popen = subprocess.Popen
        def substituted_worker(args, **kwargs):
            return real_popen([args[0], str(ROOT / 'tests/research_live_worker.py'), *args[3:]], **kwargs)
        from private_client_graph.workbench import supervisor
        supervisor.subprocess.Popen = substituted_worker
    if os.getenv('PCG_BROWSER_EXECUTION') == '1':
        from private_client_graph.workbench.execution_api import create_execution_app
        app = create_execution_app()
    uvicorn.run(app, host='127.0.0.1', port=4175)
