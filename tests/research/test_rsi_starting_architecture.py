import json

import pytest

from private_client_graph.research.artifacts import checksum
from private_client_graph.research.coordinator.rsi_campaign_budget import verify_candidate_custody
from private_client_graph.research.coordinator.rsi_contracts import (
    CampaignPolicy, LiveFixedPolicy, RsiStudyPolicy, StandingRequirements, TeamAllowance,
)
from private_client_graph.rsi.git_store import git

from test_coordinator_rsi_implementation import _owner_grant


def test_new_campaign_requires_an_explicit_isolated_starting_seal(tmp_path):
    tmp_path = tmp_path.resolve()
    template = _owner_grant(tmp_path)
    assert template.test_authority is not None
    root = tmp_path / 'study'
    acceptance = tmp_path / 'acceptance.json'
    acceptance.write_text(json.dumps(template.test_authority.model_dump(mode='json')['acceptance']))
    acceptance.chmod(0o600)
    live = LiveFixedPolicy(acceptance_file=acceptance, acceptance_sha256=checksum(acceptance.read_bytes()),
        judge_calls_per_architecture=8, evaluation_seconds=60, max_rounds=1,
        campaign=CampaignPolicy(root=root,
            team=TeamAllowance(direction=2, analysis=3, design=3, selection=3, recovery=2),
            implementation_recoveries=1, review_requests=2, interpretation_requests=2))
    fields = dict(mode='fixed', repository=template.repository, baseline=template.request.parent,
                  baseline_tree=template.parent_tree, image=template.image, regression_tests=3,
                  implementation_attempts=2, fixed_snapshot='3' * 64, live=live,
                  standing=StandingRequirements(graph_f1=0, evidence_adjusted_f1=0, maximum_unavailable=0))

    with pytest.raises(ValueError, match='owner-authorized seal'):
        RsiStudyPolicy(**fields)
    policy = RsiStudyPolicy(**fields, starting_architecture='owner-sealed-v1')
    verify_candidate_custody(root, policy)

    git(template.repository, 'commit-tree', template.parent_tree, '-m', 'unrelated object')
    with pytest.raises(ValueError, match='unreachable Git objects'):
        verify_candidate_custody(root, policy)
