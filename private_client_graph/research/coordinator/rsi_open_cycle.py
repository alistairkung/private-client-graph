"""Verify and transfer the unused authority of a paused RSI Analyst cycle."""

from datetime import datetime
import json
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.benchmark_v5.contracts import Key
from private_client_graph.research.benchmark_v5.providers import ProviderResponse
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, locked, put_record, read_record
from private_client_graph.research.retained_inputs import value_digest

from .authority import (
    Budget, ProviderLimits, dispatch_deadline, open_grant, study_ledger,
)
from .context import retained_brief
from .deepseek_reasoning import sealed_reason_completion
from .rsi_campaign_evidence import campaign_history
from .rsi_campaign_replay import replay_team_progress
from .rsi_campaign_turn import research_turn_path
from .rsi_team import TeamState, _team_packet, decode_campaign_reads
from .tool_feedback import ToolValidationError

if TYPE_CHECKING:
    from .authority import StudyPlan
    from .rsi_contracts import OpenCycleContinuation


def continuation(owner: 'StudyPlan') -> 'OpenCycleContinuation | None':
    policy = owner.spec.rsi_study
    campaign = policy.live.campaign if policy and policy.live else None
    return campaign.open_cycle_continuation if campaign else None


def _donor_replay(source: Path, checkout: Path, revision: str) -> dict:
    if (subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=checkout, text=True).strip() != revision
            or subprocess.check_output(['git', 'status', '--porcelain'], cwd=checkout, text=True).strip()):
        raise JournalIntegrityError('Donor replay requires its clean, exact execution checkout')
    script = """
import json, socket, sys
from pathlib import Path
import private_client_graph
from private_client_graph.research.benchmark_v5.protected_rsi import read_rsi_publication
from private_client_graph.research.benchmark_v5.storage import read_record
from private_client_graph.research.coordinator.authority import available, open_grant, provider_available, study_ledger, verify_capacity
from private_client_graph.research.coordinator.rsi_rounds import admitted_runtime
from private_client_graph.research.coordinator.study import verify_study
from private_client_graph.research.retained_inputs import value_digest

def offline(*args, **kwargs):
    raise RuntimeError('Donor verification is provider-free')
socket.socket.connect = socket.socket.connect_ex = socket.create_connection = socket.getaddrinfo = offline
if Path(private_client_graph.__file__).resolve().parents[1] != Path.cwd():
    raise RuntimeError('Donor Python is bound to a different checkout')
root = Path(sys.argv[1])
plan, _ = open_grant(root)
base = study_ledger(root) / 'coordinator'
verify_capacity(root, plan, terminal=True)
campaign = plan.spec.rsi_study.live.campaign
carried = None
if getattr(campaign, 'open_cycle_continuation', None) is not None:
    from private_client_graph.research.coordinator import rsi_open_cycle

    carried = rsi_open_cycle.inherited(base, plan)
    verify_source = rsi_open_cycle.verify_open_cycle

    def verify_canonical_source(*args, **kwargs):
        # A historical verifier compares Python values with deserialized JSON.
        replay = verify_source(*args, **kwargs)
        canonical = json.loads(json.dumps(replay))
        if value_digest(replay) != value_digest(canonical):
            raise RuntimeError('Canonical donor replay changed its sealed identity')
        return canonical

    rsi_open_cycle.verify_open_cycle = verify_canonical_source
report = verify_study(root)
refs = {plan.spec.rsi_study.baseline}
refs.update(row['candidate'] for row in report['campaign']['cycles'] if row['state'] == 'evaluated'
            and row.get('measurement_classification', 'faithful') == 'faithful')
comparators = {}
for sha in sorted(refs):
    runtime = admitted_runtime(root, base, plan, sha)
    previous = carried['comparators'].get(sha) if carried else None
    if previous:
        if previous['runtime'] != runtime.model_dump(mode='json'):
            raise RuntimeError('Inherited comparator differs from its admitted runtime')
        comparators[sha] = previous
        continue
    folder = base / 'fixed-evaluations' / sha
    run = read_record(folder / 'run.json')
    comparators[sha] = {
        'record': run, 'runtime': runtime.model_dump(mode='json'),
        'result': read_record(folder / 'result.json'),
        'binding': read_record(root / run['run_id'] / 'v5-binding.json'),
        'publication': read_rsi_publication(root, run['publication']).model_dump(mode='json'),
    }
limits = provider_available(root, plan)
if limits is None:
    raise RuntimeError('Donor has no provider-specific ceiling')
print(json.dumps({'report': report, 'comparators': comparators, 'providers': limits.model_dump(mode='json'),
                  'budget': available(root, plan).model_dump(mode='json')}))
"""
    result = subprocess.run([str(checkout / '.venv/bin/python'), '-I', '-B', '-c', script, str(source)],
                            cwd=checkout, env={'PATH': '/usr/bin:/bin'}, capture_output=True, text=True,
                            check=False, timeout=180)
    if result.returncode:
        raise JournalIntegrityError('Provider-free verification failed in the donor execution checkout')
    return json.loads(result.stdout)


