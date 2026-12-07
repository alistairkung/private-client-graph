from dataclasses import replace
from pathlib import Path

import pytest

from private_client_graph.research.coordinator.rsi_publication import (
    Campaign, Publication, PublicationPrivacy, with_recovered_measurements,
)
from tools.publish_rsi_research import GitHubPublication, PublicationError, _owner_environment


def record(body='pending'):
    return Publication('owner/private', Path('/sealed/application'), '1'*40, 'research/head', 'research/parent',
                       '3'*40, '2'*40, 'Reviewed treatment', f'<!-- bound -->\n{body}', '<!-- bound -->')


class _Remote(GitHubPublication):
    def __init__(self, candidate='3' * 40, comparator='2' * 40):
        super().__init__({})
        self.candidate = candidate
        self.comparator = comparator
        self.created = 0
        self.updated = 0
        self.pr = None
        self.fail_create_after_write = False

    def _api(self, path, method='GET', payload=None):
        if method == 'GET':
            return [self.pr] if self.pr else []
        if method == 'POST':
            self.created += 1
            self.pr = dict(number=1, html_url='archived draft', state='open', draft=payload['draft'], body=payload['body'],
                           head={'ref': payload['head'], 'sha': self.candidate, 'repo': {'full_name':'owner/private'}},
                           base={'ref': payload['base'], 'sha': self.comparator, 'repo': {'full_name':'owner/private'}})
            if self.fail_create_after_write:
                raise PublicationError('Unavailable after accepting the draft')
            return self.pr
        self.updated += 1
        self.pr['body'] = payload['body']
        return self.pr


@pytest.mark.parametrize(('starting_commit', 'architecture', 'allowed'), [
    ('909906f86fabd65eabf9c6fd9d171240e43b80a1', 'owner-sealed-v1', True),
    ('909906f86fabd65eabf9c6fd9d171240e43b80a1', None, False),
    ('180715d39eaeb54dc436aac6ede8b6bebaa096d4', 'owner-sealed-v1', True),
    ('0' * 40, 'owner-sealed-v1', False),
])
def test_sealed_starter_publication_routes_to_the_private_application_repository(
    tmp_path, monkeypatch, starting_commit, architecture, allowed,
):
    from private_client_graph.research.coordinator import rsi_publication
    from private_client_graph.research.retained_inputs import value_digest

    plan = {'revision': 'trusted', 'spec': {'rsi_study': {
        'baseline': starting_commit, 'starting_architecture': architecture, 'repository': str(tmp_path / 'app'),
        'live': {'campaign': {'root': str(tmp_path)}},
    }}}
    monkeypatch.setattr(rsi_publication, 'read_task', lambda root: {'ledger': str(root)})
    monkeypatch.setattr(rsi_publication, 'read_record', lambda path: {'plan': plan, 'digest': value_digest(plan)})
    if allowed:
        assert Campaign.capture(tmp_path).repository == 'alistairkung/private-client-graph-starter'
    else:
        with pytest.raises(ValueError, match='No private publication repository'):
            Campaign.capture(tmp_path)


def test_retry_recovers_existing_draft_and_updates_evaluation():
    remote = _Remote()
    remote.fail_create_after_write = True
    with pytest.raises(PublicationError, match='Unavailable'):
        remote._pull_request('repos/owner/private', 'owner', record())
    assert remote._pull_request('repos/owner/private', 'owner', record()) == 'archived draft'
    assert remote._pull_request('repos/owner/private', 'owner', record('refuted')) == 'archived draft'
    remote._pull_request('repos/owner/private', 'owner', record('refuted'))
    assert remote.created == remote.updated == 1


def test_rejects_a_different_comparator_and_an_owner_modified_draft():
    remote = _Remote()
    remote._pull_request('repos/owner/private', 'owner', record())
    remote.pr['base']['sha'] = '4'*40
    with pytest.raises(PublicationError, match='sealed draft'):
        remote._pull_request('repos/owner/private', 'owner', record('supported'))
    assert remote.updated == 0


