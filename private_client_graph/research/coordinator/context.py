"""Bounded Coordinator views of the repository and approved development artifacts."""

from pathlib import PurePosixPath
import subprocess
from typing import Any

from pydantic import Field

from private_client_graph.research.benchmark_v5.case import case_result
from private_client_graph.research.benchmark_v5.contracts import Contract, Key
from private_client_graph.research.benchmark_v5.storage import put_record, read_record
from private_client_graph.workbench.run_inspection import read_run

from .authority import REPOSITORY
from .contracts import InspectDocument, RoundRef, Slot
from .study import Study


BRIEF = (
    'README.md', 'GLOSSARY.md', 'docs/agent_architectures/README.md', 'docs/workflows/agent-designs.md',
    'docs/evaluation-methodology.md', 'docs/workflows/benchmark-v5.md',
    'docs/agent_architectures/parallel-discovery-reflector.md', 'docs/agent_architectures/reflector-no-echo-ablation.md',
    'docs/agent_architectures/hybrid-child-experiments.md',
    'research/results/benchmark-v4-semantic-reliability/supplementary-results.md',
)

class InspectCase(Slot):
    source_id: str = ''
    offset: int = Field(default=0, ge=0)


class InspectRound(RoundRef):
    index: int = Field(default=0, ge=0)


def brief(study: Study) -> dict:
    path = study.directory / 'brief.json'
    if not path.exists():
        references = {}
        for name in BRIEF:
            text = _repository_text(study, name)
            references[name] = text[:1100]
        history = [run.model_dump(mode='json', exclude={'root'}) for run in study.plan.spec.approved_history]
        put_record(path, {'revision': study.plan.revision, 'references': references, 'approved_history': history})
    return read_record(path)


def _repository_text(study: Study, name: str) -> str:
    path = PurePosixPath(name)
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
    lines = _repository_text(study, action.path).splitlines()
    offset = action.line - 1
    return {'path': action.path, 'revision': study.plan.revision, 'line': action.line, 'total_lines': len(lines),
            'excerpt': '\n'.join(lines[offset:offset + 55])[:5200]}


def inspect_case(study: Study, action: InspectCase) -> dict:
    case_id = study.case_identifier(action)
    result = case_result(study.root, case_id)
    if result.admission is None:
        return {'case_id': case_id, 'disposition': result.disposition, 'reason': result.reason}
    admission = result.admission
    if action.source_id:
        source = next((source for source in admission.reference.sources if source.id == action.source_id), None)
        if source is None:
            raise ValueError('Choose a Source in the qualified Case')
        return {'case_id': case_id, 'source_id': source.id, 'offset': action.offset, 'length': len(source.text),
                'excerpt': source.text[action.offset:action.offset + 4500]}
    return {'case_id': case_id, 'setting': admission.setting, 'contribution': admission.contribution,
            'independence': admission.documentary_independence,
            'sources': [{'id': source.id, 'title': source.title} for source in admission.reference.sources]}


def inspect_round(study: Study, action: InspectRound) -> dict:
    result = read_record(study.directory / 'rounds' / action.round_id / 'result.json')
    if action.index >= len(result['cases']):
        raise ValueError('Choose a Case index from the completed round')
    return {'case': bounded(result['cases'][action.index], 5200), 'snapshot': result['snapshot'],
            'parent': result['baseline'], 'treatment': result['treatment']}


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
    if not approved.root.is_dir() or approved.root.is_symlink() or approved.root.stat().st_mode & 0o077:
        raise ValueError('Approved historical artifacts require an existing owner-only root')
    detail = read_run(approved.root, approved.experiment_id, approved.run_id)
    if (detail.benchmark_v4 is None or detail.benchmark is None
        or detail.benchmark.scope_identity != approved.scope
        or detail.artifact_digest != approved.artifact
        or detail.provenance.get('git_sha') != approved.revision):
        raise ValueError('Historical Run does not match the owner-approved v4 artifact and scope')
    result = approved.model_dump(mode='json', exclude={'root'})
    if not action.condition:
        return {**result, 'summary': detail.benchmark_v4.model_dump(mode='json'),
                'conditions': [item.condition for item in detail.benchmark.observations]}
    row = next((observation.benchmark for observation in detail.observations if observation.benchmark
                and observation.benchmark.condition == action.condition), None)
    if row is None:
        raise ValueError('Choose a Condition in the approved historical Run')
    return {**result, 'condition': row.condition, 'outcome': row.outcome, 'failure': row.failure_detail,
            'diagnostic': bounded(row.model_dump(mode='json', exclude={'expected', 'parsed_prediction'}), 7000)}
