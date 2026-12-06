"""Run the unattended scientific handoff through both production CLI entrypoints."""

import json
import socket
import sys

import httpx2
import pytest

from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.coordinator import __main__ as cli, agent, overnight, study
from private_client_graph.research.coordinator.contracts import RoundPlan
from test_arh_prospective_execution import ROUND_ID, STOP_RULE, _substitute_execution
from test_coordinator_precommitment import DECLINE, plan_call


@pytest.fixture
def execute(monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail('Overnight rehearsal attempted a real network connection')

    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket.socket, 'connect_ex', forbidden)
    monkeypatch.setattr(cli, '_clean_checkout', lambda: None)
    monkeypatch.setattr(cli, '_provider_keys', lambda _: ('sample-router', 'sample-deepseek'))

    def invoke(root, *args):
        monkeypatch.setattr(sys, 'argv', ['overnight', '--root', str(root), *args])
        overnight.main()
        return json.loads(capsys.readouterr().out)

    return invoke


def _authorize(execute, root):
    frozen = execute(root, 'preflight')
    assert not root.exists()
    assert frozen['budget'] == {'attempts': 925, 'usd': '269.3305344'}
    assert execute(root, 'authorize', '--approve-digest', frozen['digest'],
                   '--approval-reference', 'Sockets blocked during fixture') == frozen
    return frozen


def _checkpoint_transport(monkeypatch, proposals, reviews, fallback=None):
    author, reviewer = iter(proposals), iter(reviews)
    reviewed, feedback = [], []

    def respond(url, **kwargs):
        body = kwargs['json']
        wire = json.loads(body['messages'][1]['content'])['documentary_input']
        if 'scientific_review_feedback' in wire:
            assert body['model'] == 'openai/gpt-5.5' and body['provider']['only'] == ['openai']
            feedback.append(wire['scientific_review_feedback'])
            response = next(author)
            message = {'content': '', 'tool_calls': response.tool_calls}
            finish = 'tool_calls'
            provider = 'OpenAI'
        elif 'precommitment' in wire and 'objective' in wire:
            assert body['model'] == 'google/gemini-3.8-flash'
            assert body['provider']['only'] == ['google-ai-studio'] and 'tools' not in body
            reviewed.append(wire['precommitment']['digest'])
            message = {'content': json.dumps(next(reviewer))}
            finish = 'stop'
            provider = 'Google AI Studio'
        elif fallback:
            return fallback(url, **kwargs)
        else:
            pytest.fail('An unadmitted proposal reached an execution provider')
        return httpx2.Response(200, request=httpx2.Request('POST', url), json={
            'id': f'overnight-{len(feedback)}-{len(reviewed)}', 'provider': provider, 'model': body['model'],
            'choices': [{'finish_reason': finish, 'message': message}],
            'usage': {'prompt_tokens': 300, 'completion_tokens': 60, 'cost': '0.001'},
        })

    monkeypatch.setattr(httpx2, 'post', respond)
    return reviewed, feedback


NEEDS_REVISION = {'decision': 'revise', 'rationale': 'Controls must distinguish missing from measured opportunity.',
                  'findings': [{'severity': 'blocking', 'finding': 'Unequal opportunity is untreated.',
                                'action': 'Make unknown or zero control opportunity inconclusive.'}]}
APPROVED = {'decision': 'approved', 'rationale': 'The revised stopping rule prevents an opportunity bias.',
            'findings': [{'severity': 'advisory', 'finding': 'Two sentences are redundant.', 'action': ''}]}
FIRST = plan_call(round_id=ROUND_ID, stopping_rule='Compare the pooled opportunity.', judge_calls=12, run_seconds=1800)
REVISED = plan_call(round_id=ROUND_ID, stopping_rule=STOP_RULE, judge_calls=12, run_seconds=1800,
                    graph_checkpoint_attempts=4)


@pytest.mark.parametrize('interruption', ('publication', 'uncertain_review'))
def test_single_owner_grant_revises_admits_and_executes(tmp_path, execute, monkeypatch, interruption):
    root = tmp_path / 'overnight'
    frozen = _authorize(execute, root)
    args = json.loads(REVISED.tool_calls[0]['function']['arguments'])
    authored = RoundPlan.model_validate(args).model_dump(mode='json')
    events, _, corrected = _substitute_execution(monkeypatch, authored)
    reviewed, feedback = _checkpoint_transport(monkeypatch, [FIRST, REVISED], [NEEDS_REVISION, APPROVED], httpx2.post)
    interrupted = []

    if interruption == 'uncertain_review':
        persist = agent.put_record

        def fail(path, value):
            if path.name == 'response.json' and path.parent.parent.name == 'reviews' and not interrupted:
                interrupted.append(path)
                raise BlockingIOError('Review transport returned before custody publication')
            return persist(path, value)

        monkeypatch.setattr(agent, 'put_record', fail)
    else:
        persist = study.put_record

        def fail(path, value):
            if path.name == 'baseline-run.json' and not interrupted:
                interrupted.append(path)
                raise BlockingIOError('Evaluation submission is durable before Coordinator binding')
            return persist(path, value)

        monkeypatch.setattr(study, 'put_record', fail)

    status = execute(root, 'run')
    assert status['overnight'] == frozen['digest']
    assert status['phases']['execution']['terminal']['reason'] == 'objective_achieved'
    assert len(interrupted) == 1 and len(reviewed) == len(set(reviewed)) == 2
    assert feedback[0] == {}
    assert feedback[1]['precommitment'] == reviewed[0]
    assert feedback[1]['decision'] == ('unavailable' if interruption == 'uncertain_review' else 'revise')
    assert len(corrected) == 4 and events.count('graph_dispatch') == 12
    before = list(reviewed), list(events)
    replay = execute(root, 'verify')
    assert (reviewed, events) == before
    assert replay['phases']['checkpoint']['status']['budget']['attempts_used'] == 4
    result, = replay['phases']['execution']['rounds'].values()
    assert result['precommitment'] == reviewed[-1]
    assert result['comparison']['right']['operations']['upstream_run_id'] == result['baseline']
    assert read_record(root / 'scientific-approval.json')['precommitment'] == reviewed[-1]
    assert (root / 'checkpoint-delegation.json').is_file() and (root / 'execution-delegation.json').is_file()
    assert execute(root, 'run') == status and (reviewed, events) == before


