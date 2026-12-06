"""Project the role team's evidence from authorized fixed development custody."""

from pathlib import PurePosixPath
from subprocess import CalledProcessError
from typing import TYPE_CHECKING

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError
from private_client_graph.rsi.git_store import git

from .authority import StudyPlan, open_grant, study_ledger
from .context import bounded
from .rsi_continuation import ContinuationRead, inspect_retained_context
from .rsi_rounds import admitted_runtime

if TYPE_CHECKING:
    from .rsi_team import TeamState


def catalogue(history: dict, application: dict) -> dict[str, tuple[str, str]]:
    if 'campaign' in history:
        from .rsi_campaign_evidence import evidence_catalogue

        return evidence_catalogue(history, application.get('domain_documents', {}))
    return {
        'comparison': ('round', history['completed_round']),
        'candidate-patch': ('patch', history['completed_round']),
        **{f'round-{key}': ('round', key) for key in history['rounds'] if key != history['completed_round']},
        **{f'case-{key}': ('case', key) for key in history['cases']},
        **{f'notebook-{key}': ('observation', key) for key in history['observations']},
        **{f'code-{index}': ('code', path) for index, path in enumerate(application['application_paths'])},
        **{f'candidate-code-{index}': ('candidate_code', path)
           for index, path in enumerate(application['application_paths'])},
    }


def paired_roster_summary(history: dict) -> dict:
    return {
        f'case-{key}': {arm: {
            field: value for field, value in evidence.items() if field == 'delivery' or field.endswith('_count')
        } for arm, evidence in pair.items()}
        for key, pair in history['cases'].items()
    }


def read_team_evidence(plan: StudyPlan, history: dict, catalog: dict[str, tuple[str, str]], handle: str) -> dict:
    if handle not in catalog:
        raise ValueError('Choose an evidence handle listed in the current packet')
    section, reference = catalog[handle]
    if 'campaign' in history:
        from .rsi_campaign_evidence import read_evidence

        value = read_evidence(plan, history, section, reference)
        if section == 'discovery_document':
            return {'evidence': handle, 'observation': value, 'document': True}
        return {'evidence': handle, 'observation': bounded(value, 8500)}
    if section in ('code', 'candidate_code'):
        value = _sealed_code(plan, history, section, reference)
    elif section == 'patch':
        completed = history['rounds'][reference]['completed_recovery']
        value = {'candidate': completed['admission']['candidate'], 'patch': completed['patch']}
    else:
        if section == 'round':
            request = ContinuationRead(section='round', reference=reference)
        elif section == 'case':
            request = ContinuationRead(section='case', reference=reference)
        else:
            request = ContinuationRead(section='observation', reference=reference)
        value = inspect_retained_context(history, request)['observation']
    return {'evidence': handle, 'observation': bounded(value, 8500)}


def _sealed_code(plan: StudyPlan, history: dict, section: str, reference: str) -> dict:
    path = PurePosixPath(reference)
    if (path.as_posix() != reference or '..' in path.parts
            or not (reference == 'README.md' or reference.startswith(('docs/', 'private_client_graph/')))):
        raise JournalIntegrityError('Application reference is outside the sealed study architectures')
    policy = plan.spec.rsi_study
    assert policy and policy.live and policy.live.baseline_recovery
    repository, revision = policy.repository, policy.baseline
    if section == 'candidate_code':
        prior, _ = open_grant(policy.live.baseline_recovery.source_root)
        if policy.live.decision_continuation and policy.live.decision_continuation.resume_team_handoff:
            failed = prior.spec.rsi_study
            assert failed and failed.live and failed.live.baseline_recovery
            prior, _ = open_grant(failed.live.baseline_recovery.source_root)
        donor = prior.spec.rsi_study
        assert donor and donor.live and donor.live.baseline_recovery
        source = donor.live.baseline_recovery.source_root
        recovered, _ = open_grant(source)
        assert recovered.spec.rsi_study
        repository = recovered.spec.rsi_study.repository
        admission = history['rounds'][history['completed_round']]['completed_recovery']['admission']
        revision = admission['candidate']
        admitted_runtime(source, study_ledger(source) / 'coordinator', recovered, revision)
        tree = git(repository, 'rev-parse', f'{revision}^{{tree}}').decode().strip()
        if tree != admission['tree']:
            raise JournalIntegrityError('Completed candidate code differs from the trusted admission')
    try:
        content = git(repository, 'show', f'{revision}:{reference}').decode()
    except (CalledProcessError, UnicodeDecodeError):
        raise ValueError('That file is absent from the selected sealed architecture. Use another available handle.') from None
    return {'path': reference, 'revision': revision, 'excerpt': content[:7000]}


def handoff_handles(analysis: dict | None) -> set[str]:
    if analysis is None:
        return set()
    return {handle for field in ('facts', 'recurring_patterns', 'mechanisms')
            for row in analysis[field] for handle in row['evidence']}


def visible_handles(team: 'TeamState', history: dict) -> set[str]:
    inherited_cases = {f"case-{row['arguments']['reference']}" for row in history['checkpoint_reads']
                       if row['arguments']['section'] == 'case'}
    shown = {'comparison'} if 'campaign' in history else {'comparison', 'candidate-patch'}
    visible = {*shown, *inherited_cases, *team.evidence, *handoff_handles(team.analysis)}
    visible.update(f'round-{key}' for key in history['rounds'] if key != history['completed_round'])
    visible.update(f'rfi-{key}' for key in history.get('implementation_rfis', {}))
    if team.phase == 'analysis':
        visible.update(f'case-{key}' for key in history['cases'])
    if team.phase == 'selection' and team.design:
        visible.update(handle for row in team.design['proposals'] for handle in row['evidence'])
    return visible
