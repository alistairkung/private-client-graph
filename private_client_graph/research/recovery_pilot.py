"""Freeze or verify the seven-flag pilot without acquiring spending authority."""

import argparse
import json
import re
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

from .agent_designs import CURRENT_RECOVERY_DESIGN_VERSION, EVIDENCE_RECOVERY, get_agent_design, recovery_schema_digest
from .artifacts import benchmark_v4_scoring_digest, write_json_once
from .benchmark_v4 import load_workload
from .fixtures import ROOT
from .live_accounting import read_task, task_state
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


def freeze_pilot(root: Path, custody: Path, pricing: Pricing, *,
                 design_version: int = CURRENT_RECOVERY_DESIGN_VERSION,
                 implementation_revision: str | None = None) -> dict[str, Any]:
    workload = load_workload(custody)
    design = get_agent_design(EVIDENCE_RECOVERY, version=design_version)
    if (pricing.model != design.model or pricing.currency != 'USD'
            or pricing.input_per_million < .30 or pricing.output_per_million < 1.20):
        raise ValueError('Pilot pricing must use verified undiscounted DeepSeek Flash peak rates')
    runs = []
    for run_id, panel in PANEL.items():
        origin = load_recovery_origin(root, EXPERIMENT, run_id, workload, design_version=design_version)
        actual = tuple((sample, flag.relationship_id) for sample, condition in origin.lineage.conditions.items()
                       for flag in condition.flags)
        if actual != panel:
            raise ValueError('Exact-Edge flags differ from the predeclared pilot')
        inventory = []
        for sample, relationship in panel:
            condition = origin.conditions[f'{sample}_fresh_01']
            index = next(i for i, flag in enumerate(condition.commitment.flags) if flag.relationship_id == relationship)
            flag, frozen = condition.flags[index], condition.commitment.flags[index]
            planning = planning_request(flag, design.default_settings(), version=condition.planning_version)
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
    if design_version >= 2:
        if implementation_revision is None or not re.fullmatch(r'[a-f0-9]{40}', implementation_revision):
            raise ValueError('Revised pilot requires a verified implementation revision')
        conditional_reassessment = {
            'trigger': 'valid_search_plan_and_completed_scan_including_zero_matches',
            'inputs': ['original_flag', 'validated_plan', 'deterministic_search_record'],
            'request_digest': 'request_digest(ModelRequest) at reservation',
        }
        if design_version == 3:
            conditional_reassessment['envelope_method'] = 'source_passage_caps_and_matching_hint_bytes'
        payload.update(version=design_version, implementation_revision=implementation_revision,
            transport='DeepSeek Chat Completions', task_id=read_task(root)['task_id'],
            approval={'original_approvals_per_run': 1,
                      'maximum_new_attempts_by_arm': [2 * len(flags) for flags in PANEL.values()],
                      'match_frozen_plan_digest': True, 'match_current_task_usage_and_cap': True,
                      'continuation': 'Resume with the original approval and remaining slots. Never retry a reserved attempt.'},
            conditional_reassessment=conditional_reassessment)
    return {**payload, 'pilot_commitment_sha256': value_digest(payload)}


def _clean_revision() -> str:
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip():
        raise ValueError('Revised pilot requires a clean implementation checkout')
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('root', 'custody', 'pricing'):
        parser.add_argument(f'--{argument}', required=True, type=Path)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--output', type=Path)
    target.add_argument('--verify', type=Path)
    args = parser.parse_args()
    retained = json.loads(args.verify.read_text()) if args.verify else None
    version = retained['version'] if retained is not None else CURRENT_RECOVERY_DESIGN_VERSION
    revision = (_clean_revision() if version == CURRENT_RECOVERY_DESIGN_VERSION
                else retained.get('implementation_revision') if retained is not None else None)
    packet = freeze_pilot(args.root, args.custody, Pricing.model_validate_json(args.pricing.read_bytes()),
        design_version=version, implementation_revision=revision)
    if args.output:
        ledger = task_state(Path(read_task(args.root)['ledger']))
        if ledger['cap'] - ledger['used'] < packet['maximum_new_attempts']:
            raise ValueError('The existing task ledger cannot cover the complete pilot')
        write_json_once(args.output, packet)
    elif retained != packet:
        raise ValueError('Retained pilot packet differs from current replay')
    print(json.dumps({key: packet[key] for key in ('pilot_commitment_sha256', 'maximum_new_attempts', 'maximum_usd')}))


if __name__ == '__main__':
    main()
