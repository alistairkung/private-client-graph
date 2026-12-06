"""Bounded Coordinator views of the repository and approved development artifacts."""

from copy import deepcopy
from pathlib import Path, PurePosixPath
import subprocess
from typing import Any

from pydantic import Field

from private_client_graph.research.benchmark_v5.providers import Packet, input_fits, packet_wire_input
from private_client_graph.research.benchmark_v5.retained_case import case_with_custody
from private_client_graph.research.benchmark_v5.contracts import CaseResult, Contract, Key
from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError, put_record, read_record

from private_client_graph.research.benchmark_v5.snapshot import load_cases
from private_client_graph.rsi.git_store import git

from .authority import REPOSITORY
from .contracts import Cohort, InspectDocument, RoundRef, Slot
from .history import inspect_retained_history
from .rsi_contracts import FixedCase, RsiStudyPolicy
from .rsi_diagnostics import case_failure_evidence
from .rsi_discovery import DOCUMENTS, sealed_brief
from .rsi_rounds import admitted_runtime
from .study import Study
from .tool_feedback import ToolValidationError


BRIEF = (
    'README.md', 'GLOSSARY.md', 'docs/agent_architectures/README.md', 'docs/workflows/agent-designs.md',
    'docs/evaluation-methodology.md', 'docs/workflows/benchmark-v5.md',
    'docs/agent_architectures/parallel-discovery.md', 'docs/agent_architectures/parallel-discovery-reflector.md',
    'docs/agent_architectures/reflector-no-echo-ablation.md',
    'docs/agent_architectures/hybrid-child-experiments.md',
    'research/results/benchmark-v4-semantic-reliability/supplementary-results.md',
)

_RSI_BRIEF = ('README.md', 'private_client_graph/candidate.py')
_RSI_CONTEXT = ('Investigate the sealed starting application and this study’s admitted candidates and '
                'development observations. General package, model and local service requests depend on '
                'the standing capability policy. Keep independent acceptance and Evaluation outside '
                'the editable application.')


CASE_EXCERPT_CHARACTERS = 4500


class InspectCase(Slot):
    source_id: str = ''
    offset: int = Field(default=0, ge=0)


class InspectRound(RoundRef):
    index: int = Field(default=0, ge=0)


def brief(study: Study) -> dict:
    path = study.directory / 'brief.json'
    policy = study.plan.spec.rsi_study
    if policy and policy.is_architecture_discovery:
        if not path.exists():
            put_record(path, _discovery_application(policy))
        return retained_brief(path, policy)
    if not path.exists():
        references = {}
        for name in (_RSI_BRIEF if policy is not None else BRIEF):
            try:
                text = _repository_text(study, name)
            except ValueError:
                if policy is None:
                    raise
                continue
            references[name] = text[:1100]
        if policy is not None:
            application = {'revision': policy.baseline, 'references': references, 'guidance': _RSI_CONTEXT,
                           'application_paths': _application_paths(policy, policy.baseline)}
            put_record(path, application)
        else:
            history = [run.model_dump(mode='json', exclude={'root', 'custody'}) for run in study.plan.spec.approved_history]
            put_record(path, {'revision': study.plan.revision, 'references': references, 'approved_history': history})
    return read_record(path)


def retained_brief(path: Path, policy: RsiStudyPolicy) -> dict:
    application = read_record(path)
    if policy.is_architecture_discovery and application != _discovery_application(policy):
        raise JournalIntegrityError('The retained discovery briefing differs from the owner-sealed starter')
    return application


def _discovery_application(policy: RsiStudyPolicy) -> dict:
    reference = {name: git(policy.repository, 'show', f'{policy.baseline}:{name}').decode()[:1100] for name in _RSI_BRIEF}
    return {'revision': policy.baseline, 'references': reference, 'guidance': _RSI_CONTEXT,
            'application_paths': _application_paths(policy, policy.baseline),
            'domain_briefing': sealed_brief(policy), 'domain_documents': DOCUMENTS}


def _application_paths(policy: RsiStudyPolicy, revision: str) -> list[str]:
    paths = git(policy.repository, 'ls-tree', '-r', '--name-only', '-z', revision, '--',
                'README.md', 'private_client_graph', 'docs').decode().split('\0')
    return [path for path in paths if path.endswith(('.md', '.py'))][:80]


