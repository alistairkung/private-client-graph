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
