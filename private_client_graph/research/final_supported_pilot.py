"""Verify the eight authored fixtures and freeze requests for later approval.

This command only reads retained Runs and writes a proposed plan. It neither
authorizes attempts nor dispatches requests.
"""
import argparse
import json
import subprocess
from dataclasses import asdict, dataclass
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from private_client_graph.extraction.final_supported_relationships import (
    FINAL_SUPPORTED_PROMPT, FinalSupportedResponse, RelationshipTriple,
    build_final_supported_graph, raised_relationships, relationship_key,
)
from private_client_graph.extraction.parallel_discovery import WorkerRole
from private_client_graph.extraction.reasoned_reconciliation import ReconciliationPacket

from .artifacts import Bundle, checksum, code_snapshot, dependency_versions, write_json_once
from .benchmark_v4 import load_workload
from .benchmark_v4_discovery_origin import DiscoveryOrigin
from .benchmark_v4_run import evaluate_retained_run
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .live_accounting import plan_digest, retained_run_attempts
from .plan import Pricing
from .provider import ModelSettings, _unique_json_object
from .retained_inputs import value_digest

CONTRACT = 'final-supported-relationships-v1'
BASE_URL = 'https://api.deepseek.com'
PRICING_URL = 'https://api-docs.deepseek.com/quick_start/pricing/'
SETTINGS = ModelSettings()
_CONTEXT_LIMIT = 1_000_000
_MESSAGE_FRAMING_ALLOWANCE = 512

# Compare the same sealed packets reviewed during forensics, in the approved order.
_PANEL = (
    ('64532c135929505ea2689b7e6633483c', 'a42627d7827c3dc9f886721890b790fd7193e92b6074224b8395b1ec480fd99b',
     ('A0', 'D1', 'C2', 'N000')),
    ('fe96bbd662d05f2a8b80251551363f51', 'f41585f25b77f2ef00b063f7a8bd5b5902604e4de46ebb56b647865b6c970e56',
     ('C0', 'DB000', 'T000', 'R001')),
)
_CONDITIONS = tuple(condition for _, _, conditions in _PANEL for condition in conditions)


@dataclass(frozen=True)
class PilotCase:
    condition: str
    packet: ReconciliationPacket
    parent_run_id: str
    parent_plan_sha256: str
    original_run_id: str
    original_plan_sha256: str
    original_attempt_id: str
    original_receipt_sha256: str
    packet_sha256: str
    source_sha256: str
    worker_attempt_ids: dict[WorkerRole, str]
    worker_receipt_sha256: dict[str, str | None]


class RequiredEvidence(BaseModel):
    model_config = ConfigDict(extra='forbid')

    edge: RelationshipTriple
    source_id: str
    quote_reference: str


class FixtureExpectation(BaseModel):
    model_config = ConfigDict(extra='forbid')

    edges: list[RelationshipTriple]
    required_evidence: list[RequiredEvidence]
    forbidden_edges: list[RelationshipTriple] = Field(default_factory=list)
    unresolved_edges: list[RelationshipTriple] = Field(default_factory=list)
    unresolved_evidence: list[RequiredEvidence] = Field(default_factory=list)


class AuthoredFixture(BaseModel):
    model_config = ConfigDict(extra='forbid')

    condition: str
    response: FinalSupportedResponse
    expected: FixtureExpectation


@dataclass(frozen=True)
class FixtureVerification:
    condition: str
    edges: int
    required_evidence: int
    required_unresolved_evidence: int


def load_pilot_cases(root: Path, custody: Path) -> list[PilotCase]:
    workload = load_workload(custody)
    panel: list[PilotCase] = []
    for run_id, digest, conditions in _PANEL:
        bundle = Bundle.open(root / run_id)
        if plan_digest(bundle) != digest:
            raise ValueError('Original reconciliation plan no longer matches the approved frozen Run')
        attempts, reasons = retained_run_attempts(bundle)
        if reasons:
            raise ValueError('Original reconciliation attempt authority is incomplete')
        run = evaluate_retained_run(bundle, workload, attempts=attempts)
        if run.evaluation.summary.state != 'complete' or not isinstance(run.origin, DiscoveryOrigin):
            raise ValueError('The pilot requires completed reconciliation Runs with a verified worker origin')
        indexed = {attempt['attempt_id']: attempt for attempt in attempts}
        panel.extend(_load_case(run.origin, run_id, digest, condition, run.results[condition].sample_id,
                               run.results[condition].attempt_id, indexed)
                     for condition in conditions)
    return panel


