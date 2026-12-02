from concurrent.futures import ThreadPoolExecutor

import pytest

from private_client_graph.research.benchmark_v5.case import (
    continue_case, preflight_case, submit_case, verify_case,
)
from private_client_graph.research.benchmark_v5.contracts import CaseRequest
from private_client_graph.research.benchmark_v5.providers import ProviderResponse


def request(brief="PRIVATE COMMISSION", **fields):
    return CaseRequest.model_validate({"documentary_brief": brief, **fields})


class DocumentaryProvider:
    def __call__(self, packet):
        if packet.stage != "design":
            assert "PRIVATE COMMISSION" not in str(packet.payload)
        if packet.stage == "design":
            output = {"cutoff": "2025-03-01", "setting": "family trust review", "contribution": "dated appointment",
                      "sources": [{"id": "deed", "participant": "Trustees", "date": "2025-01-01",
                                   "purpose": "record appointment", "known_facts": ["appointment"]}]}
        elif packet.stage == "author":
            output = {"title": "Appointment", "text": "Marta Bell is trustee of Alder Trust."}
        else:
            citation = {"source_id": "deed", "quote": "Marta Bell is trustee of Alder Trust."}
            proposition = {"source": "Marta Bell", "predicate": "trustee_of", "target": "Alder Trust"}
            if packet.stage == "review":
                output = {"relationships": [{**proposition, "position": "support", "confidence": "high",
                          "timing": "current", "reason": "appointment", "routes": [{"complete": True,
                                                                                 "members": [citation]}]}],
                          "unresolved": [], "contradictions": []}
            else:
                output = {"rulings": [{**proposition, "decision": "supported", "reason": "operative deed",
                         "support": [citation], "alternatives": [{"members": [citation],
                         "contributions": ["operative appointment"]}], "single_source_check": "found"}],
                         "inspected_sources": ["deed"], "limitations": []}
        return ProviderResponse(output=output)


def test_standalone_case_admits_even_when_caller_criterion_is_unmet(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request(criteria=[{"unit": "multi_source_targets", "minimum": 1}]))
    identity = submit_case(tmp_path, plan, request_key="commission-a")
    result = continue_case(tmp_path, identity, DocumentaryProvider())

    assert result.disposition == "admitted"
    assert result.criteria[0].actual == 0
    assert result.criteria[0].met is False
    assert len(result.admission.reference.proofs) == 1
    assert verify_case(tmp_path, identity) == result


def test_submission_is_idempotent_and_distinct_cases_can_overlap(tmp_path):
    tmp_path.chmod(0o700)
    plan = preflight_case(request())
    first = submit_case(tmp_path, plan, request_key="one")
    assert submit_case(tmp_path, plan, request_key="one") == first
    with pytest.raises(ValueError, match="request key"):
        submit_case(tmp_path, preflight_case(request("different")), request_key="one")
    second = submit_case(tmp_path, plan, request_key="two")
    with ThreadPoolExecutor(2) as service:
        results = list(service.map(lambda key: continue_case(tmp_path, key, DocumentaryProvider()), (first, second)))
    assert results[0].case_id != results[1].case_id
    assert sorted(result.disposition for result in results) == ["admitted", "rejected"]


def test_cancelled_case_replays_without_dispatching(tmp_path):
    from private_client_graph.research.benchmark_v5.case import cancel_case
    tmp_path.chmod(0o700)
    identity = submit_case(tmp_path, preflight_case(request()), request_key='cancel')
    cancel_case(tmp_path, identity)
    result = continue_case(tmp_path, identity, lambda _: pytest.fail('Cancelled cases cannot dispatch'))
    assert result.disposition == 'cancelled'
    assert result.attempts == 0
    assert verify_case(tmp_path, identity) == result


def test_incomplete_panel_is_an_operational_failure(tmp_path):
    tmp_path.chmod(0o700)

    def provider(packet):
        if packet.stage == 'review' and packet.route.family == 'blocked':
            raise TimeoutError
        return DocumentaryProvider()(packet)

    from private_client_graph.research.benchmark_v5.contracts import ModelRoute, Qualification, ReviewerSeat
    profile = Qualification(seats=(ReviewerSeat(id='blocked', route=ModelRoute(family='blocked')),
                                   *(ReviewerSeat(id=f'valid{i}') for i in range(4))))
    identity = submit_case(tmp_path, preflight_case(request(qualification=profile)), request_key='incomplete')
    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'failed'
    assert result.admission is None
    assert result.reason == 'TimeoutError'
    assert result.panels[0].seats['blocked'] == 'failed'
    assert result.panels[0].votes[0].counts == {'support': 4, 'reject': 0, 'uncertain': 0, 'omitted': 0}
    assert verify_case(tmp_path, identity) == result


def test_authorized_case_spends_shared_ledger_slots_only_once(tmp_path):
    from private_client_graph.research.benchmark_v5.providers import OpenRouter
    from private_client_graph.research.benchmark_v5.storage import LiveAuthority
    from private_client_graph.research.live_accounting import initialize_task, task_state
    from pathlib import Path

    class FakeOpenRouter(OpenRouter):
        def __init__(self):
            self.calls = 0

        def __call__(self, packet):
            self.calls += 1
            return DocumentaryProvider()(packet)

    tmp_path.chmod(0o700)
    task = initialize_task(tmp_path, 'no-network ledger fixture')
    plan = preflight_case(request())
    provider = FakeOpenRouter()
    unauthorized = submit_case(tmp_path, plan, request_key='recorded-only')
    with pytest.raises(ValueError, match='Authorized live'):
        continue_case(tmp_path, unauthorized, provider)
    assert provider.calls == 0
    identity = submit_case(tmp_path, plan, request_key='authorized',
                           authority=LiveAuthority(plan_digest=plan.digest, task_cap=25, approval_reference='fixture'))
    result = continue_case(tmp_path, identity, provider)
    assert result.disposition == 'admitted'
    assert provider.calls == task_state(Path(task['ledger']))['used'] == result.attempts == 8
    assert continue_case(tmp_path, identity, provider) == result
    assert verify_case(tmp_path, identity) == result
    assert provider.calls == 8
