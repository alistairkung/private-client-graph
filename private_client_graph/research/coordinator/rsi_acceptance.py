"""Owner-controlled acceptance data for live RSI implementation admission."""

from pydantic import TypeAdapter

from private_client_graph.research.artifacts import checksum
from private_client_graph.rsi.test_authority import AcceptanceScenario, ScenarioKey, TestAuthority

from .rsi_contracts import RsiStudyPolicy


def live_acceptance(policy: RsiStudyPolicy) -> TestAuthority:
    live = policy.live
    if live is None:
        raise ValueError('Specify the independently controlled acceptance manifest')
    path = live.acceptance_file
    repository = policy.repository.resolve()
    if path.resolve() != path or path.is_relative_to(repository) or path.stat().st_mode & 0o077:
        raise ValueError('Acceptance requires a private owner-side file outside candidate checkout')
    raw = path.read_bytes()
    if checksum(raw) != live.acceptance_sha256:
        raise ValueError('Acceptance manifest differs from its approved digest')
    scenarios = TypeAdapter(dict[ScenarioKey, AcceptanceScenario]).validate_json(raw)
    return TestAuthority(baseline=policy.baseline, baseline_tree=policy.baseline_tree,
                         regression_tests=policy.regression_tests, acceptance=scenarios)
