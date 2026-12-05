"""Protected capacity for work required to settle a fixed-development campaign."""

from pathlib import Path

from private_client_graph.rsi.git_store import git
from private_client_graph.rsi.test_authority import check_baseline

from .authority import Budget, StudyPlan, implementation_budget
from .deepseek_reasoning import DIRECT_PROFILE
from .rsi_acceptance import live_acceptance
from .rsi_contracts import RsiStudyPolicy
from .rsi_live_fixed import architecture_budget, treatment_window


def reasoning_budget(owner: StudyPlan, calls: int) -> Budget:
    return Budget(attempts=calls, usd=calls * owner.route.reservation)


def experiment_budget(owner: StudyPlan) -> Budget:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    return (implementation_budget(policy.implementation_attempts, policy.coding_profile)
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
    return campaign.continuation.decision_requests if campaign.continuation else campaign.team.total


def cycle_seconds(owner: StudyPlan) -> int:
    policy = owner.spec.rsi_study
    assert policy and policy.live and policy.live.campaign
    return experiment_seconds(owner) + research_calls(owner) * owner.route.timeout_seconds


def verify_campaign_terms(owner: StudyPlan) -> None:
    spec = owner.spec
    policy = spec.rsi_study
    assert policy and policy.live and policy.live.campaign and spec.provider_limits
    if policy.live.campaign.root.resolve() != policy.live.campaign.root:
        raise ValueError('The campaign execution root must be canonical')
    if (spec.reasoning_profile != DIRECT_PROFILE or policy.coding_profile not in ('compacting-v1', 'progress-v1', 'progress-v2', 'native-v1')
            or spec.provider_limits.openrouter != 0):
        raise ValueError('A campaign requires direct DeepSeek and the sealed compacting runtime')
    if policy.live.campaign.continuation and (policy.coding_profile not in ('progress-v1', 'progress-v2')
                                              or policy.implementation_attempts < 12):
        raise ValueError('Campaign coding continuation needs the progress profile and a protected implementation window')
    baseline_window = policy.live.evaluation_seconds * (1 if policy.live.campaign.continuation else 2)
    if spec.dispatch_window_seconds is None or spec.dispatch_window_seconds <= cycle_seconds(owner) + baseline_window:
        raise ValueError('The campaign window must protect cold baseline and one complete research cycle')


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
    check_baseline(repo, live_acceptance(policy))
