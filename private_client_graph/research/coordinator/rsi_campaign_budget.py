"""Protected capacity for work required to settle a fixed-development campaign."""

from pathlib import Path

from private_client_graph.rsi.git_store import git
from private_client_graph.rsi.test_authority import check_baseline

from .authority import Budget, StudyPlan, graph_budget, study_implementation_budget
from .deepseek_reasoning import DIRECT_PROFILE
from .rsi_acceptance import live_acceptance
from .rsi_contracts import RsiStudyPolicy
from .rsi_discovery import verify_discovery_documents
from .rsi_live_fixed import architecture_budget, treatment_window


def reasoning_budget(owner: StudyPlan, calls: int) -> Budget:
    return Budget(attempts=calls, usd=calls * owner.route.reservation)


def investigation_budget(owner: StudyPlan, count: int) -> Budget:
    policy = owner.spec.rsi_study
    terms = policy.collaboration if policy else None
    if terms is None:
        return Budget()
    return Budget(attempts=terms.investigation_requests * count, usd=terms.investigation_usd * count)


def experiment_budget(owner: StudyPlan) -> Budget:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    return (study_implementation_budget(policy) + graph_budget(policy.live.campaign.development_requests)
            + architecture_budget(owner) + reasoning_budget(owner, policy.live.campaign.review_requests)
            + owner.interpretation)


def experiment_seconds(owner: StudyPlan) -> int:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    campaign = policy.live.campaign
    return treatment_window(owner) + (campaign.review_requests + campaign.interpretation_requests) * owner.route.timeout_seconds


def research_calls(owner: StudyPlan) -> int:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    campaign = policy.live.campaign
    if campaign.continuation:
        return campaign.continuation.decision_requests
    profile = campaign.open_cycle_continuation
    extra_analysis = max(0, profile.analyst_turns - campaign.team.analysis) if profile else 0
    return campaign.team.total + extra_analysis


def cycle_seconds(owner: StudyPlan) -> int:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    terms = policy.collaboration
    investigation_seconds = terms.investigations_per_round * terms.investigation_seconds if terms else 0
    return experiment_seconds(owner) + research_calls(owner) * owner.route.timeout_seconds + investigation_seconds


def verify_campaign_terms(owner: StudyPlan) -> None:
    spec = owner.spec
    policy = spec.rsi_study
    assert policy and policy.live and policy.live.campaign and spec.provider_limits
    if policy.live.campaign.root.resolve() != policy.live.campaign.root:
        raise ValueError('The campaign execution root must be canonical')
    if (spec.reasoning_profile != DIRECT_PROFILE
            or policy.coding_profile not in ('compacting-v1', 'progress-v1', 'progress-v2', 'native-v1')):
        raise ValueError('A campaign requires direct DeepSeek research and the sealed coding runtime')
    if policy.live.campaign.development_requests and not (
            policy.is_architecture_discovery and policy.coding_harness == 'opencode'
            and policy.coding_profile == 'native-v1' and spec.rolling_funding is not None):
        raise ValueError('Development model use requires OpenCode native-v1 discovery with rolling funding')
    if policy.uses_frontier_coding:
        if spec.rolling_funding is None or spec.provider_limits.openrouter <= 0:
            raise ValueError('Frontier coding requires an explicit OpenRouter ceiling and a rolling wallet')
    elif spec.provider_limits.openrouter != 0:
        raise ValueError('An all-DeepSeek campaign cannot authorize OpenRouter spending')
    if policy.live.campaign.continuation and (policy.coding_profile not in ('progress-v1', 'progress-v2')
                                              or policy.implementation_attempts < 12):
        raise ValueError('Campaign coding continuation needs the progress profile and a protected implementation window')
    campaign = policy.live.campaign
    baseline_window = 0 if campaign.open_cycle_continuation else (
        policy.live.evaluation_seconds * (1 if campaign.continuation else 2)
    )
    required_window = cycle_seconds(owner)
    if policy.collaboration and not (spec.rsi_reasoning and spec.rsi_reasoning.rolling_campaign_window):
        required_window *= policy.live.max_rounds
        required_window += experiment_seconds(owner) * policy.live.campaign.implementation_recoveries
    if spec.dispatch_window_seconds is None or spec.dispatch_window_seconds <= required_window + baseline_window:
        raise ValueError('The campaign window must protect cold baseline and the required research and recovery window')


def verify_candidate_custody(root: Path, policy: RsiStudyPolicy) -> None:
    """Authorize only a fresh checkout containing the starting architecture."""
    repo = policy.repository
    from .authority import REPOSITORY

    private_roots = (REPOSITORY.resolve(), root.resolve())
    if (repo.resolve() != repo or (repo / '.git').resolve() != repo / '.git'
            or any(repo.is_relative_to(path) or path.is_relative_to(repo) for path in private_roots)
            or Path(git(repo, 'rev-parse', '--show-toplevel').decode().strip()) != repo
            or Path(git(repo, 'rev-parse', '--path-format=absolute', '--git-common-dir').decode().strip()) != repo / '.git'
            or git(repo, 'remote').strip() or git(repo, 'status', '--porcelain').strip()):
        raise ValueError('A campaign needs a clean isolated candidate checkout outside trusted study custody')
    refs = git(repo, 'for-each-ref', '--format=%(objectname)').decode().splitlines()
    if set(refs) != {policy.baseline} or git(repo, 'rev-parse', 'HEAD').decode().strip() != policy.baseline:
        raise ValueError('A fresh campaign candidate checkout may reference only the sealed starting architecture')
    if policy.starting_architecture:
        alternates = repo / '.git/objects/info/alternates'
        if (alternates.exists() or alternates.is_symlink()
                or git(repo, 'rev-parse', '--is-shallow-repository').strip() != b'false'
                or git(repo, 'rev-list', '--parents', '-n', '1', policy.baseline).decode().split() != [policy.baseline]):
            raise ValueError('An owner-sealed starting architecture must be a self-contained root commit')
        if git(repo, 'fsck', '--full', '--no-reflogs', '--unreachable', '--no-progress').strip():
            raise ValueError('The starting architecture checkout contains unreachable Git objects')
    check_baseline(repo, live_acceptance(policy))
    if policy.is_architecture_discovery:
        verify_discovery_documents(policy)
