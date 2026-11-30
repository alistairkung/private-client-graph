"""Freeze or verify the seven-flag pilot without acquiring spending authority."""

import argparse
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from .agent_designs import EVIDENCE_RECOVERY, get_agent_design, recovery_schema_digest
from .artifacts import benchmark_v4_scoring_digest, write_json_once
from .benchmark_v4 import load_workload
from .plan import Pricing
from .provider import RECOVERY_INPUT_LIMIT, RECOVERY_OUTPUT_LIMIT, json_request_envelope
from .recovery_envelopes import reassessment_envelope
from .recovery_inputs import planning_request, recovery_execution_commitment, request_digest
from .recovery_origin import load_recovery_origin
from .retained_inputs import value_digest

EXPERIMENT = '94f065b8cac2589093aff19f29688ec1'
PANEL = {
    'e484c44ac23f56c3afdf710f746508aa': (('v4_c2', 'r009'), ('v4_w000', 'r002'),
                                         ('v4_r000', 'r005'), ('v4_r000', 'r006')),
    '34e041c824aa5e628dd6eab1390fa71f': (('v4_t000', 'r002'), ('v4_w000', 'r006'), ('v4_ag001', 'r002')),
}


def freeze_pilot(root: Path, custody: Path, pricing: Pricing) -> dict[str, Any]:
    workload = load_workload(custody)
    design = get_agent_design(EVIDENCE_RECOVERY)
    if (pricing.model != design.model or pricing.currency != 'USD'
            or pricing.input_per_million < .30 or pricing.output_per_million < 1.20):
        raise ValueError('Pilot pricing must use verified undiscounted DeepSeek Flash peak rates')
    runs = []
    for run_id, panel in PANEL.items():
        origin = load_recovery_origin(root, EXPERIMENT, run_id, workload)
        actual = tuple((sample, flag.relationship_id) for sample, condition in origin.lineage.conditions.items()
                       for flag in condition.flags)
        if actual != panel:
            raise ValueError('Exact-Edge flags differ from the predeclared pilot')
        inventory = []
        for sample, relationship in panel:
            condition = origin.conditions[f'{sample}_fresh_01']
            index = next(i for i, flag in enumerate(condition.commitment.flags) if flag.relationship_id == relationship)
            flag, frozen = condition.flags[index], condition.commitment.flags[index]
            planning = planning_request(flag, design.default_settings())
            if request_digest(planning) != frozen.planning_request_sha256:
                raise ValueError('Planning packet does not match its origin commitment')
            planning_bound = json_request_envelope(planning)
            reassessment_bound = reassessment_envelope(condition, index, design.default_settings())
            if max(planning_bound, reassessment_bound) > RECOVERY_INPUT_LIMIT:
                raise ValueError(f'Pilot request envelope exceeds the frozen limit for {sample} {relationship}')
            inventory.append({'sample_id': sample, **frozen.model_dump(mode='json'),
                              'planning_input_bound': planning_bound, 'reassessment_input_bound': reassessment_bound})
        runs.append({'reflector_run_id': run_id, 'discovery_run_id': origin.lineage.discovery_run_id,
                     'reflector_plan_digest': origin.lineage.plan_digest,
                     'recovery_lineage_digest': value_digest(origin.lineage.model_dump(mode='json')),
                     'planning_attempts': len(inventory), 'reassessment_attempts': len(inventory), 'flags': inventory})
    ceiling = 2 * sum(len(flags) for flags in PANEL.values())
    maximum = ceiling * (RECOVERY_INPUT_LIMIT * Decimal(str(pricing.input_per_million))
                         + RECOVERY_OUTPUT_LIMIT * Decimal(str(pricing.output_per_million))) / 1_000_000
    payload = dict(version=1, authorization='none', experiment_id=EXPERIMENT, runs=runs,
        benchmark_sha256=workload.roster.sha256, scoring_sha256=benchmark_v4_scoring_digest(),
        design=design.commit().model_dump(mode='json'), schema_sha256=recovery_schema_digest(),
        settings=design.default_settings().model_dump(mode='json'), execution=recovery_execution_commitment(),
        maximum_new_attempts=ceiling, discovery_attempts=0, reflection_attempts=0, judge_attempts=0, retries=0,
        pricing=pricing.model_dump(mode='json'), maximum_usd=str(maximum))
    return {**payload, 'pilot_commitment_sha256': value_digest(payload)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('root', 'custody', 'pricing'):
        parser.add_argument(f'--{argument}', required=True, type=Path)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--output', type=Path)
    target.add_argument('--verify', type=Path)
    args = parser.parse_args()
    packet = freeze_pilot(args.root, args.custody, Pricing.model_validate_json(args.pricing.read_bytes()))
    if args.output:
        write_json_once(args.output, packet)
    elif json.loads(args.verify.read_text()) != packet:
        raise ValueError('Retained pilot packet differs from current replay')
    print(json.dumps({key: packet[key] for key in ('pilot_commitment_sha256', 'maximum_new_attempts', 'maximum_usd')}))


if __name__ == '__main__':
    main()
