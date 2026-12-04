"""Local U8 preflight and explicitly released dispatch for an immutable packet."""
import argparse
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
import os
from pathlib import Path
import resource

from sqlalchemy.engine import make_url

from private_client_graph.models.source import Source
from private_client_graph.persistence.matter_proposals import list_proposals
from private_client_graph.research.artifacts import BudgetExceeded, checksum, write_json_once
from private_client_graph.research.dense_encoder import ASSETS, trusted_encoder, verify_asset
from private_client_graph.research.digests import value_digest
from private_client_graph.research.evidence_stage import AGENT_OUTPUT_LIMIT
from private_client_graph.research.live_accounting import (
    authorize_external_invocation, initialize_task, read_task, reserve_external_attempt, task_state,
)
from private_client_graph.research.provider import ModelRequest, ModelSettings

from .u8_comparison import SOURCE_DIGEST, require_u8_sources, run_pair
from .u8_comparison_fixtures import replay_wire
from .u8_comparison_provider import (
    MODEL, PEAK_CACHED, PEAK_INPUT, PEAK_OUTPUT, REVISION, SLOTS, USD_CEILING, USD_PER_SLOT,
    ComparisonProvider, ComparisonRefused,
)
from .u8_replay import replay_provider

RUN_ID = 'u8-paired-standard-dense-20261204-v2'
WORKSPACE = Path('/comparison')
CHECKOUT = Path('/checkout')
IMAGE_ID = 'sha256:7eea609f430ca03e411870dcbde259159ffd5be61a37e87a9bebd967aeb1e78f'
RATE_REVIEW = {
    'model': MODEL, 'documented_revision': REVISION, 'documented_context': '1M',
    'peak_usd_per_million_cache_hit': str(PEAK_CACHED), 'peak_usd_per_million_cache_miss': str(PEAK_INPUT),
    'peak_usd_per_million_output': str(PEAK_OUTPUT),
    'source': 'https://api-docs.deepseek.com/quick_start/pricing/',
}


def load_sources(path: Path) -> list[Source]:
    sources = [Source.model_validate(row) for row in json.loads(path.read_bytes())]
    require_u8_sources(sources)
    return sources


def require_runner(database: str) -> None:
    url = make_url(os.environ.get('DATABASE_URL', ''))
    if (url.get_backend_name() != 'postgresql' or url.database != database
            or url.host is not None or url.query != {'host': '/pgsocket'}):
        raise ComparisonRefused('Use the isolated U8 Unix-socket database')
    if list_proposals():
        raise ComparisonRefused('Unexpected practitioner publication in the comparison database')


def preflight(root: Path, source_path: Path, retained: Path) -> dict:
    require_runner('pcg_u8cmp_v2_preflight')
    _require_isolated_network()
    sources = load_sources(source_path)
    root.mkdir(mode=0o700)
    task = initialize_task(root, 'Substituted U8 preflight only')
    authority = authorize_external_invocation(root, purpose=f'u8-comparison-substituted {RUN_ID}',
                                             task_cap=4, invocation_cap=4, approval_reference='provider-free-preflight')
    substitute = replay_wire(replay_provider(retained))
    provider = ComparisonProvider(root, authority, 'substituted-u8-only', substitute=substitute)
    result = run_pair(RUN_ID, sources, provider, trusted_encoder, root / 'results')
    if (result['standard'], result['dense']) != ('succeeded', 'succeeded') or list_proposals():
        raise ComparisonRefused(f'Private U8 pair did not qualify ({result})')
    _prove_reservation_fences(provider, authority, sources)
    ledger = Path(task['ledger'])
    reserved = task_state(ledger)['used']
    invocation = root / 'external-invocations' / authority['authorization'] / 'attempts'
    reservations = {row.stem.split('.')[0]: json.loads(row.read_text())['request_sha256']
                    for row in invocation.glob('*.started.json')}
    if reserved != len(SLOTS) or set(reservations) != set(SLOTS):
        raise ComparisonRefused('The run did not use exactly its four substituted wire slots')
    evidence = {
        'source_digest': SOURCE_DIGEST, 'sources': len(sources), 'run': result,
        'wire_sha256': reservations, 'substituted_attempts': reserved, 'paid_attempts': 0,
        'reserved_usd': str(USD_PER_SLOT * reserved), 'ceiling_usd': str(USD_CEILING),
        'duplicate_refused': True, 'fifth_refused': True, 'practitioner_proposal_count': 0,
        'resources': _resources(), 'network': 'none', 'encoder_runtime': trusted_encoder().environment,
    }
    write_json_once(root / 'preflight-report.json', evidence)
    return evidence


def _prove_reservation_fences(provider: ComparisonProvider, authority: dict, sources: list[Source]) -> None:
    again = ModelRequest(stage='extraction', source='', sources=sources, settings=ModelSettings())
    try:
        provider(again, max_output_tokens=AGENT_OUTPUT_LIMIT)
    except ComparisonRefused:
        pass
    else:
        raise ComparisonRefused('Duplicate attempt was not refused')
    try:
        reserve_external_attempt(provider.root, authorization=authority['authorization'], attempt_id='unapproved-fifth')
    except BudgetExceeded:
        return
    raise ComparisonRefused('Fifth attempt was not refused')


def _require_isolated_network() -> None:
    routes_v4 = Path('/proc/net/route').read_text().splitlines()[1:]
    ipv6 = Path('/proc/net/ipv6_route')
    routes_v6 = ipv6.read_text().splitlines() if ipv6.exists() else []
    if any(row.split()[0] != 'lo' for row in routes_v4 if row.strip()) or any(
        row.split()[-1] != 'lo' for row in routes_v6 if row.strip()
    ):
        raise ComparisonRefused('The substituted preflight requires a network-disabled runner')


