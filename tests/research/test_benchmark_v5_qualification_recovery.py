"""Scripted recovery from documentary inputs and responses retained at 23536582."""
import json
from pathlib import Path

import pytest

from private_client_graph.research.benchmark_v5.artifact_tools import ArtifactTools, RejectedAction, SearchSources
from private_client_graph.research.benchmark_v5.case import continue_case, preflight_case, submit_case, verify_case
from private_client_graph.research.benchmark_v5.contracts import preferred_qualification
from private_client_graph.research.benchmark_v5.providers import ProviderResponse, construction_route
from private_client_graph.research.benchmark_v5.reviewer import ReviewerResponse, canonicalize_review

from test_benchmark_v5_case import request
from test_benchmark_v5_reflection_execution import DocumentaryFixture, accept, calls, function

_FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures/v5_retained_qualification_recovery.json'


def retained():
    return json.loads(_FIXTURE.read_text())


def test_retained_invalid_reviewer_gets_short_handles_for_exact_same_source_selection():
    from private_client_graph.research.benchmark_v5.artifact_tools import SelectQuotations

    fixture = retained()
    sources = {row['id']: row['text'] for row in fixture['sources']}
    tools = ArtifactTools('review', ReviewerResponse, sources, True)
    reply = ProviderResponse.model_validate(fixture['invalid_reviews']['r4'])
    issue, _ = tools.assess(reply)
    choices = tools.citation_choices(reply.output, issue)
    assert len(choices) == 2
    assert all(row['source_id'] == 'S2' and len(row['citation']) <= 16 for row in choices)
    assert all(row['passages'] for row in choices)
    edits = [{'citation': row['citation'], 'passage_id': row['passages'][0]['passage_id']} for row in choices]
    action = SelectQuotations.model_validate({'tool': 'select_quotations', 'edits': edits})
    outcome = tools.apply(action, reply.output, issue)
    assert tools.assess(ProviderResponse(output=outcome.draft))[0] is None
    assert outcome.draft['relationships'][2]['source'] == reply.output['relationships'][2]['source']
    foreign = tools.apply(SearchSources(tool='search_sources', query='THIS TRUST DEED'), reply.output, issue)
    foreign_id = foreign.details['matches'][0]['match']['passage_id']
    with pytest.raises(RejectedAction, match='cannot change a known Source ID'):
        tools.apply(action.model_copy(update={'edits': [
            action.edits[0].model_copy(update={'passage_id': foreign_id})]}), reply.output, issue)
    with pytest.raises(RejectedAction, match='frozen Source text'):
        tools.apply(action.model_copy(update={'edits': [
            action.edits[0].model_copy(update={'passage_id': action.edits[0].passage_id + '0'})]}), reply.output, issue)
    with pytest.raises(RejectedAction, match='Unknown or stale citation'):
        tools.apply(action.model_copy(update={'edits': [action.edits[0].model_copy(update={'citation': 'c0-stale'})]}),
                    reply.output, issue)