def parse_pilot_response(content: str) -> FinalSupportedResponse:
    """Validate original JSON without fixing malformed or duplicate-key responses."""
    return FinalSupportedResponse.model_validate(json.loads(content, object_pairs_hook=_unique_json_object))


def verify_fixture(packet: ReconciliationPacket, response: FinalSupportedResponse,
                   expected: FixtureExpectation) -> tuple[int, int, int]:
    """Check separately authored documentary expectations against the built result."""
    result = build_final_supported_graph(packet, response)
    entities = {item.id: item.name for item in result.state.entities}
    edges = {
        relationship_key(entities[edge.source], edge.type, entities[edge.target]): edge.evidence_ids
        for edge in result.state.relationships
    }
    wanted = {relationship_key(*edge) for edge in expected.edges}
    if edges.keys() & {relationship_key(*edge) for edge in expected.forbidden_edges}:
        raise ValueError('A forbidden relationship was published')
    if edges.keys() != wanted:
        raise ValueError(f'Incorrect documentary edge set. Missing {sorted(wanted - edges.keys())!r}, '
                         f'extra {sorted(edges.keys() - wanted)!r}')
    if set(result.unresolved) != {relationship_key(*edge) for edge in expected.unresolved_edges}:
        raise ValueError('Unresolved relationships differ from the documentary fixture')
    if {relationship_key(*item.edge) for item in expected.required_evidence} != wanted:
        raise ValueError('Fixture must independently name required documentary evidence for each expected edge')

    quotes = {item.reference: item for item in packet.evidence}
    attached = {item.id: (item.source_id, item.supporting_text) for item in result.state.evidence}
    for required in expected.required_evidence:
        quote = quotes.get(required.quote_reference)
        key = relationship_key(*required.edge)
        if (quote is None or quote.source_id != required.source_id
                or (quote.source_id, quote.supporting_text) not in {attached[item] for item in edges[key]}):
            raise ValueError(f'Missing documentary evidence for {key!r}: {required.quote_reference}')
    anchors = raised_relationships(packet)
    unresolved_refs = {(anchors[anchor], ref) for issue in response.unresolved
                       for anchor in issue.anchor_refs for ref in issue.evidence_refs}
    for required in expected.unresolved_evidence:
        quote = quotes.get(required.quote_reference)
        if (quote is None or quote.source_id != required.source_id or
                (relationship_key(*required.edge), required.quote_reference) not in unresolved_refs):
            raise ValueError(f'Missing documentary evidence for unresolved claim: {required.quote_reference}')
    return len(edges), len(expected.required_evidence), len(expected.unresolved_evidence)


def verify_panel(cases: list[PilotCase], fixture_json: bytes) -> list[FixtureVerification]:
    fixtures = [AuthoredFixture.model_validate(item) for item in json.loads(fixture_json)]
    if tuple(case.condition for case in cases) != _CONDITIONS or tuple(
            fixture.condition for fixture in fixtures) != _CONDITIONS:
        raise ValueError('The fixture panel must match the eight approved Conditions in order')
    return [FixtureVerification(case.condition, *verify_fixture(case.packet, fixture.response, fixture.expected))
            for case, fixture in zip(cases, fixtures, strict=True)]


def freeze_pilot(cases: list[PilotCase], fixture_json: bytes, pricing: Pricing) -> dict[str, Any]:
    """Build the immutable requests and spending ceiling without acquiring authority."""
    verification = verify_panel(cases, fixture_json)
    if pricing.model != SETTINGS.model or pricing.currency != 'USD' or pricing.source_url != PRICING_URL:
        raise ValueError('Pilot pricing must identify the approved DeepSeek model and USD rates')
    rows = [_request_record(case, ordinal) for ordinal, case in enumerate(cases, 1)]
    peak_cost = len(cases) * (
        AGENT_INPUT_LIMIT * Decimal(str(pricing.input_per_million)) +
        AGENT_OUTPUT_LIMIT * Decimal(str(pricing.output_per_million))
    ) / 1_000_000
    schema = FinalSupportedResponse.model_json_schema()
    return {
        'contract': CONTRACT,
        'status': 'frozen_awaiting_separate_paid_approval',
        'implementation_commit': _clean_commit(),
        'implementation_code_sha256': value_digest(code_snapshot()),
        'dependencies': dependency_versions(),
        'prompt_sha256': checksum(FINAL_SUPPORTED_PROMPT.encode()),
        'response_schema_sha256': value_digest(schema),
        'response_schema': schema,
        'authored_fixture_sha256': checksum(fixture_json),
        'provider_free_verification': [asdict(item) for item in verification],
        'base_url': BASE_URL,
        'settings': SETTINGS.model_dump(mode='json'),
        'pricing': pricing.model_dump(mode='json'),
        'maximum_attempts': len(cases),
        'maximum_discovery_attempts': 0,
        'maximum_assessment_attempts': 0,
        'conservative_input_tokens_per_attempt': AGENT_INPUT_LIMIT,
        'maximum_output_tokens_per_attempt': AGENT_OUTPUT_LIMIT,
        'estimated_worst_case_usd': str(peak_cost),
        'proposed_usd_ceiling': str(peak_cost.quantize(Decimal('0.01'), rounding=ROUND_CEILING)),
        'requests': rows,
    }


