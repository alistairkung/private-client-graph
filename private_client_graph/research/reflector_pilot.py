"""Freeze the five-Condition Reflector pilot without a live provider or approval."""
import argparse
import json
import subprocess
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Any

import httpx

from private_client_graph.extraction.reflector import REFLECTOR_PROMPT, ReflectionResponse

from .agent_designs import PARALLEL_DISCOVERY_REFLECTOR, get_agent_design
from .artifacts import (
    benchmark_v4_scoring_digest, checksum, code_snapshot, dependency_versions, write_json_once,
)
from .benchmark_v4 import load_workload
from .benchmark_v4_discovery_origin import ReflectionOrigin, load_reflection_origin
from .evidence_stage import AGENT_INPUT_LIMIT, AGENT_OUTPUT_LIMIT
from .plan import Pricing
from .provider import REFLECTOR_BASE_URL, ModelRequest, ModelSettings, invoke_deepseek
from .reconciliation_replay import reconciliation_input_envelope
from .reflection_replay import reflection_request
from .retained_inputs import value_digest

_CHAT_COMPLETIONS_URL = f'{REFLECTOR_BASE_URL}/chat/completions'
PRICING_URL = 'https://api-docs.deepseek.com/quick_start/pricing/'
PROVIDER_MODEL_VERSION = 'DeepSeek-V4.1-Flash-1017'
_CONTEXT_LIMIT = 1_000_000
_PARENT_EXPERIMENT = '94f065b8cac2589093aff19f29688ec1'
_PARENT_TASK = 'live-6e6f32cbf250421e947b3d8eb25b2a81'
_PARENT_1 = 'ac9955fac27b5e5ca243d4daffe37579'
_PARENT_2 = '0b0fbbcfd36d597e9979df9a9dd21f79'
_PARENT_PLAN_DIGESTS = {
    _PARENT_1: '5a7e52c804657a129787c9d8ce6bc519ccb772170ceba996621683f70369143c',
    _PARENT_2: '1cb5f39a943a5f79bbbc998a51c893bb34b36686939556b46eb2a8a9bf2eca5f',
}
_PANEL = (
    ('A0', _PARENT_1, 'Test removal of the superseded trusteeship while retaining the replacement '
                      'supported by the instrument and authorised release together.'),
    ('A2', _PARENT_2, 'Test removal of the replacement prevented by a time lock at the cutoff '
                      'while retaining the incumbent.'),
    ('C0', _PARENT_1, 'Test preservation of the beneficiary relationship supported across Sources '
                      'while challenging the false beneficiary claims for signing trustees.'),
    ('C2', _PARENT_1, 'Test an unresolved flag for the ambiguous beneficiary deed reference '
                      'while preserving the relationship and its Evidence.'),
    ('E000', _PARENT_2, 'Test that parentage supported across three Sources survives review '
                        'of a separate claim involving the forwarder.'),
)


def freeze_pilot(root: Path, custody: Path, pricing: Pricing) -> dict[str, Any]:
    """Verify the sealed parents and capture the production request at an in-memory transport."""
    implementation = _implementation_revision()
    workload = load_workload(custody)
    origins = {run_id: load_reflection_origin(root, _PARENT_EXPERIMENT, run_id, workload, _PARENT_TASK)
               for run_id in _PARENT_PLAN_DIGESTS}
    if {run_id: origin.lineage.plan_digest for run_id, origin in origins.items()} != _PARENT_PLAN_DIGESTS:
        raise ValueError('Pilot parent plans differ from the selected sealed Runs')

    design = get_agent_design(PARALLEL_DISCOVERY_REFLECTOR, selectable_only=True)
    settings = design.default_settings()
    attempt_cost = _peak_attempt_cost(pricing, settings.model)
    rows = [_request_record(condition, origins[run_id], order, settings)
            for order, (condition, run_id, _) in enumerate(_PANEL, 1)]
    peak_cost = len(rows) * attempt_cost
    schema = ReflectionResponse.model_json_schema()
    prompt_digest = checksum(REFLECTOR_PROMPT.encode())
    schema_digest = value_digest(schema)
    if (dict(design.prompt_hashes)['reflection'], design.response_schema_sha256) != (prompt_digest, schema_digest):
        raise ValueError('Pilot prompt or schema differs from the versioned Reflector commitment')
    return {
        'contract': 'parallel-discovery-reflector-five-condition-pilot-v1',
        'status': 'frozen_awaiting_separate_paid_approval',
        'implementation': implementation,
        'agent_design': design.commit().model_dump(mode='json'),
        'benchmark_roster_sha256': workload.roster.sha256,
        'evaluator_sha256': benchmark_v4_scoring_digest(),
        'prompt_sha256': prompt_digest,
        'response_schema_sha256': schema_digest,
        'response_schema': schema,
        'base_url': REFLECTOR_BASE_URL,
        'request_url': _CHAT_COMPLETIONS_URL,
        'documented_provider_model_version': PROVIDER_MODEL_VERSION,
        'settings': settings.model_dump(mode='json'),
        'pricing': pricing.model_dump(mode='json'),
        'maximum_attempts': len(rows),
        'maximum_discovery_attempts': 0,
        'maximum_assessment_attempts': 0,
        'maximum_retry_attempts': 0,
        'context_tokens_per_attempt': _CONTEXT_LIMIT,
        'request_input_envelope_limit': min(_CONTEXT_LIMIT, AGENT_INPUT_LIMIT) - AGENT_OUTPUT_LIMIT,
        'conservative_input_tokens_per_attempt': AGENT_INPUT_LIMIT,
        'maximum_output_tokens_per_attempt': AGENT_OUTPUT_LIMIT,
        'estimated_worst_case_usd_per_attempt': str(attempt_cost),
        'estimated_worst_case_usd': str(peak_cost),
        'proposed_usd_ceiling': str(peak_cost.quantize(Decimal('0.01'), rounding=ROUND_CEILING)),
        'analyst_only': [{'condition': condition, 'parent_run_id': run_id, 'selection_rationale': rationale}
                         for condition, run_id, rationale in _PANEL],
        'requests': rows,
    }