def test_documentary_casing_recovers_retained_eleven_to_seven_vote_rows():
    from private_client_graph.models.source import Source
    from private_client_graph.research.benchmark_v5.qualification import majority_edges, votes
    from private_client_graph.research.benchmark_v5.vote_comparison import documentary_vote_reviews

    data = retained()
    sources = tuple(Source.model_validate(row) for row in data['sources'])
    reviews = {seat: canonicalize_review(ReviewerResponse.model_validate(row), source_ids=[s.id for s in sources])
               for seat, row in data['reviews'].items()}
    assert len(votes(reviews)) == 11
    projected = documentary_vote_reviews(reviews, sources)
    assert len(votes(projected)) == 7
    assert all(row.counts['support'] == 3 for row in votes(projected))
    assert len(votes(reviews)) == 11
    assert majority_edges(projected, 3, {'r1': 'one', 'r3': 'one', 'r5': 'one'}) == set()
    assert len(majority_edges(projected, 3, {'r1': 'one', 'r3': 'two', 'r5': 'one'})) == 7
    assert data['historical_result']['disposition'] == 'diagnostic_only'

    ambiguous = sources[0].model_copy(update={'text': sources[0].text + '\nA second person called Arthur Pembroke.'})
    assert len(votes(documentary_vote_reviews(reviews, (ambiguous, *sources[1:])))) == 10
    born_first = sources[0].model_copy(update={'text': sources[0].text + '\nARTHUR PEMBROKE born 1950-01-01.'})
    born_second = sources[1].model_copy(update={'text': sources[1].text + '\nArthur Pembroke born 1970-01-01.'})
    assert len(votes(documentary_vote_reviews(reviews, (born_first, born_second, sources[2])))) == 10
    uncited = {seat: review.model_copy(update={'relationships': [
        item.model_copy(update={'routes': []}) for item in review.relationships]}) for seat, review in reviews.items()}
    assert len(votes(documentary_vote_reviews(uncited, sources))) == 11
    # Both names still occur in independent roles and exact quotations, but the
    # date no longer ties the later account to the earlier operative deed.
    changed_origin = sources[0].model_copy(update={'text': sources[0].text.replace('of June 2005', 'of July 2005', 1)})
    assert len(votes(documentary_vote_reviews(reviews, (changed_origin, *sources[1:])))) == 10

    dissent = reviews['r3'].relationships[0].model_copy(update={'position': 'reject'})
    conflicted = {**reviews, 'r3': reviews['r3'].model_copy(update={
        'relationships': [dissent, *reviews['r3'].relationships[1:]]})}
    rows = {row.edge: row.counts for row in votes(documentary_vote_reviews(conflicted, sources))}
    assert rows[('Arthur Pembroke', 'settlor_of', 'Pembroke Family Trust')] == {
        'support': 2, 'reject': 1, 'uncertain': 0, 'omitted': 0}
    within_seat = {**reviews, 'r3': reviews['r3'].model_copy(update={
        'relationships': [*reviews['r3'].relationships, dissent.model_copy(update={'source': 'Arthur Pembroke'})]})}
    held = votes(documentary_vote_reviews(within_seat, sources))
    assert any(row.edge[0] == 'ARTHUR PEMBROKE' for row in held)
    assert all(sum(row.counts.values()) == 3 for row in held)


def test_pending_finding_survives_retained_repair_rejection_and_inspection(tmp_path):
    fixture = retained()
    profile = preferred_qualification().model_copy(update={'designer': construction_route('deepseek-v4-pro'),
                                                          'max_sources': 3})
    plan = preflight_case(request(brief=None, qualification=profile, coordination={'reflection': {
        'execution': {'max_inspections': 3}, 'findings': 'pcg-v5-reflection-findings-v1',
        'draft_turns': 4, 'draft_repairs': 1}}, limits={
        'attempts': 80, 'max_usd': 30, 'repairs': 0, 'native_construction': True,
        'total_input_tokens': 5_000_000, 'total_output_tokens': 2_000_000,
    }))
    identity = submit_case(tmp_path, plan, request_key='retained-repair')
    replies = iter(fixture['reflections'][:3])
    observed = []

    def reflect(packet):
        observed.append(packet.payload)
        if len(observed) <= 3:
            return ProviderResponse.model_validate(next(replies))
        finding, = packet.payload['outstanding_findings']
        return calls(function('disposition_findings', rationale='Defer to the independent documentary review.',
                              accept=True, dispositions=[{'finding_id': finding['id'], 'status': 'deferred',
                                                          'reason': 'No subsequent repair turn.', 'basis': []}]))

    class RetainedDraft(DocumentaryFixture):
        def __call__(self, packet):
            if packet.stage == 'design':
                return ProviderResponse(output=fixture['design'])
            if packet.stage == 'author':
                source = next(s for s, brief in zip(fixture['sources'], fixture['design']['sources'], strict=True)
                              if packet.payload['participant'] == brief['participant'])
                return ProviderResponse(output={k: source[k] for k in ('title', 'text')})
            return super().__call__(packet)

    provider = RetainedDraft(reflect)
    result = continue_case(tmp_path, identity, provider)
    assert observed[2]['feedback']['errors'][0]['code'] == 'repair_rejected'
    assert observed[3]['feedback']['status'] == 'observed'
    assert observed[3]['outstanding_findings'][0]['finding']['source_id'] == 'S3'
    last_reflection = [packet for packet in provider.packets if packet.stage == 'reflect'][-1]
    assert 'repair_draft' not in [tool['function']['name'] for tool in last_reflection.tools]
    assert verify_case(tmp_path, identity) == result