def test_privacy_filter_excludes_case_references_and_secrets():
    privacy = PublicationPrivacy(())
    assert privacy.text('Proof observed for case-v4_a0') == 'Proof observed for [development Case]'
    with pytest.raises(ValueError, match='private owner review'):
        privacy.text('Look at https://example.invalid/private')
    assert 'host-intercepted' in privacy.text('Use https://model.invalid/chat/completions as the host-intercepted label')
    privacy.check('MODEL_URL = "https://api.deepseek.com/chat/completions"')
    for target in ('https://api.deepseek.com/chat/completions?token=secret',
                   'https://api.deepseek.com/chat/completions.example.org',
                   'https://model.invalid/chat/completions#credentials'):
        with pytest.raises(ValueError, match='private owner review'):
            privacy.check(target)
    with pytest.raises(ValueError, match='private owner review'):
        privacy.check('test fixture v4_a0', code=True)


def test_provider_credentials_do_not_enter_owner_git_transport(monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'secret')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'secret')
    monkeypatch.setenv('OPEN_ROUTER_SECRET_KEY', 'secret')
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'secret')
    monkeypatch.setenv('GIT_CONFIG_COUNT', '1')
    monkeypatch.setenv('GH_TOKEN', 'authorized-owner')
    env = _owner_environment()
    assert not {'DEEPSEEK_API_KEY', 'OPENROUTER_API_KEY', 'OPEN_ROUTER_SECRET_KEY',
                'ANTHROPIC_API_KEY', 'GIT_CONFIG_COUNT'} & env.keys()
    assert env['GH_TOKEN'] == 'authorized-owner'


def test_commit_scan_checks_changed_files_and_exact_parent(tmp_path):
    from private_client_graph.rsi.git_store import git

    git(tmp_path, 'init')
    app = tmp_path / 'candidate.py'
    app.write_text('def analyze(): pass\n')
    git(tmp_path, 'add', 'candidate.py')
    git(tmp_path, 'commit', '-qm', 'Baseline')
    parent = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    app.write_text('def analyze(): return []\n')
    git(tmp_path, 'commit', '-qam', 'Admitted treatment')
    candidate = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    PublicationPrivacy(()).commit(tmp_path, parent, candidate)
    with pytest.raises(ValueError, match='different sealed parent'):
        PublicationPrivacy(()).commit(tmp_path, candidate, parent)
    app.write_text("data = 'v4_a0'\n")
    git(tmp_path, 'commit', '-qam', 'Protected fixture')
    protected = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    with pytest.raises(ValueError, match='private owner review'):
        PublicationPrivacy(()).commit(tmp_path, candidate, protected)


def test_unavailable_metrics_have_no_invented_delta():
    from datetime import datetime, timezone
    import json
    from private_client_graph.research.coordinator.rsi_publication import _outcome_text

    # Only the journal paths read by the projection are needed here.
    from types import SimpleNamespace
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        (directory / 'grant.json').write_text(json.dumps({'authorized_at': datetime.now(timezone.utc).isoformat()}))
        (directory / 'terminal.json').touch()
        implementation = {'candidate': '3'*40}
        campaign = SimpleNamespace(journal=directory, wallet=None)
        replay = {'campaign': {'cycles': [], 'incumbent': '1'*40}, 'status': {'terminal': True},
                  'rsi_implementations': {'sealed': {'implementation': implementation, 'settled_usd': '0.10'}}}
        entry = {'lineage': {'parent': '1'*40, 'comparator': '2'*40}, 'implementation': implementation,
                 'result': {'hypothesis_disposition': 'refuted', 'comparison': {
                     'left': {'graph_f1': 0.5}, 'right': {'graph_f1': 0.4},
                     'deltas': {'graph_f1': -0.1}}}}
        body = _outcome_text(campaign, replay, 'experiment', entry, PublicationPrivacy(()))
        assert '| evidence_adjusted_f1 | Unavailable | Unavailable | Withheld |' in body
        assert 'merge-base diff' in body
        assert '**refuted**' in body