def donor_manifest(source: Path, checkout: Path, *, recover_reads: bool) -> dict:
    """Replay the donor's measurements and role turns in place without dispatching."""
    from .rsi_workflow import workflow_status

    donor, _ = open_grant(source)
    policy = donor.spec.rsi_study
    if (donor.spec.rsi_runner != 'langgraph'
            or policy is None or policy.live is None or policy.live.campaign is None
            or policy.live.campaign.continuation is not None):
        raise JournalIntegrityError('Open-cycle recovery requires a LangGraph campaign without a coding continuation')
    base = study_ledger(source) / 'coordinator'
    if (base / 'terminal.json').exists():
        raise JournalIntegrityError('Open-cycle recovery requires a paused campaign with no terminal result')
    retained = _donor_replay(source, checkout, donor.revision)
    carried = inherited(base, donor)
    replay = retained['report']
    campaign = replay['campaign']
    cycles = campaign['cycles']
    cycle = len(cycles)
    if (cycle >= policy.live.max_rounds or len(campaign['selections']) != cycle
            or set(replay['rounds']) != {row['round'] for row in cycles}
            or 'fixed_baseline' not in replay):
        raise JournalIntegrityError('The donor must have a settled baseline and no newly committed or unsettled round')
    workflow = workflow_status(source, donor.digest, donor.spec.attempts)
    history = campaign_history(base, donor, cycles)
    team, _, slot = replay_team_progress(source, donor, base, cycle, history, set())
    if (workflow.get('cycle') != cycle or workflow.get('phase') != 'research_analyst'
            or team.phase != 'analysis' or team.direction is None or team.completed
            or (research_turn_path(base, cycle, slot) / 'request.json').exists()):
        raise JournalIntegrityError('The donor is not paused at a settled Analyst boundary')
    observations = dict(team.evidence)
    recovered = _recover_reads(source, base, donor, cycle, slot, history, observations) if recover_reads else {}
    return {
        'comparators': retained['comparators'], 'grant': donor.digest, 'revision': donor.revision,
        'checkpoint': workflow['checkpoint'], 'cycle': cycle,
        'baseline': replay['fixed_baseline'], 'rounds': replay['rounds'], 'promotions': replay['promotions'],
        'implementations': replay.get('rsi_implementations', {}), 'campaign': campaign,
        'direction': team.direction, 'observations': observations, 'recovered_reads': recovered,
        'analyst_recovery_remaining': team.recovery_remaining,
        'donor_turns': {turn.name: checksum((turn / 'outcome.json').read_bytes())
                        for i in range(slot) for turn in (research_turn_path(base, cycle, i),)},
        'budget': retained['budget'], 'providers': retained['providers'],
        'deadline': dispatch_deadline(source, donor).isoformat(),
        'corrections_used': (carried['corrections_used'] if carried else 0)
                            + len(list((base / 'capacity').glob('rsi-live-implementation-repair-*.json'))),
    }


