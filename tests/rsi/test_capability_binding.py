from contextlib import contextmanager
from pathlib import Path
from time import monotonic

import pytest

from private_client_graph.research.retained_inputs import value_digest
from private_client_graph.rsi import capability_binding as binding
from private_client_graph.rsi.execution import Admission, Observation
from private_client_graph.rsi.provisioning.model_assets import model_catalogue
from private_client_graph.rsi.provisioning.vector_service import VectorHit


def _registered(monkeypatch):
    admission = Admission(candidate='1' * 40, parent='2' * 40, tree='3' * 40, image='4' * 64)
    monkeypatch.setattr(binding, 'read_admission', lambda *_: admission)
    return admission


def test_capabilities_require_approved_digest_and_current_admission(tmp_path, monkeypatch):
    admission = _registered(monkeypatch)
    selection = binding.CapabilitySelection(model=model_catalogue()[0], vector_service='exact-vector-v1')
    exact = binding.prepare_capabilities(tmp_path, tmp_path, admission.candidate, selection)

    with pytest.raises(ValueError, match='approved binding'):
        binding.execute_bound_case(tmp_path, tmp_path, exact, '0' * 64, [], 'fixture', monotonic() + 1)

    monkeypatch.setattr(binding, 'read_admission',
                        lambda *_: admission.model_copy(update={'image': '5' * 64}))
    with pytest.raises(ValueError, match='retained admission'):
        binding.execute_bound_case(tmp_path, tmp_path, exact, exact.digest, [], 'fixture', monotonic() + 1)


def test_local_search_is_case_bound_and_closed(tmp_path, monkeypatch):
    admission = _registered(monkeypatch)
    selection = binding.CapabilitySelection(vector_service='exact-vector-v1')
    exact = binding.prepare_capabilities(tmp_path, tmp_path, admission.candidate, selection)
    opened = []
    closed = []
    payload = {'vector': [1] + [0] * 383, 'top_k': 1}

    class Service:
        identity = exact.vector_identity

        def search(self, vector, top_k, *, case_deadline):
            assert case_deadline >= monotonic()
            assert top_k == 1 and vector[0] == 1
            return (VectorHit(id='synthetic-east', cosine=1.0),)

    @contextmanager
    def service(socket):
        assert socket == Path('/owner/docker.sock')
        opened.append(True)
        try:
            yield Service()
        finally:
            closed.append(True)

    def execute(repository, admitted, sources, model, cap, deadline, provider, *, model_assets, vector_search):
        assert admitted == admission and cap == 0 and model_assets is None
        assert vector_search(payload) == [{'id': 'synthetic-east', 'cosine': 1.0}]
        with pytest.raises(ValueError, match='bounded case protocol'):
            vector_search({**payload, 'endpoint': 'https://example.invalid'})
        return Observation(sources_sha256=value_digest([]), outcome='validation_failure', exchanges=())

    monkeypatch.setattr(binding, 'open_synthetic_vector_service', service)
    monkeypatch.setattr(binding, 'execute', execute)
    result = binding.execute_bound_case(tmp_path, tmp_path, exact, exact.digest, [], 'fixture', monotonic() + 1,
                                        docker_socket=Path('/owner/docker.sock'))
    assert opened == closed == [True]
    assert result.binding_sha256 == exact.digest
    assert result.service_opened
    assert [attempt.disposition for attempt in result.searches] == ['completed', 'declined']
    assert result.searches[0].request_sha256 == value_digest(payload)
    assert result.observation.paid_calls == 0
