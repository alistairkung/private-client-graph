"""Run and replay read-only coding inquiries before scientific commitment."""

from pathlib import Path, PurePosixPath
from subprocess import CalledProcessError
from typing import TYPE_CHECKING

from private_client_graph.research.benchmark_v5.providers import Packet, ProviderResponse
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record
from private_client_graph.rsi.contracts import CodingResources, ImplementationRequest
from private_client_graph.rsi.git_store import git

from .authority import StudyPlan, rsi_protection, study_implementation_budget
from .deepseek_reasoning import sealed_reason_completion, verify_reason_request
from .rsi_campaign_budget import experiment_budget, investigation_budget, reasoning_budget
from .rsi_campaign_turn import research_turn_path
from .rsi_contracts import RsiImplementationGrant
from .rsi_implementation import dispatch_implementation, implementation_job, verify_implementation
from .rsi_rounds import admitted_runtime
from .rsi_team import TeamState, _decode_team, architecture_inquiry
from .rsi_team_contracts import ArchitectureInquiry

if TYPE_CHECKING:
    from .study import Study


def investigation_key(turn: Path) -> str:
    return f'rsi-investigation-{turn.name}'


def _grant(owner: StudyPlan, inquiry: dict) -> RsiImplementationGrant:
    policy = owner.spec.rsi_study
    assert policy and policy.collaboration
    terms = policy.collaboration
    tree = git(policy.repository, 'rev-parse', f"{inquiry['parent']}^{{tree}}").decode().strip()
    request = ImplementationRequest(
        parent=inquiry['parent'], intervention=inquiry['specification'], acceptance=tuple(inquiry['acceptance']),
        investigation=True, investigation_question=inquiry['question'], expanded_context=True, research_feedback=True,
        research_mode=policy.research_mode,
        model='rsi/deepseek-v4-pro', harness=policy.coding_harness, coding_profile='native-v1',
        coding_request_limit=terms.investigation_requests,
        resources=CodingResources(seconds=terms.investigation_seconds, substituted_calls=0),
    )
    return RsiImplementationGrant(repository=policy.repository, parent_tree=tree, image=policy.image,
                                  request=request, attempts=terms.investigation_requests)


def verify_investigation_authority(root: Path, base: Path, owner: StudyPlan, key: str, digest: str) -> None:
    """Bind the operation to an accepted, verified Coordinator action and the committed checkout."""
    policy = owner.spec.rsi_study
    if not (policy and policy.live and policy.live.campaign and policy.collaboration):
        raise JournalIntegrityError('Architecture investigation is outside the owner campaign authority')
    identity = read_record(base / key / 'inquiry.json')
    cycle, slot, ordinal = (identity[field] for field in ('cycle', 'slot', 'ordinal'))
    if (type(cycle) is not int or not 0 <= cycle < policy.live.max_rounds
            or type(slot) is not int or not 0 <= slot < policy.live.campaign.team.total
            or type(ordinal) is not int or not 1 <= ordinal <= policy.collaboration.investigations_per_round):
        raise JournalIntegrityError('Architecture investigation exceeds its authorized campaign position')
    turn = research_turn_path(base, cycle, slot)
    if key != investigation_key(turn):
        raise JournalIntegrityError('Architecture investigation identity differs from its Coordinator turn')
    for previous in (base / 'capacity').glob('rsi-investigation-*.json'):
        if previous.stem == key:
            continue
        assigned = read_record(base / previous.stem / 'inquiry.json')
        if assigned['cycle'] == cycle and assigned['ordinal'] == ordinal:
            raise JournalIntegrityError('Architecture investigation authority was already assigned')
    packet = Packet.model_validate(read_record(turn / 'request.json'))
    verify_reason_request(turn, packet)
    response = ProviderResponse.model_validate(read_record(turn / 'response.json'))
    sealed_reason_completion(root, turn, response)
    name, action = _decode_team(packet, response)
    if name != 'investigate_intervention' or not isinstance(action, ArchitectureInquiry):
        raise JournalIntegrityError('The Coordinator did not authorize this architecture inquiry')
    inquiry = architecture_inquiry(packet.payload['advisory_proposals'], action)
    outcome = read_record(turn / 'outcome.json')
    if outcome != {'status': 'accepted', 'team_phase': 'selection', 'tool': name,
                   'arguments': action.model_dump(mode='json'), 'result': inquiry}:
        raise JournalIntegrityError('Architecture investigation differs from the verified Coordinator action')
    job = implementation_job(base, owner, key)
    if job.grant != _grant(owner, inquiry) or job.commitment != digest:
        raise JournalIntegrityError('Architecture investigation differs from its question or sealed parent')


def complete_investigation(study: 'Study', cycle: int, slot: int, team: TeamState, inquiry: dict) -> None:
    base, owner = study.directory, study.plan
    turn = research_turn_path(base, cycle, slot)
    key = investigation_key(turn)
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign and policy.collaboration and study.rsi_transport
    admitted_runtime(study.root, base, owner, inquiry['parent'])
    put_record(base / key / 'inquiry.json', {'cycle': cycle, 'slot': slot, 'ordinal': team.investigations})
    put_record(base / key / 'grant.json', _grant(owner, inquiry).model_dump(mode='json'))
    protected = (experiment_budget(owner)
                 + reasoning_budget(owner, policy.live.campaign.team.total - slot - 1)
                 + investigation_budget(owner, policy.collaboration.investigations_per_round - team.investigations))
    dispatch_implementation(study.root, base, owner, study.rsi_transport, key=key, protected=protected,
                            protected_providers=rsi_protection(owner, protected, study_implementation_budget(policy)),
                            check_dispatch=study.check_dispatch)


def retained_investigation(root: Path, base: Path, owner: StudyPlan, turn: Path, inquiry: dict) -> dict | None:
    key = investigation_key(turn)
    if not (base / key / 'result.json').exists():
        return None
    result = verify_implementation(root, base, owner, key=key)
    admission = result.implementation
    receipt = admission.architecture_report if admission else None
    report = receipt.finding if receipt else admission.rfi if admission else None
    state = 'unavailable'
    if report is not None:
        policy = owner.spec.rsi_study
        assert policy
        state = 'ready' if report.can_continue else 'objection'
        if not all(_observable(policy.repository, inquiry['parent'], row.path, row.line) for row in report.evidence):
            state = 'unverifiable_references'
    exchange = {'question': inquiry['question'], 'state': state,
                'finding': report.model_dump(mode='json') if report and state != 'unverifiable_references' else None}
    if receipt:
        exchange['receipt'] = receipt.model_dump(mode='json', exclude={'finding'})
    if state == 'unverifiable_references':
        exchange['correction'] = 'Request supporting file paths and line numbers in the sealed parent.'
    elif state == 'unavailable':
        exchange['correction'] = 'No verified structured finding was delivered. Request a focused follow-up if useful.'
    return exchange


def _observable(repository: Path, parent: str, path: str, line: int) -> bool:
    relative = PurePosixPath(path)
    if (relative.is_absolute() or path != relative.as_posix() or not path.startswith(('private_client_graph/', 'tests/'))
            or any(part.startswith('.') for part in relative.parts)
            or path.startswith(('private_client_graph/research/', 'private_client_graph/rsi/'))):
        return False
    try:
        return line <= len(git(repository, 'show', f'{parent}:{path}').splitlines())
    except CalledProcessError:
        return False