def _recover_reads(source: Path, base: Path, donor: 'StudyPlan', cycle: int, slot: int, history: dict,
                   observations: dict) -> dict:
    policy = donor.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    active = policy.live.campaign.model_copy(update={'research_tool_policy': 'read-batch-v1'})
    live = policy.live.model_copy(update={'campaign': active})
    read_plan = donor.model_copy(update={'spec': donor.spec.model_copy(update={
        'rsi_study': policy.model_copy(update={'live': live})})})
    team = TeamState(active.team, phase='analysis', evidence=observations)
    application = retained_brief(base / 'brief.json', policy)
    recovered: dict = {}
    for index in range(slot):
        turn = research_turn_path(base, cycle, index)
        outcome = read_record(turn / 'outcome.json')
        reply = turn / 'response.json'
        if outcome['status'] != 'rejected' or not reply.is_file():
            continue
        response = ProviderResponse.model_validate(read_record(reply))
        if not isinstance(response.tool_calls, list) or not response.tool_calls or any(
            not isinstance(call, dict) or not isinstance(call.get('function'), dict)
            or call['function'].get('name') != 'read_team_evidence' for call in response.tool_calls):
            continue
        _, receipt = sealed_reason_completion(source, turn, response)
        packet = _team_packet(read_plan, team, history, application, {})
        try:
            result = decode_campaign_reads(read_plan, team, history, application, packet, response)
        except ToolValidationError:
            continue
        assert result is not None
        result = result['result']
        for observation in result.get('observations', (result,)):
            handle = observation['evidence']
            if handle not in observations:
                observations[handle] = observation
                recovered[handle] = {'turn': turn.name, 'completion': receipt,
                                     'original_outcome': checksum((turn / 'outcome.json').read_bytes())}
    return recovered


def verify_open_cycle(owner: 'StudyPlan', *, authorized_at: datetime | None = None) -> dict:
    profile = continuation(owner)
    assert profile is not None
    current = owner.spec.rsi_study
    assert current and current.live and current.live.campaign
    source = profile.source_root
    root = current.live.campaign.root
    if (source != source.resolve() or not source.is_dir() or source.stat().st_mode & 0o077
            or source.parent.stat().st_mode & 0o077
            or source == root or source in root.parents or root in source.parents):
        raise JournalIntegrityError('Open-cycle recovery requires a separate private donor study')
    donor, _ = open_grant(source)
    policy = donor.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    manifest = donor_manifest(source, profile.source_execution, recover_reads=profile.recover_rejected_reads)
    if (profile.source_grant != donor.digest or profile.source_seal != value_digest(manifest)
            or owner.revision == donor.revision or owner.rsi_runtime != donor.rsi_runtime
            or owner.route.model_copy(update={'timeout_seconds': donor.route.timeout_seconds}) != donor.route):
        raise JournalIntegrityError('Open-cycle recovery changed the sealed donor or trusted native runtime')
    campaign = current.live.campaign
    prior = policy.live.campaign
    if (campaign.research_tool_policy != 'read-batch-v1'
            or campaign.model_copy(update={'open_cycle_continuation': prior.open_cycle_continuation, 'root': prior.root,
                                          'research_tool_policy': prior.research_tool_policy}) != prior
            or current.live.model_copy(update={'campaign': prior}) != policy.live
            or current.model_copy(update={'live': policy.live}) != policy
            or owner.spec.model_copy(update={'rsi_study': policy,
                'attempts': donor.spec.attempts, 'max_usd': donor.spec.max_usd,
                'provider_limits': donor.spec.provider_limits,
                'rsi_reasoning': donor.spec.rsi_reasoning,
                'dispatch_window_seconds': donor.spec.dispatch_window_seconds}) != donor.spec):
        raise JournalIntegrityError('Continuation changed the scientific, runtime or rolling-funding commitments')
    limits = ProviderLimits.model_validate(manifest['providers'])
    if (not owner.spec.budget.fits(Budget.model_validate(manifest['budget'])) or owner.spec.provider_limits is None
            or not owner.spec.provider_limits.fits(limits)):
        raise JournalIntegrityError('Continuation exceeds the unspent donor authority')
    if authorized_at is not None:
        from .authority import _resolved_deadline

        if _resolved_deadline(owner.spec, authorized_at) > dispatch_deadline(source, donor):
            raise JournalIntegrityError('Continuation exceeds the original dispatch deadline')
    claim = study_ledger(source) / 'coordinator' / 'cancel.json'
    if claim.exists() and read_record(claim) != transfer_record(owner):
        raise JournalIntegrityError('The donor was stopped or transferred under different authority')
    return manifest


