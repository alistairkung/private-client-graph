import pytest

from private_client_graph.rsi.contracts import Change, CodingResources, ImplementationRequest
from private_client_graph.rsi.scope import native_edit_permissions, scope_problems


def test_development_test_changes_preserve_independent_test_surfaces(tmp_path):
    request = ImplementationRequest(parent='1' * 40, intervention='Change extraction evidence attachment.',
                                    acceptance=('Preserve the public prediction contract.',),
                                    resources=CodingResources(seconds=120, substituted_calls=0),
                                    coding_profile='native-v1', coding_request_limit=12, application_test_edits=True)
    permitted = (
        Change(path='private_client_graph/extraction/semantic.py', status='modified'),
        Change(path='tests/test_extraction.py', status='modified'),
        Change(path='tests/development/test_evidence.py', status='added'),
        Change(path='tests/test_candidate.py', status='deleted'),
    )
    protected = (
        Change(path='tests/test_domain_contract.py', status='deleted'),
        Change(path='tests/test_graph.py', status='modified'),
        Change(path='tests/fixtures/canonical-state.json', status='modified'),
        Change(path='tests/development/conftest.py', status='added'),
        Change(path='private_client_graph/research/coordinator/rsi_acceptance.py', status='modified'),
    )

    assert not scope_problems(tmp_path, request, '2' * 40, permitted)
    assert scope_problems(tmp_path, request, '2' * 40, permitted + protected) == [
        f'Outside permitted application scope: {change.path}' for change in protected
    ]
    permissions = native_edit_permissions(request)
    assert 'tests/*' not in permissions
    assert permissions['tests/test_extraction.py'] == 'allow'
    assert permissions['tests/development/test_*.py'] == 'allow'

    with pytest.raises(ValueError, match='ordinary native-v1 implementation'):
        ImplementationRequest.model_validate({**request.model_dump(), 'coding_profile': 'progress-v2'})