def test_declined_study_retains_unapproved_proposal_without_execution_grant(tmp_path, execute, monkeypatch):
    root = tmp_path / 'overnight'
    _authorize(execute, root)
    reviewed, feedback = _checkpoint_transport(monkeypatch, [FIRST, DECLINE], [NEEDS_REVISION])
    status = execute(root, 'run')
    assert status['phases']['checkpoint']['terminal']['reason'] == 'no_useful_action'
    assert not (root / 'execution').exists()
    assert len(reviewed) == 1 and feedback[-1]['decision'] == 'revise'
    report = execute(root, 'verify')
    assert report['phases']['checkpoint']['precommitment'] is None
    assert report['best_available_proposal'] == reviewed[0]
    assert len(report['scientific_proposals']) == 1
    assert list(study.study_directory(root / 'checkpoint').glob('turns/*/proposal.json'))


def test_overarching_approval_binds_exact_root_and_cancellation_prevents_delegation(tmp_path, execute):
    root = tmp_path / 'overnight'
    with pytest.raises(SystemExit, match='2'):
        execute(root, 'authorize', '--approve-digest', '0' * 64, '--approval-reference', 'Wrong digest')
    assert not root.exists()
    _authorize(execute, root)
    assert execute(root, 'cancel')['cancelled']
    assert execute(root, 'run')['phases'] == {}


def test_parent_refuses_an_unrelated_child_grant(tmp_path, execute):
    from private_client_graph.research.coordinator.authority import authorize_study, preview_study

    root = tmp_path / 'overnight'
    _authorize(execute, root)
    parent = overnight.preview(root)
    ordinary = preview_study(parent.checkpoint)
    authorize_study(root / 'checkpoint', ordinary.spec, approved_digest=ordinary.digest,
                    approval_reference='An unrelated, ordinary fixture grant')
    with pytest.raises(SystemExit, match='2'):
        execute(root, 'run')
    assert not (root / 'execution').exists()


def test_parent_cancellation_stops_admitted_evaluation_before_dispatch(tmp_path, execute, monkeypatch):
    from private_client_graph.research.benchmark_v5.storage import put_record

    root = tmp_path / 'overnight'
    _authorize(execute, root)
    authored = RoundPlan.model_validate(json.loads(REVISED.tool_calls[0]['function']['arguments'])).model_dump(mode='json')
    events, _, _ = _substitute_execution(monkeypatch, authored)
    reviewed, _ = _checkpoint_transport(monkeypatch, [REVISED], [APPROVED], httpx2.post)
    persist = study.put_record

    def cancel_during_publication(path, value):
        persist(path, value)
        if path.name == 'baseline-run.json':
            put_record(root / 'cancel.json', {'reason': 'owner_cancelled'})

    monkeypatch.setattr(study, 'put_record', cancel_during_publication)
    report = execute(root, 'run')
    assert report['cancelled']
    assert report['phases']['execution']['terminal']['reason'] == 'owner_cancelled'
    assert len(reviewed) == 1 and 'graph_dispatch' not in events
    checkpoint = execute(root, 'verify')['phases']['checkpoint']['precommitment']
    assert checkpoint['digest'] == reviewed[0]


def test_launcher_retries_across_progress_and_releases_a_persistent_pause(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    plan = overnight.preview(tmp_path / 'overnight')
    actions = []
    progressing = True

    def drive(args):
        actions.append(args.action)
        return {
            'terminal': {} if not progressing or len(actions) < 8 else {'reason': 'objective_achieved'},
            'budget': {'attempts_used': len(actions) if progressing else 0},
            'round_progress': {},
            'workflow': {'phase': 'settlement', 'operations': [],
                         'dispatch_deadline': (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                         'operator_interrupts': [{'reason': 'transient_local_io'}]},
        }

    monkeypatch.setattr(cli, '_dispatch', drive)
    monkeypatch.setattr(overnight, 'sleep', lambda _: None)
    assert overnight._run_child(plan, 'execution', tmp_path / 'env')['terminal']['reason'] == 'objective_achieved'
    assert actions == ['run'] + ['resume'] * 7
    actions.clear()
    progressing = False
    assert not overnight._run_child(plan, 'execution', tmp_path / 'env')['terminal']
    assert actions == ['run'] + ['resume'] * plan.recovery_retries_without_progress


def test_checkpoint_waits_for_both_provider_credentials(tmp_path, execute, monkeypatch):
    root = tmp_path / 'overnight'
    _authorize(execute, root)
    monkeypatch.setattr(cli, '_provider_keys', lambda _: ('router-only', ''))
    with pytest.raises(SystemExit, match='2'):
        execute(root, 'run')
    assert not (root / 'checkpoint').exists()