def transfer_record(owner: 'StudyPlan') -> dict:
    return {'reason': 'owner_cancelled', 'operator_intervention': 'open_cycle_authority_transfer',
            'replacement_grant': owner.digest}


def claim_open_cycle(owner: 'StudyPlan', authorized_at: datetime) -> dict:
    profile = continuation(owner)
    assert profile
    base = study_ledger(profile.source_root) / 'coordinator'
    try:
        with locked(base / '.worker.lock', blocking=False):
            manifest = verify_open_cycle(owner, authorized_at=authorized_at)
            # The old execution revision already honors this native dispatch fence.
            put_record(base / 'cancel.json', transfer_record(owner))
            return manifest
    except BlockingIOError as error:
        raise JournalIntegrityError('Pause the donor worker before transferring its remaining authority') from error


def inherited(base: Path, owner: 'StudyPlan') -> dict | None:
    profile = continuation(owner)
    if profile is None:
        return None
    data = read_record(base / 'open-cycle-source.json')
    source = study_ledger(profile.source_root) / 'coordinator'
    if (value_digest(data) != profile.source_seal
            or read_record(source / 'cancel.json') != transfer_record(owner)):
        raise JournalIntegrityError('Open-cycle custody lacks the exact donor transfer')
    return data


def _sealed_donors(base: Path, owner: 'StudyPlan'):
    while profile := continuation(owner):
        carried = inherited(base, owner)
        assert carried is not None
        owner, _ = open_grant(profile.source_root)
        if owner.digest != profile.source_grant or owner.digest != carried['grant']:
            raise JournalIntegrityError('Open-cycle custody changed its donor grant')
        base = study_ledger(profile.source_root) / 'coordinator'
        yield owner, base, carried


def inherited_round_directory(base: Path, owner: 'StudyPlan', identity: str) -> Path:
    """Follow sealed custody to the study that originally executed the round."""
    original = base
    for _, donor_base, carried in _sealed_donors(base, owner):
        if identity not in carried['rounds']:
            break
        original = donor_base
    return original


def inherited_comparator_grant(root: Path, owner: 'StudyPlan', candidate: str,
                               comparator: dict, publication_grant: str) -> bool:
    """Require the same sealed comparator along the chain to its original grant."""
    for donor, _, carried in _sealed_donors(study_ledger(root) / 'coordinator', owner):
        if carried['comparators'].get(candidate) != comparator:
            return False
        if donor.digest == publication_grant:
            return True
    return False


def inherited_run(root: Path, identity: str) -> dict | None:
    """Expose only a verified, eligible inherited comparator, never a treatment."""
    identity = TypeAdapter(Key).validate_python(identity)
    if (root / identity / 'v5-binding.json').is_file() or not (root / 'live-task.json').is_file():
        return None
    base = study_ledger(root) / 'coordinator'
    if not (base / 'open-cycle-source.json').is_file():
        return None
    owner, _ = open_grant(root)
    carried = inherited(base, owner)
    assert carried is not None
    return next((item for item in carried['comparators'].values() if item['record']['run_id'] == identity), None)


def inherited_comparator(root: Path, owner: 'StudyPlan', candidate: str) -> dict | None:
    if continuation(owner) is None:
        return None
    carried = inherited(study_ledger(root) / 'coordinator', owner)
    assert carried is not None
    return carried['comparators'].get(candidate)