def recovery_case(tmp_path, *, findings=False):
    profile = preferred_qualification().model_copy(update={
        'designer': construction_route('deepseek-v4-pro'), 'max_sources': 3,
        'citation_selection': 'pcg-v5-citation-selection-v1',
        'vote_comparison': 'pcg-v5-documentary-casing-v1',
    })
    reflection = {'execution': {'max_inspections': 3}, 'draft_turns': 4, 'draft_repairs': 1}
    if findings:
        reflection['findings'] = 'pcg-v5-reflection-findings-v1'
    plan = preflight_case(request(brief=None, qualification=profile, coordination={'reflection': reflection},
                                  terminal_diagnostics='pcg-v5-terminal-diagnostics-v1', limits={
                                      'attempts': 80, 'max_usd': 30, 'repairs': 0,
                                      'native_construction': True, 'parallelism': 1,
                                      'total_input_tokens': 5_000_000, 'total_output_tokens': 2_000_000,
                                      'tool_execution': {'stages': ['review'], 'model_turns': 4, 'tool_actions': 4},
                                  }))
    return plan, submit_case(tmp_path, plan, request_key='targeted-qualification')


class RetainedPanel(DocumentaryFixture):
    def __init__(self, *, recover, approve_parent=True):
        super().__init__(lambda packet: accept())
        self.retained = retained()
        self.seats = iter(('r1', 'r2', 'r3', 'r4', 'r5'))
        self.seat = None
        self.correction = 0
        self.recover = recover
        self.approve_parent = approve_parent
        self.propositions = None

    def __call__(self, packet):
        if packet.stage == 'design':
            return ProviderResponse(output=self.retained['design'])
        if packet.stage == 'author':
            source = next(s for s, brief in zip(self.retained['sources'], self.retained['design']['sources'], strict=True)
                          if packet.payload['participant'] == brief['participant'])
            return ProviderResponse(output={k: source[k] for k in ('title', 'text')})
        if packet.stage == 'review' and 'task' not in packet.payload:
            assert set(packet.payload) == {'sources', 'cutoff', 'ontology'}
            self.seat, self.correction = next(self.seats), 0
            if self.seat in self.retained['invalid_reviews']:
                return ProviderResponse.model_validate(self.retained['invalid_reviews'][self.seat])
            return ProviderResponse(output=self.retained['reviews'][self.seat])
        if packet.stage == 'review':
            self.correction += 1
            if not self.recover or self.correction <= (1 if self.seat == 'r2' else 2):
                return ProviderResponse.model_validate(self.retained['review_corrections'][f'{self.seat}-{self.correction}'])
            choices = packet.payload['task']['citation_choices']
            assert len(choices) == (14 if self.seat == 'r2' else 2)
            if self.seat == 'r4':
                assert packet.payload['task']['feedback']['status'] == 'rejected'
            assert all(row['passages'] for row in choices)
            return ProviderResponse(output={
                'reflection': 'Scripted exact-span selections for the retained reviewer draft.',
                'action': {'tool': 'select_quotations', 'edits': [
                    {'citation': row['citation'], 'passage_id': row['passages'][0]['passage_id']} for row in choices]}})
        if packet.stage == 'adjudicate':
            self.propositions = packet.payload['propositions']
            citation = {'source_id': 'S1', 'quote': 'the children of the Settlor, namely Beatrice Pembroke'}
            rulings = []
            for source, predicate, target in (item['edge'] for item in self.propositions):
                supported = self.approve_parent and (
                    source, predicate, target) == ('Arthur Pembroke', 'parent_of', 'Beatrice Pembroke')
                rulings.append({'source': source, 'predicate': predicate, 'target': target,
                                'decision': 'supported' if supported else 'not_established',
                                'reason': 'Scripted independent adjudication.',
                                'support': [citation] if supported else [],
                                'alternatives': [{'members': [citation], 'contributions': ['Identifies the child.']}]
                                if supported else [],
                                'single_source_check': 'found' if supported else 'incomplete'})
            return ProviderResponse(output={'rulings': rulings, 'inspected_sources': ['S1']})
        if packet.stage == 'triage':
            return ProviderResponse(output={'dispositions': [
                {'issue_id': issue['id'], 'decision': 'immaterial', 'reason': 'Scripted test disposition.'}
                for issue in packet.payload['issues']], 'reason': 'Scripted dispositions.'})
        if packet.stage == 'coordinate' and (not self.recover or not self.approve_parent):
            return calls(function('stop', rationale='The panel could not complete its contract.'))
        return super().__call__(packet)