def _load_case(origin: DiscoveryOrigin, run_id: str, digest: str, condition: str, sample_id: str,
               attempt_id: str | None, indexed: dict[str, dict]) -> PilotCase:
    if attempt_id is None or attempt_id not in indexed or indexed[attempt_id]['status'] != 'completed':
        raise ValueError(f'No sealed reconciliation response for {condition}')
    attempt = indexed[attempt_id]
    packet = origin.packets[sample_id]
    expected = origin.lineage.conditions[sample_id.removesuffix('_fresh_01')]
    packet_json = packet.model_dump(mode='json')
    if (expected.packet_digest is None or attempt['request'].get('reconciliation') != packet_json
            or value_digest(packet_json) != expected.packet_digest):
        raise ValueError(f'Retained packet lineage differs for {condition}')
    return PilotCase(condition, packet, origin.lineage.run_id, origin.lineage.plan_digest,
        run_id, digest, attempt_id, value_digest(attempt), expected.packet_digest, expected.source_digest,
        origin.worker_attempt_ids[sample_id], expected.receipt_digests)


def _request_record(case: PilotCase, ordinal: int) -> dict[str, Any]:
    messages = [{'role': 'system', 'content': FINAL_SUPPORTED_PROMPT},
                {'role': 'user', 'content': case.packet.model_dump_json()}]
    envelope = sum(len(message['content'].encode()) for message in messages) + _MESSAGE_FRAMING_ALLOWANCE
    if envelope + AGENT_OUTPUT_LIMIT > _CONTEXT_LIMIT:
        raise ValueError(f'Frozen request exceeds the published context envelope: {case.condition}')
    request = {'model': SETTINGS.model, 'messages': messages, 'thinking': {'type': SETTINGS.thinking},
               'response_format': {'type': 'json_object'}, 'stream': False, 'max_tokens': AGENT_OUTPUT_LIMIT}
    return {
        'order': ordinal, 'attempt_id': f'{ordinal:02d}-{case.condition.lower()}', 'condition': case.condition,
        'parent_run_id': case.parent_run_id, 'parent_plan_sha256': case.parent_plan_sha256,
        'original_reconciliation_run_id': case.original_run_id, 'original_plan_sha256': case.original_plan_sha256,
        'original_attempt_id': case.original_attempt_id, 'original_receipt_sha256': case.original_receipt_sha256,
        'worker_attempt_ids': case.worker_attempt_ids, 'worker_receipt_sha256': case.worker_receipt_sha256,
        'packet_sha256': case.packet_sha256, 'source_sha256': case.source_sha256,
        'input_bytes_plus_framing': envelope, 'request_sha256': value_digest(request), 'request': request,
    }


def _clean_commit() -> str:
    checkout = Path(__file__).resolve().parents[2]
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=checkout, text=True).strip():
        raise ValueError('Freeze the pilot from a clean implementation commit')
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=checkout, text=True).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--custody', type=Path, required=True)
    parser.add_argument('--fixtures', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--pricing', type=Path)
    args = parser.parse_args()
    if bool(args.output) != bool(args.pricing):
        parser.error('--output and --pricing are both required to freeze a plan')
    cases = load_pilot_cases(args.root, args.custody)
    fixture_json = args.fixtures.read_bytes()
    if args.output is None:
        print(json.dumps([asdict(item) for item in verify_panel(cases, fixture_json)], indent=2))
        return
    plan = freeze_pilot(cases, fixture_json, Pricing.model_validate_json(args.pricing.read_bytes()))
    write_json_once(args.output, plan)
    print(json.dumps({'path': str(args.output), 'sha256': checksum(args.output.read_bytes()),
                      'attempts': plan['maximum_attempts'], 'usd_ceiling': plan['proposed_usd_ceiling']}, indent=2))


if __name__ == '__main__':
    main()
