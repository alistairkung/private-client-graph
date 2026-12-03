"""Bind the reviewed Workbench policy to the four owner-authorized remainders."""
import json
import subprocess

from private_client_graph.research.artifacts import Bundle, checksum
from private_client_graph.research.fixtures import ROOT
from private_client_graph.research.live_accounting import plan_digest
from private_client_graph.research.retained_graph import canary_digest
from private_client_graph.research.retained_graph_plan import RetainedGraphPlan
from private_client_graph.research.runner import validate_environment

APPROVED_DRAFT_SHA256 = 'eb0c0da316b737b8b0bc7774a959463a68d5be3301847358fca32bdfbfa05947'


def remainder_binding(bundle: Bundle) -> dict:
    """Verify the frozen Run and sealed canary before binding continuation authority."""
    from .planning import execution_code_digest

    plan = bundle.plan
    if not isinstance(plan, RetainedGraphPlan) or plan.admission is None:
        raise ValueError('Research continuation requires an admitted Hybrid Run')
    draft = _approved_draft(bundle)
    digest = plan_digest(bundle)
    matching = [row for row in draft['runs'] if row['run']['id'] == bundle.path.name]
    if len(matching) != 1:
        raise ValueError('Run is outside the approved Hybrid remainder')
    item, = matching
    run = item['run']
    sealed = canary_digest(bundle)
    if (run['plan_digest'] != digest or run['parent'] != plan.parent_run_id or run['treatment'] != plan.capability
            or item['sealed_canary_digest'] != sealed or draft['proposal_sha256'] != plan.admission.proposal_digest
            or draft['frozen_graph_executable_revision'] != plan.admission.revision):
        raise ValueError('Hybrid remainder differs from the approved Run or sealed canary')
    authority = item['requested_authority']
    slots = plan.phase_slots('remainder')
    if (authority['maximum_attempts'], authority['maximum_usd'], authority['frozen_shared_task_cap']) != (
            len(slots), str(plan.maximum_usd(slots)), plan.admission.remainder_task_cap):
        raise ValueError('Hybrid remainder limits differ from reviewed authority')
    validate_environment(bundle)
    revision = _checked_revision(plan.admission.revision)
    code_digest = execution_code_digest()
    release_digest = _require_reviewed_release(bundle, revision, code_digest)
    reason = draft['research_only_override']
    return {'draft_sha256': APPROVED_DRAFT_SHA256, 'phase': 'remainder', 'plan_digest': digest,
            'run_id': bundle.path.name, 'canary_digest': sealed, 'purpose': reason['purpose'],
            'canary_verdict': reason['pruning_canary_verdict'] if plan.capability == 'hybrid-pruning'
            else reason['completeness_canary_verdict'], 'canary_unavailable': item['newly_unavailable_in_canary'],
            'original_revision': plan.admission.revision, 'execution_revision': revision,
            'execution_code_digest': code_digest, 'reviewed_release_sha256': release_digest, 'attempt_ceiling': len(slots),
            'usd_ceiling': authority['maximum_usd'], 'task_ceiling': plan.admission.remainder_task_cap}


def _approved_draft(bundle: Bundle) -> dict:
    path = bundle.path.parent / 'hybrid-remainder-approval-draft.json'
    if not path.is_file() or path.is_symlink():
        raise ValueError('The approved Hybrid remainder draft is required')
    raw = path.read_bytes()
    if checksum(raw) != APPROVED_DRAFT_SHA256:
        raise ValueError('Hybrid remainder draft digest differs from owner authority')
    return json.loads(raw)


def _require_reviewed_release(bundle: Bundle, revision: str, code_digest: str) -> str:
    path = bundle.path.parent / 'hybrid-remainder-release.json'
    if not path.is_file() or path.is_symlink():
        raise ValueError('The sealed reviewed Hybrid release is required')
    raw = path.read_bytes()
    release = json.loads(raw)
    if (release['draft_sha256'], release['revision'], release['workbench_code_sha256']) != (
            APPROVED_DRAFT_SHA256, revision, code_digest) or not (
                release['architecture_review_passed'] is True and release['standards_review_passed'] is True
                and type(release['required_check_id']) is int and release['required_check_id'] > 0):
        raise ValueError('Hybrid executable differs from the independently reviewed release')
    return checksum(raw)


def _checked_revision(original: str) -> str:
    def git(*args: str) -> str:
        return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()

    current = git('rev-parse', 'HEAD')
    if git('status', '--porcelain') or subprocess.run(
            ['git', 'merge-base', '--is-ancestor', original, current], cwd=ROOT, check=False).returncode:
        raise ValueError('Hybrid continuation requires a clean committed successor to the frozen revision')
    return current