@pytest.mark.parametrize('recover', [False, True])
def test_retained_panel_runs_through_real_qualification_and_replay(tmp_path, recover):
    _, identity = recovery_case(tmp_path, findings=not recover)
    provider = RetainedPanel(recover=recover)
    if not recover:
        seen = []
        def defer_reflection(packet):
            seen.append(packet)
            if len(seen) == 1:
                arguments = json.loads(provider.retained['reflections'][1]['tool_calls'][0]['function']['arguments'])
                return calls(function('record_finding', rationale='Retain the dated-brief discrepancy.',
                                      findings=arguments['findings']))
            finding, = packet.payload['outstanding_findings']
            return calls(function('disposition_findings', rationale='Freeze the historical draft for this test.',
                                  accept=True, dispositions=[{'finding_id': finding['id'], 'status': 'deferred',
                                                              'reason': 'Preserve this diagnostic trajectory.',
                                                              'basis': []}]))
        provider.reflection = defer_reflection
    result = continue_case(tmp_path, identity, provider)
    assert verify_case(tmp_path, identity) == result
    if recover:
        assert result.disposition == 'admitted'
        assert result.admission.reference.graph_edges == (('Arthur Pembroke', 'parent_of', 'Beatrice Pembroke'),)
        assert len(provider.propositions) == 7
        assert any(opinion.source == 'ARTHUR PEMBROKE'
                   for opinion in result.admission.reference.reviews['r3'].relationships)
    else:
        assert result.disposition == 'diagnostic_only'
        assert 'budget exhausted' in result.reason
        assert provider.propositions is None
        assert {row.category for row in result.diagnostics} == {'documentary_defect', 'reviewer_execution', 'adjudication_unavailable'}
        assert {row.seat for row in result.diagnostics if row.category == 'reviewer_execution'} == {'r2', 'r4'}


def test_targeted_repair_runs_only_affected_author_then_observes_and_resolves(tmp_path):
    _, identity = recovery_case(tmp_path, findings=True)
    provider = RetainedPanel(recover=True)
    original = json.loads(retained()['reflections'][1]['tool_calls'][0]['function']['arguments'])
    original['briefs'] = [brief for brief in original['briefs'] if brief['id'] == 'S3']
    calls_seen = []
    updated_line = '20 April 2022'
    reflect = []

    def execute(packet):
        if packet.stage == 'author':
            calls_seen.append(packet.payload['participant'])
            result = provider(packet)
            if packet.payload.get('date') == '2022-04-20':
                return result.model_copy(update={'output': {**result.output, 'text': updated_line + '\n' + result.output['text']}})
            return result
        if packet.stage == 'reflect':
            reflect.append(packet.payload)
            if len(reflect) == 1:
                return calls(function('repair_draft', **original))
            finding, = packet.payload['outstanding_findings']
            assert finding['attempts'][-1]['status'] == 'authorized'
            assert next(s for s in packet.payload['sources'] if s['id'] == 'S3')['text'].startswith(updated_line)
            return calls(function('disposition_findings', rationale='Re-read the dated replacement.',
                                  accept=True, dispositions=[{'finding_id': finding['id'], 'status': 'resolved',
                                      'reason': 'The corrected letter now postdates the statement period.',
                                      'basis': [{'source_id': 'S3', 'quote': updated_line}]}]))
        return provider(packet)

    result = continue_case(tmp_path, identity, execute)
    assert calls_seen[-1] == retained()['design']['sources'][2]['participant']
    assert len(calls_seen) == 4
    assert len(reflect) == 2
    assert result.admission is not None
    assert not any(row.category == 'documentary_defect' for row in result.diagnostics)
    assert verify_case(tmp_path, identity) == result



def test_opt_in_plan_requires_matching_authority_and_reviewer_correction(tmp_path):
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority

    profile = preferred_qualification().model_copy(update={'citation_selection': 'pcg-v5-citation-selection-v1'})
    with pytest.raises(ValueError, match='reviewer correction loop'):
        preflight_case(request(qualification=profile))
    plan, _ = recovery_case(tmp_path)
    prior = preflight_case(plan.request.model_copy(update={'terminal_diagnostics': None}))
    with pytest.raises(ValueError, match='exact plan'):
        submit_case(tmp_path, plan, request_key='wrong-policy-grant',
                    authority=LiveAuthority(plan_digest=prior.digest, task_cap=80, approval_reference='test'))


