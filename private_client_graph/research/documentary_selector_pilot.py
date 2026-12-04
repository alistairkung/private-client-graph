"""Freeze and verify the four-Condition matched selector pilot offline."""
import argparse
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from private_client_graph.extraction.evidence_completeness import (
    COMPLETENESS_INPUT_LIMIT, COMPLETENESS_OUTPUT_LIMIT, CompletenessPacket,
)

from .agent_designs import EVIDENCE_COMPLETENESS, completeness_selector_version, get_agent_design
from .artifacts import _completeness_provenance, benchmark_v4_scoring_digest, checksum, write_json_once
from .completeness import (
    completeness_request, completeness_request_digest, load_completeness_origin, selection_after_planning,
)
from .completeness_pilot import Panel
from .evidence_stage import AGENT_PEAK_PRICING
from .provider import ModelRequest, ModelResponse, ModelSettings, invoke_deepseek, json_request_envelope
from .recovery_pilot import _clean_revision
from .retained_inputs import value_digest

CONTROL_VERSION = 3
TREATMENT_VERSION = 4
PANEL_SIZE = 4
MAXIMUM_ATTEMPTS = 3 * PANEL_SIZE
MAXIMUM_USD = Decimal('0.3244032')


def derive_selector_pair(packet: CompletenessPacket, planner: ModelResponse, settings: ModelSettings
                         ) -> tuple[ModelRequest, ModelRequest] | None:
    if planner.error_type is not None or (planner.usage.input_tokens or 0) > COMPLETENESS_INPUT_LIMIT or (
            planner.usage.output_tokens or 0) > COMPLETENESS_OUTPUT_LIMIT:
        raise ValueError('Planning response is invalid or exceeds the frozen envelope')
    control = selection_after_planning(packet, settings, planner, version=completeness_selector_version(CONTROL_VERSION))
    if control is None:
        return None
    treatment = control.model_copy(update={'completeness_selection_version':
                                           completeness_selector_version(TREATMENT_VERSION)})
    if any(json_request_envelope(request) > COMPLETENESS_INPUT_LIMIT for request in (control, treatment)):
        raise ValueError('Selector pair exceeds the frozen input envelope')
    return control, treatment


def capture_wire(request: ModelRequest) -> bytes:
    """Capture the production HTTP body using an entirely substituted transport."""
    bodies = []

    def substitute(outgoing: httpx.Request) -> httpx.Response:
        bodies.append(outgoing.content)
        payload = '{"searches":[]}' if request.stage == 'completeness_search' else '{"additions":[]}'
        return httpx.Response(200, json={'id': 'offline', 'model': 'deepseek-flash', 'choices': [{
            'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': payload},
        }]})

    with httpx.Client(transport=httpx.MockTransport(substitute)) as client:
        response = invoke_deepseek(request, api_key='offline-only', http_client=client)
    if response.error_type is not None or len(bodies) != 1:
        raise ValueError('Expected one valid request through the substituted DeepSeek transport')
    return bodies[0]


