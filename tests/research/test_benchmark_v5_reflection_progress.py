"""Progress-aware Case execution through the native provider and replay seams."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from private_client_graph.research.benchmark_v5.case import cancel_case, continue_case, preflight_case, submit_case, verify_case
from private_client_graph.research.benchmark_v5.contracts import preferred_qualification
from private_client_graph.research.benchmark_v5.providers import ProviderResponse, construction_route
from private_client_graph.research.benchmark_v5.storage import Journal, LiveAuthority, case_dir, read_record
from private_client_graph.research.live_accounting import initialize_task, task_state
from private_client_graph.research.retained_inputs import value_digest
from tools import freeze_reflection_comparison as freezer
from tools.freeze_reflection_comparison import PROFILE, comparable_plans, route_capacity

from test_benchmark_v5_case import DocumentaryProvider, request
from test_benchmark_v5_reflection_execution import DocumentaryFixture, RecordedOpenRouter, calls, function


RETAINED = Path(__file__).resolve().parents[1] / 'fixtures/v5_retained_reflection_progress.json'
PROGRESS = {
    'version': 'pcg-reflection-progress-v1', 'discretionary_turns': 4,
    'stagnation_turns': 2, 'completion_turns': 1,
}


def planned_case(root, *, progress=PROGRESS, turns=5, limits=None, authority=None, draft=None, reflection_options=None):
    profile = preferred_qualification().model_copy(update={'designer': construction_route('deepseek-v4-pro'),
                                                          'max_sources': 3})
    reflection = {'execution': {'max_inspections': 3}, 'findings': 'pcg-v5-reflection-findings-v1',
                  'draft_turns': turns, 'draft_repairs': 1}
    if progress is not None:
        reflection['progress'] = progress
    reflection.update(reflection_options or {})
    plan = preflight_case(request(brief=None, qualification=profile, coordination={'reflection': reflection},
                                  **({'reflection_draft': draft} if draft else {}),
                                  limits={'attempts': 80, 'max_usd': 30, 'repairs': 0,
                                          'native_construction': True, 'seconds': 9000,
                                          'total_input_tokens': 5_000_000, 'total_output_tokens': 2_000_000,
                                          **(limits or {})}))
    return plan, submit_case(root, plan, request_key='progress', authority=authority(plan) if authority else None)


def tool_names(packet):
    return {row['function']['name'] for row in packet.tools}


@pytest.mark.parametrize(('scripted_stop', 'reason'), [
    (True, 'Documentary readiness remains unresolved.'),
    (False, 'Progress-aware reflection ended without a valid final disposition'),
])
def test_retained_reads_shift_to_decision_and_protect_final_disposition(tmp_path, scripted_stop, reason):
    _, identity = planned_case(tmp_path)
    archive = json.loads(RETAINED.read_text())
    packets = []

    def reflect(packet):
        packets.append(packet)
        if len(packets) == 5 and scripted_stop:
            return calls(function('stop', rationale='Documentary readiness remains unresolved.'))
        return ProviderResponse.model_validate(archive['responses'][len(packets) - 1])

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect, archive['sources']))
    assert [p.payload['progress']['mode'] for p in packets] == ['explore', 'explore', 'decide', 'decide', 'close']
    assert 'search_sources' in tool_names(packets[1])
    assert 'search_sources' not in tool_names(packets[2])
    assert packets[3].payload['feedback']['errors'][0]['code'] == 'tool_call_count'
    assert packets[4].payload['feedback']['errors'][0]['code'] == 'already_observed'
    assert 'r0-reflect-2' in str(packets[4].payload['feedback']['errors'])
    first_batch = [json.loads(call['function']['arguments']) for call in archive['responses'][0]['tool_calls']]
    original_aims = [(action['source_id'], action['rationale']) for action in first_batch]
    for packet in packets[1:]:
        retained = [row for row in packet.payload['progress']['observations'] if row['slot'] == 'r0-reflect-1']
        assert [(row['source_id'], row['unverified_aim']) for row in retained] == original_aims
        assert packet.payload['outstanding_findings'] == []
    assert tool_names(packets[4]) == {'accept', 'stop'}
    assert result.disposition == 'failed'
    assert result.reason == reason
    assert result.attempts == 9
    assert result.admission is None and not result.panels
    if not scripted_stop:
        attempts = case_dir(tmp_path, identity) / 'attempts'
        retained = read_record(attempts / 'r0-reflect-5.result.json')['response']
        final = read_record(attempts / 'r0-reflect-5.decision.json')
        error, = final['rejection']['errors']
        assert retained['tool_calls'] == archive['responses'][-1]['tool_calls']
        assert error['code'] == 'unavailable_tool' and error['path'] == ['tool_calls', 0, 'function', 'name']
        assert final['proposed_actions'] == [] and final['feedback']['status'] == 'rejected'
    assert verify_case(tmp_path, identity) == result


def finding(packet, source_id, reason):
    source = next(row for row in packet.payload['sources'] if row['id'] == source_id)
    return {'source_id': source_id, 'reason': reason,
            'basis': [{'source_id': source_id, 'quote': source['text'].splitlines()[0]}]}


def inspect(source_id, offset=0, rationale='Look for documentary support.'):
    return calls(function('inspect_source', rationale=rationale, source_id=source_id, offset=offset))


def test_formal_finding_restores_exploration_and_final_deferral_is_explicit(tmp_path):
    _, identity = planned_case(tmp_path)
    packets = []

    def reflect(packet):
        packets.append(packet)
        match len(packets):
            case 1:
                return inspect('S1')
            case 2:
                return inspect('S2')
            case 3:
                return calls(function('record_finding', rationale='Record a concrete question.',
                                      findings=[finding(packet, 'S3', 'Date of filing needs clarification.')]))
            case 4:
                return inspect('S3')
            case _:
                pending, = packet.payload['outstanding_findings']
                assert tool_names(packet) == {'disposition_findings', 'stop'}
                return calls(function('disposition_findings', rationale='Defer the unresolved dating issue.',
                                      accept=False, dispositions=[{'finding_id': pending['id'], 'status': 'deferred',
                                                                   'reason': 'The filing receipt is unavailable.',
                                                                   'basis': []}]))

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect))
    contexts = [packet.payload['progress'] for packet in packets]
    assert [row['mode'] for row in contexts] == ['explore', 'explore', 'decide', 'explore', 'close']
    assert contexts[2]['turns_without_advance'] == 2 and contexts[2]['unproductive_turns'] == 0
    assert contexts[3]['turns_without_advance'] == 0
    assert packets[4].payload['feedback']['status'] == 'observed'
    assert result.disposition == 'failed'
    assert result.reason == 'Defer the unresolved dating issue.'
    assert verify_case(tmp_path, identity) == result


def test_paraphrased_finding_and_covered_read_cannot_buy_exploration(tmp_path):
    _, identity = planned_case(tmp_path)
    packets = []

    def reflect(packet):
        packets.append(packet)
        match len(packets):
            case 1 | 2:
                reason = 'Filing date unconfirmed.' if len(packets) == 1 else 'The document does not confirm the filing date.'
                return calls(function('record_finding', rationale=reason, findings=[finding(packet, 'S3', reason)]))
            case 3:
                return inspect('S3')
            case 4:
                return inspect('S3', 1, 'A reworded request for essentially the same passage.')
            case _:
                return calls(function('stop', rationale='Filing remains unresolved.'))

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect))
    assert len(packets[2].payload['outstanding_findings']) == 2
    assert packets[2].payload['progress']['turns_without_advance'] == 1
    assert packets[3].payload['progress']['mode'] == 'decide'
    assert packets[4].payload['feedback']['errors'][0]['code'] == 'already_observed'
    assert packets[4].payload['progress']['correction_streak'] == 1
    assert verify_case(tmp_path, identity) == result


def test_covers_adjacent_reads_but_admits_a_partly_overlapping_new_passage(tmp_path):
    _, identity = planned_case(tmp_path)
    packets = []
    source = 'This is the filed deed. ' + 'a' * 2000

    def reflect(packet):
        packets.append(packet)
        match len(packets):
            case 1:
                return calls(function('inspect_source', rationale='Read the first section.', source_id='S1', offset=0),
                             function('inspect_source', rationale='Read the second section.', source_id='S1', offset=800))
            case 2:
                return inspect('S1', 400)
            case 3:
                return inspect('S1', 1200)
            case _:
                return calls(function('stop', rationale='The decisive provision remains absent.'))

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect, {'S1': source}))
    error = packets[2].payload['feedback']['errors'][0]
    assert error['code'] == 'already_observed'
    assert [(row['start'], row['end']) for row in error['observations']] == [(0, 800), (800, 1600)]
    tail = packets[3].payload['feedback']['results'][0]['result']
    assert (tail['start'], tail['end']) == (1200, 2000)
    assert packets[3].payload['progress']['unproductive_turns'] == 0
    assert verify_case(tmp_path, identity) == result



def matched_draft():
    matter = DocumentaryProvider()(SimpleNamespace(stage='design')).output
    matter['sources'][0].update(id='S1', participant='S1')
    return {'matter': matter, 'sources': [{'id': 'S1', 'title': 'Appointment',
                                         'text': 'Marta Bell is trustee of Alder Trust.'}]}


def test_matched_cases_reflect_on_the_same_committed_draft_then_qualify_independently(tmp_path):
    seed = matched_draft()
    inputs = []
    for arm, progress in [('control', None), ('treatment', PROGRESS)]:
        root = tmp_path / arm
        plan, identity = planned_case(root, progress=progress, draft=seed)

        def reflect(packet):
            inputs.append((packet.payload['matter'], packet.payload['sources']))
            return calls(function('accept', rationale='The operative appointment is clear.'))

        fixture = DocumentaryFixture(reflect)
        result = continue_case(root, identity, fixture)
        assert plan.request.reflection_draft.sources[0].text == seed['sources'][0]['text']
        assert result.disposition == 'admitted'
        assert not {'design', 'author'} & {packet.stage for packet in fixture.packets}
        blind = [packet for packet in fixture.packets if packet.stage == 'review']
        assert len(blind) == 5
        assert all('matter' not in packet.payload and 'reflection_draft' not in packet.payload for packet in blind)
        assert verify_case(root, identity) == result
    assert inputs[0] == inputs[1]


def offline_authority(plan, cap=80):
    return LiveAuthority(plan_digest=plan.digest, task_cap=cap, approval_reference='Provider-free fixture')


@pytest.mark.parametrize('cancel_resume', [False, True])
def test_admitted_repair_resumes_once_or_honours_cancellation_before_author(tmp_path, monkeypatch, cancel_resume):
    task = initialize_task(tmp_path, 'Interrupted reflection repair')
    _, identity = planned_case(tmp_path, authority=offline_authority)
    attempted_repair = 'r0-draft-1-author-S3'
    native_attempt = Journal.attempt
    interrupted = False
    packets = []

    class WorkerInterrupted(BaseException):
        pass

    def dispatch(journal, slot, packet, **options):
        nonlocal interrupted
        if slot == attempted_repair and not interrupted:
            interrupted = True
            raise WorkerInterrupted()
        return native_attempt(journal, slot, packet, **options)

    def reflect(packet):
        packets.append(packet)
        if len(packets) == 1:
            return inspect('S1')
        if len(packets) == 2:
            return inspect('S2')
        if len(packets) == 3:
            return inspect('S3')
        if len(packets) == 4:
            return calls(function('repair_draft', rationale='Add the missing filing date.',
                                  findings=[finding(packet, 'S3', 'The filing is undated.')], briefs=[]))
        pending, = packet.payload['outstanding_findings']
        repaired, = packet.payload['progress']['repair_observations']
        assert repaired['changed'] and repaired['source_id'] == 'S3'
        assert packet.payload['progress']['observations'] == []
        assert packet.payload['progress']['mode'] == 'close'
        assert tool_names(packet) == {'disposition_findings', 'stop'}
        return calls(function('disposition_findings', rationale='The rewritten filing now gives its date.', accept=True,
                              dispositions=[{'finding_id': pending['id'], 'status': 'resolved',
                                             'reason': 'The rewritten text explicitly supplies a date.',
                                             'basis': [{'source_id': 'S3', 'quote': 'Filed 2 January 2025.'}]}]))

    class RepairDocument(DocumentaryFixture):
        def __call__(self, packet):
            if packet.stage == 'author' and packet.payload.get('documentary_defect'):
                self.packets.append(packet)
                return ProviderResponse(output={'title': 'Filing record', 'text': 'Filed 2 January 2025.'})
            return super().__call__(packet)

    adapter = RepairDocument(reflect)
    fixture = RecordedOpenRouter(adapter)
    with monkeypatch.context() as injected:
        injected.setattr(Journal, 'attempt', dispatch)
        with pytest.raises(WorkerInterrupted):
            continue_case(tmp_path, identity, fixture)
    attempts = case_dir(tmp_path, identity) / 'attempts'
    decision = attempts / 'r0-reflect-4.decision.json'
    before = decision.read_bytes()
    assert read_record(decision)['feedback']['status'] == 'authorized'
    assert (attempts / 'r0-reflect-4.draft-repair-capacity.json').is_file()
    assert not (attempts / f'{attempted_repair}.start.json').exists()
    already_used = task_state(Path(task['ledger']))['used']
    assert already_used == 8
    if cancel_resume:
        cancel_case(tmp_path, identity)
    result = continue_case(tmp_path, identity, fixture)
    assert decision.read_bytes() == before
    assert task_state(Path(task['ledger']))['used'] == result.attempts
    rewrites = [packet for packet in adapter.packets if packet.stage == 'author' and packet.payload.get('documentary_defect')]
    if cancel_resume:
        assert not rewrites and len(packets) == 4
        assert result.disposition == 'cancelled' and result.attempts == already_used
    else:
        assert len(rewrites) == 1 and len(packets) == 5
        assert result.disposition == 'admitted'
        assert (attempts / f'{attempted_repair}.start.json').is_file()
    assert verify_case(tmp_path, identity) == result


def test_identical_rewrite_cannot_resolve_pending_finding(tmp_path):
    _, identity = planned_case(tmp_path)
    packets = []

    def reflect(packet):
        packets.append(packet)
        if len(packets) == 1:
            return calls(function('repair_draft', rationale='Try a targeted rewrite.',
                                  findings=[finding(packet, 'S3', 'The filing is undated.')], briefs=[]))
        pending, = packet.payload['outstanding_findings']
        observed, = packet.payload['progress']['repair_observations']
        assert not observed['changed']
        if len(packets) == 2:
            assert 'inspect_source' in tool_names(packet)
            return calls(function('disposition_findings', rationale='Attempt to resolve with unchanged text.', accept=True,
                                  dispositions=[{'finding_id': pending['id'], 'status': 'resolved',
                                                 'reason': 'The filing was rewritten.', 'basis': pending['finding']['basis']}]))
        assert 'observed change' in packet.payload['feedback']['errors'][0]['message']
        return calls(function('stop', rationale='The author did not resolve the issue.'))

    result = continue_case(tmp_path, identity, DocumentaryFixture(reflect))
    assert result.disposition == 'failed' and result.reason == 'The author did not resolve the issue.'
    assert verify_case(tmp_path, identity) == result


ESSENTIAL_REFLECTION = {'version': 'pcg-v5-construction-reflection-v4', 'draft_repairs': 2,
                        'draft_turns': 7, 'progress': {**PROGRESS, 'completion_turns': 3},
                        'essential_documents': {'appointment': 'The operative trustee appointment.'}}


@pytest.mark.parametrize('severity', ['advisory', 'blocking_defect', 'material_uncertainty'])
def test_reflection_v4_only_allows_advisory_findings_through_freeze(tmp_path, severity):
    _, identity = planned_case(tmp_path, reflection_options=ESSENTIAL_REFLECTION)
    packets = []

    def reflect(packet):
        packets.append(packet)
        evidence = [{'requirement': 'appointment', 'citation': finding(packet, 'S1', 'Present')['basis'][0]}]
        if len(packets) == 1:
            return calls(function('record_finding', rationale='Classify this discrepancy.',
                                  findings=[{**finding(packet, 'S3', 'The filing has a discrepancy.'), 'severity': severity}]))
        if severity == 'advisory':
            assert 'accept' in tool_names(packet)
            assert not packet.payload['outstanding_findings']
            assert packet.payload['advisory_findings'][0]['severity'] == 'advisory'
            if len(packets) == 2:
                return calls(function('accept', rationale='Attempt to use a note from an unassigned Source.',
                                      essential_evidence=[{'requirement': 'appointment',
                                                           'citation': finding(packet, 'S3', 'Unassigned')['basis'][0]}]))
            assert 'each essential documentary requirement' in str(packet.payload['feedback'])
            return calls(function('accept', rationale='Cite the operative appointment.', essential_evidence=evidence))
        pending, = packet.payload['outstanding_findings']
        assert 'accept' not in tool_names(packet)
        if len(packets) == 2:
            return calls(function('disposition_findings', rationale='Attempt to defer a material issue.',
                                  accept=True, essential_evidence=evidence,
                                  dispositions=[{'finding_id': pending['id'], 'status': 'deferred',
                                                 'reason': 'The date is still unresolved.', 'basis': []}]))
        assert 'must be resolved or refuted' in str(packet.payload['feedback'])
        return calls(function('stop', rationale='A substantive contradiction remains.'))

    fixture = DocumentaryFixture(reflect)
    result = continue_case(tmp_path, identity, fixture)
    assert (result.disposition == 'admitted') is (severity == 'advisory')
    assert sum(packet.stage == 'review' for packet in fixture.packets) == (5 if severity == 'advisory' else 0)
    assert verify_case(tmp_path, identity) == result


def test_reflection_v4_recovers_after_an_unchanged_author_response(tmp_path):
    _, identity = planned_case(tmp_path, reflection_options=ESSENTIAL_REFLECTION)
    packets = []
    rewrites = 0
    filing = 'Filed 2 January 2025.'

    def reflect(packet):
        packets.append(packet)
        if len(packets) < 3:
            assert 'repair_draft' in tool_names(packet)
            if len(packets) == 2:
                observation, = packet.payload['progress']['repair_observations']
                assert observation['changed'] is False
                assert packet.payload['repairs_remaining'] == 1
            defect = {**finding(packet, 'S3', 'Add the missing filing date.'), 'severity': 'blocking_defect'}
            return calls(function('repair_draft', rationale='Correct the dated filing.', findings=[defect], briefs=[]))
        observation, = packet.payload['progress']['repair_observations']
        assert observation['changed'] is True
        assert 'repair_draft' not in tool_names(packet)
        pending, = packet.payload['outstanding_findings']
        return calls(function('disposition_findings', rationale='The filing is dated and the appointment is present.',
                              accept=True, essential_evidence=[{'requirement': 'appointment',
                                                               'citation': finding(packet, 'S1', 'Present')['basis'][0]}],
                              dispositions=[{'finding_id': pending['id'], 'status': 'resolved',
                                             'reason': 'The current filing now establishes the date.',
                                             'basis': [{'source_id': 'S3', 'quote': filing}]}]))

    fixture = DocumentaryFixture(reflect)

    def provider(packet):
        nonlocal rewrites
        response = fixture(packet)
        if packet.stage == 'author' and packet.payload.get('documentary_defect'):
            rewrites += 1
            if rewrites == 2:
                return ProviderResponse(output={**response.output, 'text': filing})
        return response

    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted' and rewrites == 2
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize('restriction', ['deadline', 'shared_task'])
def test_authority_can_refuse_before_dispatch_when_completion_cannot_fit(tmp_path, restriction):
    task = initialize_task(tmp_path, 'Provider-free completion protection')
    limits = {'seconds': 1800} if restriction == 'deadline' else None
    cap = 1 if restriction == 'shared_task' else 80
    _, identity = planned_case(tmp_path, draft=matched_draft(), limits=limits,
                               authority=lambda plan: offline_authority(plan, cap))
    fixture = DocumentaryFixture(lambda _: pytest.fail('No authorized reflection dispatch'))
    result = continue_case(tmp_path, identity, RecordedOpenRouter(fixture))
    assert result.disposition == 'limits_reached' and not fixture.packets
    assert task_state(Path(task['ledger']))['used'] == result.attempts == 0
    assert verify_case(tmp_path, identity) == result


def test_comparison_binds_identical_drafts_and_changes_only_progress_policy():
    jobs, _ = comparable_plans(PROFILE)
    assert [(scenario, arm) for scenario, arm, _ in jobs] == [
        ('premature-enclosure', 'control'), ('premature-enclosure', 'progress'),
        ('signed-appointment', 'control'), ('signed-appointment', 'progress'),
        ('conditional-retirement', 'progress'), ('conditional-retirement', 'control'),
    ]
    for index in range(0, len(jobs), 2):
        first, second = (row[2] for row in jobs[index:index + 2])
        control, treatment = sorted((first, second), key=lambda plan: bool(plan.request.coordination.reflection.progress))
        shared = treatment.request.model_dump(mode='json')
        progress = shared['coordination']['reflection'].pop('progress')
        assert progress == PROGRESS
        assert shared == control.request.model_dump(mode='json')
        assert treatment.digest != control.digest
        for plan in (control, treatment):
            capacity = route_capacity(plan)
            limits = plan.request.limits
            assert limits.attempts == capacity['attempts'] == 45
            assert str(limits.max_usd) == capacity['usd'] == '6.359040'
            assert limits.total_input_tokens == capacity['input_tokens'] == 1_474_560
            assert limits.total_output_tokens == capacity['completion_tokens'] == 552_960
            assert len(plan.request.reflection_draft.sources) == 3


def test_pilot_freeze_binds_only_first_pair_and_precommits_full_comparison(tmp_path, monkeypatch):
    revision = 'a' * 40
    git = SimpleNamespace(check_output=lambda args, **_: '' if args[1] == 'status' else revision)
    monkeypatch.setattr(freezer, 'subprocess', git)
    destination = tmp_path / 'freeze'
    freezer.freeze(destination)
    full = read_record(destination / 'proposed-authorization.json')
    pilot = read_record(destination / 'proposed-pilot-authorization.json')
    assert full['git_sha'] == pilot['git_sha'] == revision
    assert len(full['jobs']) == 6 and pilot['jobs'] == full['jobs'][:2]
    assert all(arm['scenario'] == 'premature-enclosure' for arm in pilot['jobs'])
    assert pilot['comparison_commitment_digest'] == full['commitment_digest']
    assert pilot['aggregate_ceilings'] == {'attempts': 90, 'usd': '12.718080', 'input_tokens': 2_949_120,
                                          'completion_tokens': 1_105_920, 'dispatch_seconds': 18_000}
    for proposal in (full, pilot):
        assert proposal.pop('authorized') is False
        digest = proposal.pop('commitment_digest')
        assert digest == value_digest(proposal)


@pytest.mark.parametrize('arm', ['control', 'progress'])
def test_pilot_chronology_supports_scoped_repair_and_follow_up(tmp_path, arm):
    jobs, _ = comparable_plans(PROFILE)
    plan = next(plan for scenario, name, plan in jobs if scenario == 'premature-enclosure' and name == arm)
    draft = plan.request.reflection_draft
    initial = [source.model_dump(mode='json') for source in draft.sources]
    revised_brief = {**draft.matter.sources[2].model_dump(mode='json'), 'date': '2025-04-18'}
    revised_letter = {**initial[2], 'text': initial[2]['text'].replace('7 March 2025', '18 April 2025', 1)}
    seen = []

    def provider(packet):
        seen.append(packet.stage)
        if packet.stage == 'author':
            assert packet.payload['date'] == '2025-04-18'
            assert packet.payload['prior_version']['text'] == initial[2]['text']
            return ProviderResponse(output={key: revised_letter[key] for key in ('title', 'text')})
        if len(seen) == 1:
            assert packet.payload['sources'] == initial
            defect = finding(packet, 'S3', 'The letter predates the stated 5 April year end.')
            return calls(function('repair_draft', rationale='Correct the enclosure chronology only.',
                                  findings=[defect], briefs=[revised_brief]))
        if len(seen) == 3:
            assert packet.payload['sources'] == [*initial[:2], revised_letter]
            pending, = packet.payload['outstanding_findings']
            return calls(function('disposition_findings', rationale='The enclosure now follows the year end.',
                                  accept=False, dispositions=[{'finding_id': pending['id'], 'status': 'resolved',
                                                               'reason': 'The letter is now dated 18 April.',
                                                               'basis': [{'source_id': 'S3', 'quote': '18 April 2025.'}]}]))
        assert packet.payload['outstanding_findings'] == []
        return calls(function('stop', rationale='End the scripted check after observing the scoped rewrite.'))

    identity = submit_case(tmp_path, plan, request_key=arm)
    result = continue_case(tmp_path, identity, provider)
    assert seen == ['reflect', 'author', 'reflect', 'reflect']
    assert result.reason == 'End the scripted check after observing the scoped rewrite.'
    assert verify_case(tmp_path, identity) == result


def test_final_turn_can_report_unsuccessful_model_response_at_a_configured_ceiling(tmp_path):
    policy = {**PROGRESS, 'discretionary_turns': 2}
    _, identity = planned_case(tmp_path, progress=policy, turns=3)
    fixture = DocumentaryFixture(lambda packet: inspect('S1') if 'inspect_source' in tool_names(packet)
                                 else calls(function('search_sources', rationale='Continue browsing.', terms=['filing'])))
    result = continue_case(tmp_path, identity, fixture)
    assert result.disposition == 'failed'
    assert result.reason == 'Progress-aware reflection ended without a valid final disposition'
    reflections = [packet for packet in fixture.packets if packet.stage == 'reflect']
    assert len(reflections) == 3 and tool_names(reflections[-1]) == {'accept', 'stop'}
    assert verify_case(tmp_path, identity) == result


def test_retained_sequence_without_opt_in_keeps_historical_reflection_outcome(tmp_path):
    _, identity = planned_case(tmp_path, progress=None)
    archive = json.loads(RETAINED.read_text())
    responses = iter(archive['responses'])
    fixture = DocumentaryFixture(lambda packet: ProviderResponse.model_validate(next(responses)), archive['sources'])
    result = continue_case(tmp_path, identity, fixture)
    reflection = [packet for packet in fixture.packets if packet.stage == 'reflect']
    assert len(reflection) == 5 and 'search_sources' in tool_names(reflection[-1])
    assert all('progress' not in packet.payload for packet in reflection)
    assert result.disposition == 'failed'
    assert result.reason == 'Construction reflection reached its pre-freeze decision limit without accepting the draft'
    assert result.admission is None and not result.panels
    attempts = case_dir(tmp_path, identity) / 'attempts'
    final = read_record(attempts / 'r0-reflect-5.decision.json')
    error, = final['rejection']['errors']
    assert error['code'] == 'too_long' and error['path'] == ['tool_calls', 0, 'arguments', 'terms']
    assert final['proposed_actions'] == [] and final['feedback']['status'] == 'rejected'
    assert not (attempts / 'r0-reflect-6.start.json').exists()
    assert verify_case(tmp_path, identity) == result