def _repository_text(study: Study, name: str, candidate: str | None = None) -> str:
    path = PurePosixPath(name)
    policy = study.plan.spec.rsi_study
    if policy is not None:
        if (not name or name != path.as_posix() or '..' in path.parts
                or (name != 'README.md' and not name.startswith(('private_client_graph/', 'docs/')))):
            raise ValueError('Choose a file from the sealed baseline application')
        revision = policy.baseline
        if candidate is not None:
            runtime = admitted_runtime(study.root, study.directory, study.plan, candidate)
            revision = runtime.candidate
        try:
            return git(policy.repository, 'show', f'{revision}:{name}').decode()
        except (subprocess.CalledProcessError, UnicodeDecodeError):
            raise ToolValidationError('inspect_document', field='path', code='unknown_application_path',
                message='That file is absent from the selected architecture. Use an exact path from application_paths, '
                        'or investigate the development failure profile.') from None
    if candidate is not None:
        raise ValueError('This Coordinator grant has no RSI candidate context')
    allowed = ('docs/', 'private_client_graph/', 'research/results/', 'benchmark_v3/planning/')
    if (name != path.as_posix() or len(path.parts) == 0 or '..' in path.parts or
        (name not in {'README.md', 'GLOSSARY.md'} and not name.startswith(allowed))):
        raise ValueError('Use an approved repository document, implementation file or published result')
    result = subprocess.run(['git', 'show', f'{study.plan.revision}:{name}'], cwd=REPOSITORY,
                            capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ValueError('No file matches that path at the pinned revision')
    return result.stdout


def inspect_document(study: Study, action: InspectDocument) -> dict:
    lines = _repository_text(study, action.path, action.candidate).splitlines()
    offset = action.line - 1
    policy = study.plan.spec.rsi_study
    revision = (action.candidate or policy.baseline) if policy else study.plan.revision
    return {'path': action.path, 'revision': revision, 'line': action.line, 'total_lines': len(lines),
            'excerpt': '\n'.join(lines[offset:offset + 55])[:5200]}


def inspect_case(study: Study, action: InspectCase) -> dict:
    case_id = study.case_identifier(action)
    result = case_with_custody(study.root, case_id)
    if result.admission is None:
        return {'case_id': case_id, 'disposition': result.disposition, 'reason': result.reason}
    admission = result.admission
    if action.source_id:
        source = next((source for source in admission.reference.sources if source.id == action.source_id), None)
        if source is None:
            raise ValueError('Choose a Source in the qualified Case')
        end = action.offset + CASE_EXCERPT_CHARACTERS
        excerpt = {'case_id': case_id, 'source_id': source.id, 'offset': action.offset, 'length': len(source.text),
                   'excerpt': source.text[action.offset:end]}
        profile = study.plan.spec.standalone_execution
        if profile and profile.decision_context:
            excerpt['next_offset'] = end if end < len(source.text) else None
        return excerpt
    return {'case_id': case_id, 'setting': admission.setting, 'contribution': admission.contribution,
            'independence': admission.documentary_independence,
            'sources': [{'id': source.id, 'title': source.title} for source in admission.reference.sources]}


def eligibility_context(result: CaseResult, cohort: Cohort) -> dict:
    admission = result.admission
    assert admission is not None
    families = {seat.id: seat.route.family for seat in admission.qualification.seats}
    panel = result.panels[-1].seats if result.panels else {}
    return {
        'case_id': result.case_id,
        'cohort': cohort.model_dump(mode='json'),
        'qualification': {
            'disposition': result.disposition, 'reason': result.reason, 'admitted_revision': admission.revision,
            'review_threshold': admission.qualification.threshold,
            'review_seats': {seat: {'family': family, 'status': panel.get(seat)} for seat, family in families.items()},
            'adjudicator_family': admission.qualification.adjudicator.family,
            'formal_evidence_targets': len(admission.reference.proofs),
            'documentary_independence': admission.documentary_independence,
        },
        'construction': result.objective_outcome.model_dump(mode='json') if result.objective_outcome else None,
        'sources': [{'id': source.id, 'title': source.title, 'characters': len(source.text)}
                    for source in admission.reference.sources],
    }


def include_decision_sources(packet: Packet, study: Study) -> Packet:
    """Use the existing serialized request limit and include whole Sources in inventory order."""
    selection = packet.payload['current_study_decision']
    if not selection['eligibility_packets']:
        return packet
    payload = {**packet.payload, 'current_study_decision': deepcopy(selection)}
    packed = packet.model_copy(update={'payload': payload})
    for eligibility in payload['current_study_decision']['eligibility_packets']:
        result = case_with_custody(study.root, eligibility['case_id'])
        admission = result.admission
        assert admission is not None
        for item, source in zip(eligibility['sources'], admission.reference.sources, strict=True):
            item['text'] = source.text
            if not input_fits(packed, *packet_wire_input(packed)):
                del item['text']
    return packed


def inspect_fixed_case(study: Study, action: FixedCase) -> dict:
    snapshot = study.fixed_snapshot()
    case = next((case for case in load_cases(study.root, snapshot) if case.case_id == action.case_id), None)
    if case is None:
        raise ValueError('Choose a Case in the owner-pinned development roster')
    sources = case.reference.sources
    if not action.source_id:
        return {'case_id': case.case_id, 'setting': case.setting,
                'sources': [{'id': source.id, 'title': source.title} for source in sources]}
    source = next((source for source in sources if source.id == action.source_id), None)
    if source is None:
        raise ValueError('Choose a Source in the pinned development Case')
    return {'case_id': case.case_id, 'source_id': source.id,
            'excerpt': source.text[action.offset:action.offset + 4500]}


def inspect_round(study: Study, action: InspectRound) -> dict:
    result = read_record(study.directory / 'rounds' / action.round_id / 'result.json')
    if action.index >= len(result['cases']):
        raise ValueError('Choose a Case index from the completed round')
    case = result['cases'][action.index]
    diagnostic = {'snapshot': result['snapshot'], 'parent': result['baseline'], 'treatment': result['treatment']}
    policy = study.plan.spec.rsi_study
    if policy is not None and policy.mode == 'fixed' and result['snapshot'] == policy.fixed_snapshot:
        for label, arm in (('parent_failures', 'left'), ('treatment_failures', 'right')):
            row = next(row for row in result['comparison'][arm]['cases'] if row['case_id'] == case['case_id'])
            diagnostic[label] = case_failure_evidence(row)
    if policy is not None:
        diagnostic.update(case_index=action.index, case_count=len(result['cases']))
    elif (profile := study.plan.spec.standalone_execution) is not None and profile.decision_context:
        identity = case['case_id']
        scientific = result['scientific_result']
        history = next((row for row in scientific.get('histories', ()) if row['case_id'] == identity), None)
        diagnostic.update(case_index=action.index, case_count=len(result['cases']),
                          cohort=next(name for name, cases in result['cohorts'].items() if identity in cases),
                          mechanism_measurements=bounded(history, 4200))
    return {**diagnostic, 'case': bounded(case, 5200)}



def rsi_round_references(study: Study, status: dict) -> dict:
    """Expose the round/arm, slot and Case-index handles used by RSI tools."""
    references = {}
    # Existing status lists every round. An open round always gets its handles.
    rounds = dict.fromkeys([*status['open_rounds'], *status['rounds'][-8:]])
    for round_id in rounds:
        directory = study.directory / 'rounds' / round_id
        arms = {}
        for arm in ('baseline', 'treatment'):
            path = directory / f'{arm}-run.json'
            if path.is_file():
                arms[arm] = read_record(path)['run_id']
        slots = sorted((directory / 'cases').glob('*.json'))
        ordered = sorted(slots, key=lambda path: ((directory / 'completed-cases' / path.name).is_file(), path.name))
        result = directory / 'result.json'
        references[round_id] = {'runs_by_arm': arms, 'cases_by_slot': {path.stem: read_record(path)['case_id']
                                                                     for path in ordered[:32]},
                                'commissioned_slot_count': len(slots),
                                'completed_case_ids': [row['case_id'] for row in read_record(result)['cases']]
                                if result.is_file() else []}
    return references

def bounded(value: Any, length: int) -> Any:
    encoded = str(value)
    return value if len(encoded) <= length else encoded[:length]



class HistoryQuery(Contract):
    label: Key
    condition: str = ''


def inspect_history(study: Study, action: HistoryQuery) -> dict:
    approved = next((run for run in study.plan.spec.approved_history if run.label == action.label), None)
    if approved is None:
        raise ValueError('Choose an owner-approved Benchmark v4 development Run')
    result = inspect_retained_history(approved, action.condition)
    if 'diagnostic' in result:
        result['diagnostic'] = bounded(result['diagnostic'], 7000)
    return result
