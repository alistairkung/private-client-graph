"""Progress projection for the decision-only Coordinator checkpoint."""

from private_client_graph.research.coordinator.rsi_decision_progress import decision_window


def evidence(section='case', reference='v4_c0'):
    return {'status': 'accepted', 'tool': 'inspect_continuation',
            'arguments': {'section': section, 'reference': reference}}


def test_closure_protects_three_calls_even_when_each_read_is_new():
    inherited = [evidence('round', 'round2')]
    outcomes = [evidence(reference=f'v4_{i}') for i in range(5)]

    assert decision_window(inherited, outcomes[:2], 8).mode == 'explore'
    focused = decision_window(inherited, outcomes[:3], 8)
    assert focused.mode == 'decide'
    assert 'inspect_continuation' in focused.tools
    assert 'inspect_document' not in focused.tools
    assert 'inspect_continuation' not in decision_window(inherited, outcomes[:4], 8).tools
    closing = decision_window(inherited, outcomes, 8)
    assert closing.mode == 'close'
    assert set(closing.tools) == {'commit_round', 'select_retained_intervention', 'finish'}


def test_repeat_and_rejection_trigger_focus_without_crediting_new_evidence():
    remembered = evidence('round', 'round2')
    outcomes = [{'status': 'rejected'}, remembered | {'status': 'retained_observation'}]
    focused = decision_window([remembered], outcomes, 8)
    assert focused.mode == 'decide'
    assert focused.progress.drift == 2
    assert focused.progress.observations == 1


def test_full_study_reservation_can_force_earlier_close():
    window = decision_window([], [], 8, completion_only=True)
    assert window.mode == 'close'
    assert set(window.tools) == {'commit_round', 'select_retained_intervention', 'finish'}



def test_document_credit_uses_delivered_text_and_ignores_empty_or_repeated_excerpts():
    def page(line, excerpt):
        return {'status': 'accepted', 'tool': 'inspect_document',
                'arguments': {'candidate': 'baseline', 'path': 'app.py', 'line': line},
                'result': {'excerpt': excerpt}}

    history = [page(1, 'old page'), page(6, 'old page'), page(60, 'new page'), page(9000, '')]
    assert decision_window([], history, 8).progress.observations == 2
    assert decision_window([], history, 8).progress.drift == 1


def test_checkpoint_packet_distinguishes_inherited_and_current_evidence_and_retains_open_questions():
    from types import SimpleNamespace

    acquired = {'turn': 0, 'tool': 'inspect_continuation', 'arguments': {'reference': 'v4_a0'},
                'observation': {'case': 'v4_a0'}}
    note = {'remaining_gaps': ['Check whether lost graph edges cluster by documentary family.']}
    notebook = SimpleNamespace(reads={'case': acquired}, entries={0: acquired, 1: {'research_note': note}})
    inherited = [{'turn': 10, 'observation': {'case': 'v4_c0'}}]
    context = decision_window([], [], 8).context(inherited, notebook)
    assert context['acquired_evidence'] == inherited
    assert context['checkpoint_evidence'] == [acquired]
    assert context['open_questions'] == note['remaining_gaps']
    assert context['protected_completion_attempts'] == 3
