"""The shared policy uses only structured turn inputs and caller-owned capabilities."""

from pathlib import Path
import subprocess
import sys

import pytest

from private_client_graph.research.progress import Progress, ProgressEvent, ProgressLimits, actions_for


def test_only_new_event_identities_affect_progress_and_drift():
    empty = Progress()
    first = empty.apply(ProgressEvent(observation_ids=('evidence-a',)))
    duplicate = first.apply(ProgressEvent(observation_ids=('evidence-a',), rejected=True))
    recovered = duplicate.apply(ProgressEvent(advance_ids=('committed-a',)))
    revisited = recovered.apply(ProgressEvent(advance_ids=('committed-a',), observation_ids=('evidence-b',)))

    assert (empty.stalled, empty.observations) == (0, 0)
    assert (first.stalled, first.drift, first.observations) == (1, 0, 1)
    assert (duplicate.stalled, duplicate.drift, duplicate.corrections, duplicate.observations) == (2, 1, 1, 1)
    assert (recovered.stalled, recovered.drift, recovered.corrections) == (0, 0, 0)
    assert (revisited.stalled, revisited.drift, revisited.observations) == (1, 0, 2)
    assert duplicate.apply(ProgressEvent(advance_ids=('committed-a',))) == recovered


def test_limits_reserve_closure_and_choose_only_caller_owned_actions():
    five = ProgressLimits(ceiling=5, discretionary=4, stagnation=2, completion=1)
    seven = ProgressLimits(ceiling=7, discretionary=6, stagnation=3, completion=1)
    progress = Progress().apply(ProgressEvent()).apply(ProgressEvent())
    assert five.mode(progress, used=2) == 'decide'
    assert seven.mode(progress, used=2) == 'explore'
    advanced = progress.apply(ProgressEvent(advance_ids=('a',)))
    assert five.mode(advanced, used=3) == 'explore'
    assert five.mode(advanced, used=3, needs_decision=True) == 'decide'
    assert five.mode(advanced, used=2, completion_only=True) == 'close'
    assert five.mode(advanced, used=4, needs_decision=True) == 'close'

    offered = ('sample', 'finalize', 'check')
    restrictions = {'decide': {'check', 'finalize'}, 'close': {'finalize', 'not-offered'}}
    assert actions_for('explore', offered, restrictions) == offered
    assert actions_for('decide', offered, restrictions) == ('finalize', 'check')
    assert actions_for('close', offered, restrictions) == ('finalize',)
    assert actions_for('close', offered, {'close': ()}) == ()


@pytest.mark.parametrize(('discretionary', 'stagnation', 'completion'), [(5, 2, 1), (4, 0, 1), (4, 2, 0)])
def test_limits_reject_unfunded_or_unbounded_partitions(discretionary, stagnation, completion):
    with pytest.raises(ValueError):
        ProgressLimits(ceiling=5, discretionary=discretionary, stagnation=stagnation, completion=completion)


def test_policy_file_runs_without_importing_pcg_or_site_packages():
    module = Path(__file__).resolve().parents[1] / 'private_client_graph/research/progress.py'
    script = """
from runpy import run_path
import sys

policy = run_path(sys.argv[1])
progress = policy['Progress']().apply(policy['ProgressEvent'](advance_ids=('opaque-id',)))
assert policy['ProgressLimits'](3, 2, 1, 1).mode(progress, used=2) == 'close'
assert policy['actions_for']('close', ('write', 'finish'), {'close': ('finish',)}) == ('finish',)
assert not any(name == 'private_client_graph' or name.startswith('private_client_graph.') for name in sys.modules)
"""
    subprocess.run([sys.executable, '-I', '-S', '-c', script, str(module)], check=True)
