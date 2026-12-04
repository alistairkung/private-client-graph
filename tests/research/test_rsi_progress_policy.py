"""Regression coverage for fixed DeepSeek research progress and tool correction."""

from private_client_graph.research.coordinator.notebook import FixedProgress, Notebook
from private_client_graph.research.benchmark_v5.storage import put_record


def _diagnosis(case_id='case-one'):
    return {'status': 'accepted', 'tool': 'diagnose_development', 'arguments': {'case_id': case_id},
            'result': {'status': 'analyzed', 'run_id': 'baseline', 'case_id': case_id}}


def test_fixed_research_focuses_after_invalid_replies_but_credits_new_diagnosis():
    progress = FixedProgress()
    for _ in range(6):
        progress.record({'status': 'rejected'}, advanced=False)
    assert progress.focus and not progress.closing
    progress.record(_diagnosis(), advanced=False)
    assert progress.context() == {'turns_since_experimental_advance': 7, 'unproductive_turns': 0,
        'consecutive_corrections': 0, 'new_empirical_observations': 1, 'remaining_turns_before_progress_closure': 21}
    progress.record(_diagnosis(), advanced=False)
    progress.record(_diagnosis('other-case'), advanced=False)
    assert progress.observations == 2 and progress.drift == 0
    assert not progress.focus


def test_distinct_diagnoses_cannot_extend_the_hard_interval_and_formal_progress_resets_it():
    progress = FixedProgress()
    for index in range(27):
        progress.record(_diagnosis(f'case-{index}'), advanced=False)
    assert progress.focus and not progress.closing and progress.observations == 27
    progress.record(_diagnosis('case-28'), advanced=False)
    assert progress.closing
    progress.record({'status': 'accepted', 'tool': 'commit_round'}, advanced=True)
    assert not progress.focus and not progress.closing and progress.observations == 0
    progress.record(_diagnosis('case-28'), advanced=False)
    assert progress.observations == 0 and progress.drift == 1


def test_notebook_distinguishes_replayed_reads_and_incomplete_evaluation_from_advances(tmp_path):
    outcomes = [
        _diagnosis(),
        {'status': 'retained_observation', 'tool': 'diagnose_development'},
        {'status': 'accepted', 'tool': 'evaluate', 'arguments': {'round_id': 'first'},
         'result': {'state': 'pending'}},
        {'status': 'accepted', 'tool': 'evaluate', 'arguments': {'round_id': 'first'},
         'result': {'hypothesis_disposition': 'refuted'}},
        {'status': 'accepted', 'tool': 'inspect_document', 'arguments': {'path': 'README.md'},
         'result': {'excerpt': 'Application requirements.'}},
    ]
    for index, outcome in enumerate(outcomes):
        put_record(tmp_path / 'turns' / f'{index:06d}' / 'outcome.json', outcome)
    assert Notebook(tmp_path).fixed_progress.context() == {
        'turns_since_experimental_advance': 1, 'unproductive_turns': 1, 'consecutive_corrections': 0,
        'new_empirical_observations': 0, 'remaining_turns_before_progress_closure': 27,
    }