def test_terminal_replay_recaptures_a_new_admission(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from tools import publish_rsi_research as tool

    study = tmp_path / 'study'
    study.mkdir()
    a = SimpleNamespace(admissions={'first': {}}, journal=study, attempt_jobs=(),
                        publication_events=lambda: (study / 'terminal.json',))
    b = SimpleNamespace(admissions={'first': {}, 'second': {}}, journal=study, attempt_jobs=(),
                        publication_events=lambda: (study / 'terminal.json', study / 'rounds/second/result.json'))
    captures = iter((a, b, b, b))
    monkeypatch.setattr(tool.Campaign, 'capture', lambda root: next(captures))
    monkeypatch.setattr(tool, 'replay_campaign', lambda campaign, execution: {'status': {'terminal': True}})
    seen = []

    def publications(campaign, replay, observatory):
        seen.append(tuple(campaign.admissions))
        return []

    monkeypatch.setattr(tool, 'publication_reconciliation',
                        lambda campaign, replay, observatory: (publications(campaign, replay, observatory), []))
    monkeypatch.setattr(sys, 'argv', ['publish', str(study), '--execution', str(tmp_path),
                                     '--observatory', 'owner link', '--preview'])
    tool.main()
    assert seen == [('first',), ('first', 'second')]



def test_case_evidence_disclosure_follows_verified_turn_order_without_mtime(tmp_path):
    import json
    from types import SimpleNamespace

    from private_client_graph.research.coordinator.rsi_publication import _used_private_observations
    from private_client_graph.research.coordinator.rsi_campaign_turn import research_turn_path

    campaign = SimpleNamespace(journal=tmp_path, policy={'live': {'campaign': {}}})
    replay = {'campaign': {'selections': [{'turns': 1}, {'turns': 1}, {'turns': 1}]}}
    evidence_reads = [
        {'evidence': 'comparison', 'observation': {'comparator': {'scored_cases': 4}}},
        {'evidence': 'round-first', 'observation': {'comparison': {'left': {'cases': [{'case_id': 'private'}]}}}},
        {'evidence': 'case-private', 'observation': {'missing_edges': []}},
    ]
    for cycle, result in enumerate(evidence_reads):
        turn = research_turn_path(tmp_path, cycle, 0)
        turn.mkdir(parents=True)
        (turn / 'outcome.json').write_text(json.dumps({
            'status': 'accepted', 'tool': 'clarify_team_evidence', 'result': result,
        }))
    assert not _used_private_observations(campaign, replay, 0)
    assert _used_private_observations(campaign, replay, 1)
    (research_turn_path(tmp_path, 1, 0) / 'outcome.json').write_text(json.dumps({'status': 'rejected'}))
    assert _used_private_observations(campaign, replay, 2)


def test_attempt_verification_does_not_require_successful_admission_or_review(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from private_client_graph.research.coordinator import rsi_publication as module
    from private_client_graph.rsi.git_store import git

    app = tmp_path / 'app'
    app.mkdir()
    (app / 'application.py').write_text('value = 1\n')
    git(app, 'init')
    git(app, 'add', 'application.py')
    git(app, 'commit', '-qm', 'Baseline')
    parent = git(app, 'rev-parse', 'HEAD').decode().strip()
    (app / 'application.py').write_text('value = 2\n')
    git(app, 'commit', '-qam', 'RSI implementation attempt 0123456789abcdef0123456789abcdef')
    candidate = git(app, 'rev-parse', 'HEAD').decode().strip()
    tree = git(app, 'rev-parse', f'{candidate}^{{tree}}').decode().strip()

    journal = tmp_path / 'journal'
    directory = journal / 'rounds' / 'round-one'
    directory.mkdir(parents=True)
    plan = {'round_id': 'round-one', 'hypothesis': {'mechanism': 'cause', 'prediction': 'effect'},
            'intervention': {'specification': 'change', 'parent_rationale': 'rationale', 'acceptance': ['criterion']}}
    lineage = {'parent': parent, 'comparator': parent}
    (directory / 'plan.json').write_text(json.dumps({'plan': plan, 'lineage': module.value_digest(lineage)}))
    (directory / 'lineage.json').write_text(json.dumps(lineage))
    (directory / 'initial-review.json').write_text(json.dumps({'verdict': 'unfaithful', 'rationale': 'deviation',
                                                              'discrepancies': ['criterion not met']}))
    monkeypatch.setattr(module, 'read_record', lambda path: json.loads(Path(path).read_text()))
    implementation = {'candidate': candidate, 'parent': parent, 'tree': tree, 'disposition': 'failed',
                       'development_disposition': 'blocked', 'blocker': 'Required interface unavailable',
                       'trusted_tests': [], 'commitment': 'commitment'}
    replay = {'campaign': {'selections': [{'plan': plan}]}, 'rsi_implementations': {
        'rsi-live-implementation-round-one': {'implementation': implementation}},
        'rounds': {'round-one': {'candidate': '4'*40, 'comparison': {'sealed': True}}}}
    campaign = SimpleNamespace(journal=journal, application=app, admissions={})

    round_id, entry = module._verify_attempt(campaign, replay, 'rsi-live-implementation-round-one',
                                             {'rsi-live-implementation-round-one': (0, plan)})
    assert round_id == 'round-one'
    assert entry['implementation']['candidate'] == candidate
    assert entry['review']['verdict'] == 'unfaithful'
    assert entry['result'] == {}
    assert module.PublicationPrivacy(()).commit(app, parent, candidate)
    entry.update(attempt_job='rsi-live-implementation-round-one', plan=plan, lineage=lineage, cycle=0)
    commitment = module._attempt_assessment(entry, module.PublicationPrivacy(()))
    assert 'Required interface unavailable' in commitment
    assert 'unfaithful' in commitment
    assert 'coding settlement: Unavailable' in commitment
    replay['rsi_implementations']['rsi-live-implementation-round-one']['implementation'] = None
    assert module._verify_attempt(campaign, replay, 'rsi-live-implementation-round-one',
                                  {'rsi-live-implementation-round-one': (0, plan)}) == ('round-one', None)


@pytest.mark.parametrize('terminal', [False, True])
def test_reconciliation_tracks_attempts_and_quarantines_only_affected_lineage(tmp_path, monkeypatch, terminal):
    import json
    from private_client_graph.research.coordinator import rsi_publication as module
    from private_client_graph.rsi.git_store import git

    app = tmp_path / 'app'
    journal = tmp_path / 'journal'
    app.mkdir()
    journal.mkdir()
    git(app, 'init')
    tracked = app / 'application.py'
    tracked.write_text('value = 0\n')
    git(app, 'add', 'application.py')
    git(app, 'commit', '-qm', 'Baseline')
    baseline = git(app, 'rev-parse', 'HEAD').decode().strip()
    tree = git(app, 'rev-parse', 'HEAD^{tree}').decode().strip()

    def resolve(parent, contents):
        git(app, 'checkout', '--quiet', '--detach', parent)
        tracked.write_text(contents)
        git(app, 'commit', '-qam', 'RSI implementation attempt 0123456789abcdef0123456789abcdef')
        return {'candidate': git(app, 'rev-parse', 'HEAD').decode().strip(), 'parent': parent,
                'tree': git(app, 'rev-parse', 'HEAD^{tree}').decode().strip(), 'disposition': 'tests_failed'}

    initial = resolve(baseline, 'value = 1\n')
    correction = resolve(baseline, 'value = 2\n')
    protected = resolve(baseline, "value = 'v4_a0'\n")
    descendant = resolve(protected['candidate'], 'value = 4\n')
    disclosure = resolve(baseline, 'value = 5\n')
    selections = []
    attempts = {}
    for round_id, parent, spec, jobs in [
        ('one', baseline, 'Independent development', [('rsi-live-implementation-one', initial),
                                                     ('rsi-live-implementation-repair-one', correction)]),
        ('two', baseline, 'Independent development', [('rsi-live-implementation-two', protected)]),
        ('three', protected['candidate'], 'Independent development', [('rsi-live-implementation-three', descendant)]),
        ('four', baseline, 'Consider development Case v4_a0.', [('rsi-live-implementation-four', disclosure)]),
        ('five', baseline, 'Independent development', [('rsi-live-implementation-five', None)]),
    ]:
        path = journal / 'rounds' / round_id
        path.mkdir(parents=True)
        plan = {'round_id': round_id, 'hypothesis': {'mechanism': 'A cause', 'prediction': 'A prediction'},
                'intervention': {'specification': spec, 'parent_rationale': 'Known owner seal', 'acceptance': []}}
        selections.append({'plan': plan, 'turns': 0})
        lineage = {'parent': parent, 'comparator': baseline}
        (path / 'plan.json').write_text(json.dumps({'plan': plan, 'lineage': module.value_digest(lineage)}))
        (path / 'lineage.json').write_text(json.dumps(lineage))
        attempts.update({job: {'implementation': sealed} for job, sealed in jobs})
    (journal / 'grant.json').write_text(json.dumps({'authorized_at': '2026-01-01T00:00:00+00:00'}))
    (journal / 'rounds' / 'one' / 'result.json').touch()
    if terminal:
        (journal / 'terminal.json').touch()
    selections.append({'state': 'declined', 'turns': 0})
    campaign = Campaign(tmp_path, journal, 'b' * 64, 'c' * 40,
                        {'baseline': baseline, 'baseline_tree': tree, 'fixed_snapshot': 'fixture',
                         'live': {'campaign': {}}}, 'owner/private', app, {}, None, tuple(attempts))
    replay = {'campaign': {'selections': selections, 'cycles': [], 'incumbent': baseline},
              'status': {'terminal': terminal}, 'rsi_implementations': attempts, 'rounds': {
                  'one': {'candidate': correction['candidate'], 'lineage': {'parent': baseline, 'comparator': baseline},
                          'hypothesis_disposition': 'untested',
                          'measurement_classification': 'awaiting_fidelity_review',
                          'comparison': {'left': {'graph_f1': 0.0}, 'right': {'graph_f1': 0.35},
                                         'deltas': {'graph_f1': 0.35}}}}}
    monkeypatch.setattr(module, 'verify_snapshot', lambda *_: object())
    monkeypatch.setattr(module, 'load_cases', lambda *_: [])
    publications, statuses = module.publication_reconciliation(
        campaign, replay, 'https://rsi-observatory-production.up.railway.app/rsi-observatory#live')
    by_attempt = {row.attempt_id: row for row in publications}
    repaired = by_attempt['rsi-live-implementation-repair-one']
    assert 'Awaiting fidelity review' in repaired.body and '0.350000' in repaired.body
    assert 'Independent fidelity review: **pending**' in repaired.body
    assert '| Application inference' in repaired.body and '| Evaluation (research evidence judging)' in repaired.body
    if not terminal:
        remote = _Remote(repaired.candidate, repaired.comparator)
        assert remote._pull_request('repos/owner/private', 'owner', repaired) == 'archived draft'
        result = replay['rounds']['one']
        result.update(measurement_classification='faithful', hypothesis_disposition='supported',
                      fidelity_review={'verdict': 'faithful', 'rationale': 'https://private.invalid/'})
        replay['promotions'] = [{'round_id': 'one', 'to': correction['candidate']}]
        replay['campaign']['cycles'] = [{
            'round': 'one', 'incumbent': correction['candidate'],
            'interpretation': {'decision': 'promote', 'interpretation': 'The result supported the prediction.'},
        }]
        updated, = module.verified_publications(
            campaign, replay, 'https://rsi-observatory-production.up.railway.app/rsi-observatory#live')
        assert updated.head == repaired.head and updated.base == repaired.base
        assert 'Faithful scientific experiment · Promoted architecture' in updated.body
        assert 'Independent fidelity review: **faithful**' in updated.body
        assert 'Details withheld' in updated.body and 'private.invalid' not in updated.body
        assert 'The result supported the prediction.' in updated.body
        assert remote._pull_request('repos/owner/private', 'owner', updated) == 'archived draft'
        assert remote.created == remote.updated == 1
    if terminal:
        first = by_attempt['rsi-live-implementation-one']
        assert first.head != repaired.head and first.comparator == repaired.comparator == baseline
        assert 'Untested attempt' in first.body and '0.350000' not in first.body
        redacted = by_attempt['rsi-live-implementation-four']
        assert redacted.disclosure_digest is None
        assert '[development Case]' in redacted.body and 'v4_a0' not in redacted.body
    else:
        assert set(by_attempt) == {'rsi-live-implementation-repair-one'}
    assert {row['attempt']: row['status'] for row in statuses} == {
        'rsi-live-implementation-one': 'publishable' if terminal else 'pending',
        'rsi-live-implementation-repair-one': 'publishable',
        'rsi-live-implementation-two': 'quarantined',
        'rsi-live-implementation-three': 'quarantined',
        'rsi-live-implementation-four': 'publishable' if terminal else 'pending',
        'rsi-live-implementation-five': 'skipped' if terminal else 'pending',
    }


def test_recovered_projection_updates_exact_draft_without_rewriting_history(tmp_path):
    original = replace(record('Original disposition: **Untested**.'), attempt_id='rsi-live-implementation-one',
                       round_id='one', parent='2' * 40)
    campaign = Campaign(tmp_path, tmp_path, 'source-grant', 'revision', {'fixed_snapshot': 'fixed'},
                        'owner/private', tmp_path, {}, None, (original.attempt_id,))
    comparison = {
        'left': {'graph_f1': 0.0, 'evidence_adjusted_f1': 0.0, 'proof_completion': 0.0},
        'right': {'graph_f1': 0.2, 'evidence_adjusted_f1': None},
        'deltas': {'graph_f1': 0.2},
        'cases': ['DO-NOT-PUBLISH-CASE-CONTENT'],
    }
    measurement = {'job': original.attempt_id, 'candidate': original.candidate,
                   'parent': original.parent, 'comparator': original.comparator, 'round': original.round_id,
                   'measurement_classification': 'exploratory', 'recovered_hypothesis_disposition': 'untested',
                   'fidelity_review': {'verdict': 'unfaithful', 'rationale': 'DO-NOT-PUBLISH-RAW-REVIEW'},
                   'comparison': comparison}
    replay = {'source_grant': campaign.digest, 'snapshot': 'fixed', 'measurements': [measurement]}
    updated, = with_recovered_measurements([original], campaign, replay)
    assert updated.body.startswith(original.body)
    assert '**Exploratory measurement.**' in updated.body
    assert '| graph_f1 | 0.000000 | 0.200000 | +0.200000 |' in updated.body
    assert '| evidence_adjusted_f1 | 0.000000 | Unavailable | Withheld |' in updated.body
    assert 'DO-NOT-PUBLISH' not in updated.body
    assert updated.head == original.head and updated.disclosure_digest == original.disclosure_digest

    with pytest.raises(ValueError, match='published lineage'):
        with_recovered_measurements([original], campaign,
                                    replay | {'measurements': [measurement | {'candidate': '9' * 40}]})


def test_watch_retries_from_durable_evaluation_without_an_admission(tmp_path, monkeypatch, capsys):
    from argparse import Namespace
    from types import SimpleNamespace

    from tools import publish_rsi_research as tool

    evaluation = tmp_path / 'round-result.json'
    evaluation.touch()
    terminal = tmp_path / 'terminal.json'
    remote = _Remote()
    remote.fail_create_after_write = True
    monkeypatch.setattr(remote, 'publish', lambda publication:
                        remote._pull_request('repos/owner/private', 'owner', publication))
    monkeypatch.setattr(tool, 'GitHubPublication', lambda _: remote)
    campaign = SimpleNamespace(attempt_jobs=('implementation',),
                               publication_events=lambda: tuple(p for p in (evaluation, terminal) if p.exists()))
    monkeypatch.setattr(tool.Campaign, 'capture', lambda _: campaign)
    monkeypatch.setattr(tool, 'replay_campaign', lambda *_: {'status': {'terminal': terminal.exists()}})
    monkeypatch.setattr(tool, 'publication_reconciliation', lambda *_: ([record()], []))
    now = 0

    def tick(seconds):
        nonlocal now
        now += seconds
        if now == 16:
            terminal.touch()

    monkeypatch.setattr(tool, 'monotonic', lambda: now)
    monkeypatch.setattr(tool, 'sleep', tick)
    tool._watch(Namespace(preview=False, watch=True, reviewed_disclosures=None, observatory='owner link'),
                tmp_path, tmp_path, None)
    assert now == 16
    assert remote.created == 1 and remote.updated == 0
    assert '"status": "deferred"' in capsys.readouterr().out


def test_disclosure_approval_covers_ancestry_and_does_not_mask_transport_retry(capsys):
    from tools import publish_rsi_research as tool

    parent = replace(record(), disclosure_digest='exact digest', attempt_id='parent')
    child = replace(record(), candidate='4' * 40, head='research/child', attempt_id='child',
                    parent=parent.candidate, ancestry_disclosures=((parent.candidate, 'exact digest'),))
    published = []

    def publish(publication):
        if publication == parent:
            raise PublicationError('network error after creating the parent')
        published.append(publication)
        return 'child draft'

    from types import SimpleNamespace

    publisher = SimpleNamespace(publish=publish)
    assert not tool._publish_batch(publisher, [child], [], {}, {}, {})
    assert 'ancestry disclosure approval' in capsys.readouterr().out
    assert published == []
    assert tool._publish_batch(publisher, [parent, child], [], {parent.candidate: 'exact digest'}, {}, {})
    assert published == [child]


@pytest.mark.parametrize(('private', 'workflows'), [(False, 0), (True, 1)])
def test_destination_policy_blocks_before_ref_transfer(monkeypatch, private, workflows):
    from tools import publish_rsi_research as tool

    remote = GitHubPublication({})
    responses = iter(({'full_name': 'owner/private', 'private': private}, {'total_count': workflows}))
    monkeypatch.setattr(remote, '_api', lambda *_: next(responses))
    monkeypatch.setattr(remote, '_branch', lambda *_: pytest.fail('No GitHub ref should be written'))
    with pytest.raises(tool.PublicationPolicyError):
        remote.publish(record())


def test_workflow_candidate_and_non_ascii_file_paths(tmp_path):
    from private_client_graph.rsi.git_store import git

    git(tmp_path, 'init')
    git(tmp_path, 'commit', '--allow-empty', '-qm', 'Baseline')
    baseline = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    (tmp_path / 'café.py').write_text('def analyze(): return []\n')
    git(tmp_path, 'add', '.')
    git(tmp_path, 'commit', '-qm', 'Candidate')
    candidate = git(tmp_path, 'rev-parse', 'HEAD').decode().strip()
    assert PublicationPrivacy(()).commit(tmp_path, baseline, candidate)

    workflows = tmp_path / '.github/workflows'
    workflows.mkdir(parents=True)
    (workflows / 'candidate.yml').write_text('name: Untrusted workflow\n')
    git(tmp_path, 'add', '.')
    git(tmp_path, 'commit', '-qm', 'Candidate with workflow')
    with pytest.raises(ValueError, match='cannot trigger workflows'):
        PublicationPrivacy(()).commit(tmp_path, candidate, git(tmp_path, 'rev-parse', 'HEAD').decode().strip())


@pytest.mark.parametrize(('batch', 'expected_disclosure'), [
    ({'observations': [
        {'evidence': 'domain-model', 'document': 'docs/domain.md', 'observation': {}},
        {'evidence': 'code-candidate', 'observation': {}},
        {'evidence': 'case-redacted', 'observation': {'missing_edges': ['protected-value']}},
    ]}, True),
    ({'observations': [
        {'evidence': 'domain-model', 'document': 'docs/domain.md', 'observation': {}},
        {'evidence': 'comparison', 'observation': {'comparator': {'scored_cases': 34}}},
    ]}, False),
    ({'observations': [
        {'evidence': 'code-candidate', 'observation': {}},
        {'evidence': 'round-first', 'observation': {'cases': [{'case_id': 'protected-value'}]}},
    ]}, True),
    ({'observations': []}, None),
    ({'observations': [{'evidence': 'code-candidate'}, {}]}, None),
    ({'evidence': 'code-candidate', 'observations': [{'evidence': 'case-redacted'}]}, None),
])
def test_retained_opus_round_one_publication_after_batched_reads(tmp_path, monkeypatch, batch, expected_disclosure):
    from private_client_graph.research.coordinator import rsi_publication as module
    from private_client_graph.research.coordinator.rsi_campaign_turn import research_turn_path
    from private_client_graph.research.benchmark_v5.storage import put_record

    # Retained 7 December fresh-lineage quarantine. Only the native batch shape
    # and aggregate results are reproduced here. Protected observations are replaced.
    baseline, candidate, tree = '1' * 40, '2' * 40, '3' * 40
    job = 'rsi-live-implementation-det_validated_extraction_v1'
    round_id = 'det_validated_extraction_v1'
    turn = research_turn_path(tmp_path, 0, 0)
    put_record(turn / 'outcome.json', {'status': 'accepted', 'tool': 'read_team_evidence', 'result': batch})
    put_record(tmp_path / 'grant.json', {'authorized_at': '2026-12-07T11:23:18+00:00'})
    put_record(tmp_path / 'rounds' / round_id / 'result.json', {})
    campaign = Campaign(tmp_path, tmp_path, 'b' * 64, 'c' * 40,
                        {'baseline': baseline, 'baseline_tree': tree, 'live': {'campaign': {}}},
                        'owner/private', tmp_path, {}, None, (job,))
    treatment = {'graph_f1': 0.905829596412556, 'evidence_adjusted_f1': 0.8484555625766643,
                 'proof_completion': 0.5211267605633803}
    entry = {'cycle': 0, 'attempt_job': job,
             'plan': {'round_id': round_id, 'hypothesis': {'mechanism': 'A mechanism', 'prediction': 'A prediction'},
                      'intervention': {'specification': 'Change application behavior',
                                       'parent_rationale': 'Compare against Starter-v4', 'acceptance': []}},
             'implementation': {'candidate': candidate, 'disposition': 'passed'},
             'lineage': {'parent': baseline, 'comparator': baseline},
             'review': {'verdict': 'unfaithful', 'rationale': 'reviewer-detail'},
             'result': {'measurement_classification': 'exploratory', 'hypothesis_disposition': 'untested',
                        'comparison': {'left': dict.fromkeys(treatment, 0.0), 'right': treatment, 'deltas': treatment}}}
    replay = {'status': {'terminal': None},
              'campaign': {'selections': [{'turns': 1}], 'incumbent': baseline, 'cycles': []}}
    monkeypatch.setattr(module, 'git', lambda _repo, command, *_: tree.encode()
                        if command == 'rev-parse' else b'application.py')

    records, statuses = module._project_attempts(campaign, replay, {job: entry}, PublicationPrivacy(()),
        'https://rsi-observatory-production.up.railway.app/rsi-observatory#live')

    if expected_disclosure is None:
        assert not records
        assert statuses == [{'attempt': job, 'status': 'quarantined',
                             'reason': 'Retained research evidence read has an invalid shape.'}]
        return
    published, = records
    assert published.candidate == candidate and published.comparator == baseline
    assert bool(published.disclosure_digest) is expected_disclosure
    assert statuses[0]['status'] == ('quarantined' if expected_disclosure else 'publishable')
    assert ('reviewer-detail' not in published.body) is expected_disclosure
    assert 'protected-value' not in published.body
    assert '**unfaithful**' in published.body and '**untested**' in published.body
    assert '**Exploratory observation.**' in published.body
    assert '0.905830' in published.body and '0.848456' in published.body