def freeze_packet(root: Path, panel: Panel, revision: str, review_sha256: str) -> dict[str, Any]:
    from private_client_graph.workbench.benchmark_v4 import load_private_workload
    from private_client_graph.workbench.planning import live_budget

    workload = load_private_workload()
    selected = [sample for samples in panel.parents.values() for sample in samples]
    roster = {item.sample_id: item for item in workload.roster.inputs}
    if (len(panel.parents) != 2 or any(len(samples) != 2 for samples in panel.parents.values())
            or any(sample not in roster for sample in selected)
            or len({roster[sample].matter for sample in selected}) != PANEL_SIZE):
        raise ValueError('The matched panel requires two Conditions per arm from four distinct Matter families')

    control = get_agent_design(EVIDENCE_COMPLETENESS, version=CONTROL_VERSION)
    treatment = get_agent_design(EVIDENCE_COMPLETENESS, version=TREATMENT_VERSION)
    control_contract = _completeness_provenance(control)
    treatment_contract = _completeness_provenance(treatment)
    settings = treatment.default_settings()
    if (control.default_settings() != settings
            or any(control_contract[key] != treatment_contract[key]
                   for key in ('completeness_execution', 'response_schema_sha256'))
            or {key for key, text in control_contract['prompts'].items()
                if text != treatment_contract['prompts'][key]} != {'completeness_selection'}):
        raise ValueError('The matched designs must differ only in the selector system prompt')

    budget = live_budget(root)
    if budget.remaining < MAXIMUM_ATTEMPTS:
        raise ValueError('The existing task allowance cannot cover the matched pilot')
    rates = AGENT_PEAK_PRICING
    per_attempt = (Decimal(str(rates.input_per_million)) * COMPLETENESS_INPUT_LIMIT
                   + Decimal(str(rates.output_per_million)) * COMPLETENESS_OUTPUT_LIMIT) / 1_000_000
    if per_attempt * MAXIMUM_ATTEMPTS != MAXIMUM_USD:
        raise ValueError('Peak pricing differs from the predeclared ceiling')

    conditions: list[dict[str, Any]] = []
    for parent, samples in panel.parents.items():
        origin = load_completeness_origin(root, panel.experiment_id, parent, workload, settings, tuple(samples))
        for sample in samples:
            position = len(conditions) + 1
            graph = origin.packets[f'{sample}_fresh_01']
            lineage = origin.lineage.conditions[sample]
            request = completeness_request(graph, settings, 'search')
            digest = completeness_request_digest(request)
            if digest != lineage.request_digest:
                raise ValueError('Planner request differs from the verified lineage')
            selection_order = ('control', 'treatment') if position % 2 else ('treatment', 'control')
            conditions.append({
                'condition': roster[sample].id, 'sample_id': sample, 'parent_run_id': parent,
                'parent_plan_sha256': origin.lineage.plan_digest,
                'upstream_lineage_sha256': origin.lineage.discovery_lineage_digest,
                'lineage': lineage.model_dump(mode='json'),
                'ordered_sources': [{'id': source.id, 'sha256': value_digest(source.model_dump(mode='json'))}
                                    for source in graph.sources],
                'planner': {'attempt_id': f'{sample}-planner', 'request': request.model_dump(mode='json'),
                            'request_sha256': digest, 'wire_sha256': checksum(capture_wire(request)),
                            'input_token_upper_bound': json_request_envelope(request)},
                'conditional_selectors': [{'attempt_id': f'{sample}-{variant}', 'variant': variant}
                                          for variant in selection_order],
            })
    payload = {
        'version': 1, 'status': 'frozen_awaiting_approval', 'authorization': 'none',
        'implementation_revision': revision, 'experiment_id': panel.experiment_id, 'conditions': conditions,
        'roster_sha256': workload.roster.sha256, 'scoring_sha256': benchmark_v4_scoring_digest(),
        'task': budget.model_dump(mode='json'), 'approval_reference': 'exact pilot commitment SHA-256',
        'control': control.commit().model_dump(mode='json'), 'treatment': treatment.commit().model_dump(mode='json'),
        'settings': settings.model_dump(mode='json'), 'execution': treatment_contract['completeness_execution'],
        'response_schema_sha256': treatment.response_schema_sha256, 'review_protocol_sha256': review_sha256,
        'conditional_request_derivation': 'derive_selector_pair from the sealed shared planner response and verified parent',
        'maximum_planner_attempts': PANEL_SIZE, 'maximum_selector_attempts': 2 * PANEL_SIZE,
        'maximum_new_attempts': MAXIMUM_ATTEMPTS, 'maximum_usd': str(MAXIMUM_USD),
        'pricing': rates.model_dump(mode='json'), 'maximum_usd_per_attempt': str(per_attempt),
        'excluded_attempts': {'discovery': 0, 'reflector': 0, 'recovery': 0, 'semantic_judge': 0, 'retry': 0},
    }
    return {**payload, 'commitment_sha256': value_digest(payload)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'panel', 'protocol'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument('--output', type=Path)
    output.add_argument('--verify', type=Path)
    args = parser.parse_args()
    packet = freeze_packet(args.root, Panel.model_validate_json(args.panel.read_bytes()),
                           _clean_revision(), checksum(args.protocol.read_bytes()))
    if args.output:
        write_json_once(args.output, packet)
    elif json.loads(args.verify.read_bytes()) != packet:
        raise ValueError('Retained matched selector packet differs from verified replay')
    print(json.dumps({key: packet[key] for key in ('commitment_sha256', 'maximum_new_attempts', 'maximum_usd')}))


if __name__ == '__main__':
    main()