def test_citation_context_fallback_uses_the_existing_action_contract(tmp_path, monkeypatch):
    from private_client_graph.research.benchmark_v5 import agent_execution

    monkeypatch.setattr(agent_execution, 'input_fits', lambda packet, *_: False)
    _, identity = recovery_case(tmp_path)
    provider = RetainedPanel(recover=False)
    fallback = []

    def execute(packet):
        if packet.stage == 'review' and 'task' in packet.payload:
            fallback.append(packet)
            assert 'citation_choices' not in packet.payload['task']
            assert 'select_quotations' not in json.dumps(packet.output_schema)
            assert 'passage_id' in json.dumps(packet.output_schema)
        return provider(packet)

    outcome = continue_case(tmp_path, identity, execute)
    assert len(fallback) == 8 and outcome.disposition == 'diagnostic_only'
    assert verify_case(tmp_path, identity) == outcome



def test_exact_irrelevant_evidence_does_not_bypass_independent_sufficiency(tmp_path):
    _, identity = recovery_case(tmp_path)
    provider = RetainedPanel(recover=True, approve_parent=False)
    wrong = None

    def execute(packet):
        nonlocal wrong
        if (packet.stage == 'review' and provider.seat == 'r4' and provider.correction == 2
                and 'citation_choices' in packet.payload.get('task', {})):
            provider.correction += 1
            choices = packet.payload['task']['citation_choices']
            source = next(row['text'] for row in provider.retained['sources'] if row['id'] == 'S2')
            tool = ArtifactTools('review', ReviewerResponse, {'S2': source}, True)
            wrong = 'The Trustee has determined'
            hit = tool.apply(SearchSources(tool='search_sources', query=wrong), {}, None).details['matches'][0]
            return ProviderResponse(output={'reflection': 'Script a verbatim but inadequate passage.',
                                            'action': {'tool': 'select_quotations', 'edits': [
                                                {'citation': row['citation'], 'passage_id': hit['match']['passage_id']}
                                                for row in choices]}})
        return provider(packet)

    result = continue_case(tmp_path, identity, execute)
    assert result.panels[0].seats['r4'] == 'valid'
    routes = [route for row in provider.propositions for route in row['proposed_routes']]
    assert any(member['quote'] == wrong for route in routes for member in route)
    assert result.admission is not None and not result.admission.reference.proofs
    assert result.objective_outcome.status == 'incomplete'
    assert verify_case(tmp_path, identity) == result


@pytest.mark.parametrize(('case', 'literals'), [
    ('rowe', ('Helena described Clara Moss (nee Rowe) and Jonas Rowe as her children.',
              'I am the Settlor, and I have paid the sum of £20,000 as the initial settlement sum from my personal resources.')),
    ('reed', ('the school does not record Mr Reed as a parent or legal guardian of either Isla or Leo.',
              'the school does not record Mr Reed as a parent or legal guardian of either Isla or Leo.',
              'he is not, by virtue of his office, a trustee, settlor, or beneficiary of this settlement',
              'he is not a trustee, settlor, beneficiary, parent, or guardian for the purposes of this trust administration file.')),
])
def test_old_offset_declines_have_same_source_handle_recovery(case, literals):
    from private_client_graph.research.benchmark_v5.artifact_tools import SelectQuotations

    earlier = retained()['earlier'][case]
    assert earlier['decline']['status'] == 'declined'
    tools = ArtifactTools('review', ReviewerResponse, {row['id']: row['text'] for row in earlier['sources']}, True)
    response = ProviderResponse.model_validate(earlier['response'])
    issue, _ = tools.assess(response)
    choices = tools.citation_choices(response.output, issue)
    edits = []
    for row, literal in zip(choices, literals, strict=True):
        result = tools.apply(SearchSources(tool='search_sources', query=literal), response.output, issue)
        match, = [m for m in result.details['matches'] if m['source_id'] == row['source_id']]
        edits.append({'citation': row['citation'], 'passage_id': match['match']['passage_id']})
    corrected = tools.apply(SelectQuotations.model_validate({'tool': 'select_quotations', 'edits': edits}),
                            response.output, issue)
    assert tools.assess(ProviderResponse(output=corrected.draft))[0] is None