def _request_record(condition: str, origin: ReflectionOrigin, order: int,
                    settings: ModelSettings) -> dict[str, Any]:
    template_id = f'v4_{condition.lower()}'
    sample_id = f'{template_id}_fresh_01'
    packet = origin.packets.get(sample_id)
    if packet is None:
        raise ValueError(f'Pilot requires a published parent graph for {condition}')
    lineage = origin.lineage.conditions[template_id]
    if (lineage.parent_graph_digest is None
            or lineage.packet_digest != value_digest(packet.model_dump(mode='json'))
            or any(digest is None for digest in lineage.receipt_digests.values())):
        raise ValueError(f'Pilot lineage is incomplete for {condition}')

    request = reflection_request(packet, settings)
    request_digest = value_digest(request.model_dump(mode='json'))
    if lineage.request_digest != request_digest:
        raise ValueError(f'Pilot request differs from verified reflection lineage for {condition}')
    envelope = reconciliation_input_envelope(request)
    if envelope + AGENT_OUTPUT_LIMIT > min(_CONTEXT_LIMIT, AGENT_INPUT_LIMIT):
        raise ValueError(f'Frozen request exceeds the provider context envelope for {condition}')
    body = _capture_provider_body(request)
    return {
        'order': order,
        'attempt_id': f'{order:02d}-{condition.lower()}',
        'condition': condition,
        'sample_id': sample_id,
        'parent_experiment_id': origin.lineage.experiment_id,
        'parent_run_id': origin.lineage.run_id,
        'parent_plan_sha256': origin.lineage.plan_digest,
        'parent_outcome': lineage.parent_outcome,
        'parent_graph_sha256': lineage.parent_graph_digest,
        'source_sha256': lineage.source_digest,
        'packet_sha256': lineage.packet_digest,
        'worker_attempt_ids': origin.worker_attempt_ids[sample_id],
        'worker_receipt_sha256': lineage.receipt_digests,
        'input_bytes_plus_framing': envelope,
        'model_request_sha256': request_digest,
        'request_bytes': len(body),
        'request_sha256': checksum(body),
        'request': json.loads(body),
    }


def _capture_provider_body(request: ModelRequest) -> bytes:
    captured: list[bytes] = []

    def respond(outbound: httpx.Request) -> httpx.Response:
        if outbound.method != 'POST' or str(outbound.url) != _CHAT_COMPLETIONS_URL:
            raise ValueError('Pilot request must target the documented DeepSeek endpoint')
        captured.append(outbound.content)
        return httpx.Response(200, json={
            'id': 'offline-pilot-freeze', 'object': 'chat.completion', 'created': 0,
            'model': request.settings.model, 'choices': [{'index': 0, 'finish_reason': 'stop',
                'message': {'role': 'assistant', 'content': '{"decisions":[]}'}}],
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        response = invoke_deepseek(request, api_key='offline-pilot-freeze', http_client=client,
                                   max_output_tokens=AGENT_OUTPUT_LIMIT)
    if len(captured) != 1 or response.payload != {'decisions': []}:
        raise ValueError('The offline Reflector transport must issue and parse exactly one JSON request')
    return captured[0]


def _peak_attempt_cost(pricing: Pricing, request_model: str) -> Decimal:
    if (pricing.model, pricing.currency, pricing.source_url) != (request_model, 'USD', PRICING_URL):
        raise ValueError('Pilot pricing must identify the DeepSeek request model and USD rates')
    input_rate = Decimal(str(pricing.input_per_million))
    output_rate = Decimal(str(pricing.output_per_million))
    if any(not rate.is_finite() or rate <= 0 for rate in (input_rate, output_rate)):
        raise ValueError('Pilot peak input and output rates must be positive and finite')
    if pricing.cached_input_per_million is not None and not 0 <= pricing.cached_input_per_million <= float(input_rate):
        raise ValueError('Pilot cache-hit pricing must fit the conservative cache-miss bound')
    # Use the wider accounting limits for cost, independently of the request fit check.
    return (AGENT_INPUT_LIMIT * input_rate + AGENT_OUTPUT_LIMIT * output_rate) / 1_000_000


def _implementation_revision() -> dict[str, Any]:
    checkout = Path(__file__).resolve().parents[2]
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=checkout, text=True).strip():
        raise ValueError('Commit the Reflector implementation before freezing an approval-ready pilot')
    return {
        'commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=checkout, text=True).strip(),
        'worktree_clean': True,
        'code_sha256': value_digest(code_snapshot()),
        'dependencies': dependency_versions(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--custody', type=Path, required=True)
    parser.add_argument('--pricing', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    plan = freeze_pilot(args.root, args.custody, Pricing.model_validate_json(args.pricing.read_bytes()))
    write_json_once(args.output, plan)
    print(json.dumps({'path': str(args.output), 'sha256': checksum(args.output.read_bytes()),
                      'attempts': plan['maximum_attempts'], 'usd_ceiling': plan['proposed_usd_ceiling']}, indent=2))


if __name__ == '__main__':
    main()