def _resources() -> dict:
    group = Path('/sys/fs/cgroup')
    quota, period = (group / 'cpu.max').read_text().split()
    memory_max = int((group / 'memory.max').read_text())
    peak = int((group / 'memory.peak').read_text())
    if quota == 'max' or Decimal(quota) / Decimal(period) > 2 or peak > memory_max or memory_max > 2**31:
        raise ComparisonRefused('The isolated worker did not meet the approved CPU and memory bounds')
    return {'cpu_quota': quota, 'cpu_period': period, 'memory_max_bytes': memory_max,
            'cgroup_peak_bytes': peak, 'process_peak_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}


def dispatch(root: Path) -> dict:
    """Keep the local paid entry closed unless the owner releases this exact packet."""
    release = _require_dispatch_release(root)
    packet = json.loads((root / 'packet.json').read_bytes())
    if (packet['run_id'] != RUN_ID or packet['source_digest'] != SOURCE_DIGEST
            or packet.get('worker_prompt_version') != 'live-dense-v1'
            or packet.get('image_id') != IMAGE_ID or packet.get('rates') != RATE_REVIEW
            or packet.get('encoder_assets') != ASSETS or packet.get('slots') != list(SLOTS)
            or packet.get('reservation_usd') != str(USD_PER_SLOT * len(SLOTS))
            or packet.get('usd_ceiling') != str(USD_CEILING)):
        raise ComparisonRefused('Dispatch is outside the U8 comparison packet')
    _verify_frozen_files(root, packet)
    sources = load_sources(root / 'sources.json')
    asset_dir = Path(os.environ.get('PCG_DENSE_MODEL_DIR', ''))
    for filename, expected in ASSETS.items():
        verify_asset(asset_dir / filename, expected)
    require_runner('pcg_u8cmp_v2_paid')
    _resources()
    ledger_root = root / 'paid'
    registry = read_task(ledger_root)
    authority = release['ledger_authority']
    if (registry['task_id'] != authority['task_id']
            or authority['purpose'] != f'u8-comparison-paid {release["packet_sha256"]}'
            or authority['approval_reference'] != release['approval_reference']):
        raise ComparisonRefused('The paid ledger is outside the released packet')
    retained = Path(registry['ledger']) / 'authorizations' / f"{authority['authorization']}.json"
    if task_state(Path(registry['ledger']))['used'] != 0:
        raise ComparisonRefused('The paid comparison already has reserved attempts')
    if json.loads(retained.read_bytes()) != authority:
        raise ComparisonRefused('The released ledger authority does not match its durable record')
    if not os.getenv('DEEPSEEK_API_KEY'):
        raise ComparisonRefused('The approved provider credential is unavailable')
    provider = ComparisonProvider(ledger_root, authority, os.environ['DEEPSEEK_API_KEY'], substitute=None)
    return run_pair(RUN_ID, sources, provider, trusted_encoder, ledger_root / 'results')


def _require_dispatch_release(root: Path) -> dict:
    approval_path = root / 'dispatch-approval.json'
    if root != WORKSPACE or not approval_path.is_file() or approval_path.is_symlink():
        raise ComparisonRefused('Explicit dispatch approval for the frozen packet is required')
    if approval_path.stat().st_mode & 0o077:
        raise ComparisonRefused('Dispatch approval custody must be owner-only')
    grant = json.loads(approval_path.read_bytes())
    if (grant.get('packet_sha256') != checksum((root / 'packet.json').read_bytes())
            or grant.get('approved') is not True or not grant.get('approval_reference')
            or grant.get('attempts') != 4 or grant.get('usd_ceiling') != '1.30'
            or not isinstance(grant.get('ledger_authority'), dict)):
        raise ComparisonRefused('Explicit dispatch approval does not match the frozen limits')
    review = grant.get('pricing_review', {})
    if review.get('terms') != RATE_REVIEW:
        raise ComparisonRefused('The release requires a verified matching provider rate review')
    try:
        checked_at = datetime.fromisoformat(review['checked_at'])
        age = datetime.now(UTC) - checked_at
        if not timedelta(0) <= age <= timedelta(hours=24):
            raise ValueError('Rate review outside its permitted window')
    except (KeyError, TypeError, ValueError):
        raise ComparisonRefused('Verify provider pricing within 24 hours of release') from None
    return grant


def _verify_frozen_files(root: Path, packet: dict) -> None:
    roots = {'workspace': root, 'checkout': CHECKOUT}
    inventory = packet['file_commitments']['checkout']
    entries = list(CHECKOUT.rglob('*'))
    if any(path.is_symlink() for path in entries) or {
        path.relative_to(CHECKOUT).as_posix() for path in entries if path.is_file()
    } != set(inventory):
        raise ComparisonRefused('The executable inventory differs from the approved packet')
    for kind, files in packet['file_commitments'].items():
        for path, expected in files.items():
            location = roots[kind] / path
            if location.is_symlink() or checksum(location.read_bytes()) != expected:
                raise ComparisonRefused('A frozen file differs from the approved packet')
    if packet['execution_commitment'] != value_digest(packet['file_commitments']['checkout']):
        raise ComparisonRefused('The executable inventory commitment differs')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    test = modes.add_parser('preflight')
    test.add_argument('sources', type=Path)
    test.add_argument('retained', type=Path)
    test.add_argument('destination', type=Path)
    modes.add_parser('dispatch')
    args = parser.parse_args()
    os.umask(0o077)
    if args.mode == 'preflight':
        report = preflight(args.destination, args.sources, args.retained)
    else:
        report = dispatch(WORKSPACE)
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except ComparisonRefused as error:
        raise SystemExit(str(error)) from None
