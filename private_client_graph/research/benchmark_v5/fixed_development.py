"""Project owner-admitted v4 development references into v5 scoring inputs."""
from pathlib import Path
from typing import Literal

from benchmark_v3.exploratory_consensus import Citation
from benchmark_v3.replay_manifest import SufficientEvidence, VerifiedCondition, truth_edges
from benchmark_v3.retained_evaluation import load_admitted_families
from private_client_graph.evaluation import _edge
from private_client_graph.models.evaluation_result import SemanticEdge
from private_client_graph.models.source import Source
from private_client_graph.research.benchmark_v4 import load_roster

from .contracts import Contract, Key, MultiSource
from .storage import put_record, read_record


class FixedDevelopmentAlternative(Contract):
    members: tuple[Citation, ...]


class FixedDevelopmentProof(Contract):
    edge: SemanticEdge
    alternatives: tuple[FixedDevelopmentAlternative, ...]
    multi_source: MultiSource


class FixedDevelopmentReference(Contract):
    sources: tuple[Source, ...]
    graph_edges: tuple[SemanticEdge, ...]
    proofs: tuple[FixedDevelopmentProof, ...]


class FixedDevelopmentCase(Contract):
    case_id: Key
    setting: Key
    visibility: Literal['development'] = 'development'
    roster_sha256: str
    condition_sha256: str
    sources_sha256: str
    reference: FixedDevelopmentReference


def load_v4_development_cases(custody: Path, case_ids: tuple[str, ...]) -> tuple[FixedDevelopmentCase, ...]:
    """Verify the frozen qualified cohort and load only explicitly selected conditions."""
    roster = load_roster()
    qualified = {item.sample_id: item for item in roster.inputs
                 if item.reference_methodology == 'original_qualification'}
    if not case_ids or len(set(case_ids)) != len(case_ids) or set(case_ids) - qualified.keys():
        raise ValueError('Select distinct qualified Benchmark v4 development Case IDs')
    if (not custody.is_absolute() or custody.resolve() != custody or not custody.is_dir()
            or custody.stat().st_mode & 0o077):
        raise ValueError('Benchmark v4 requires a private absolute custody directory')
    families = load_admitted_families(custody / 'admissions-2026-11-24' / 'ADMISSIONS.json')
    selected = [qualified[identity] for identity in case_ids]
    return tuple(_project_case(item.sample_id, item.matter, roster.sha256,
                               families[item.matter].conditions[item.id], item.source_count)
                 for item in selected)


def bind_v4_custody(root: Path, custody: Path) -> None:
    """Record the custody binding while the caller holds the snapshot lock."""
    put_record(root / 'v5-fixed-development-custody.json', {'v4_custody': str(custody)})


def retained_v4_custody(root: Path) -> Path:
    binding = root / 'v5-fixed-development-custody.json'
    if not binding.is_file():
        raise ValueError('Fixed Benchmark v4 development requires an explicit private custody binding')
    return Path(read_record(binding)['v4_custody'])


def _project_case(case_id: str, family: str, roster_sha256: str, condition: VerifiedCondition,
                  source_count: int) -> FixedDevelopmentCase:
    if len(condition.sources) != source_count:
        raise ValueError('Benchmark v4 Source count differs from the frozen development roster')
    reference = FixedDevelopmentReference(
        sources=tuple(condition.sources), graph_edges=tuple(sorted(truth_edges(condition.saved.truth))),
        proofs=tuple(sorted((_project_proof(proof) for proof in condition.saved.sufficient_evidence),
                            key=lambda proof: proof.edge)),
    )
    return FixedDevelopmentCase(case_id=case_id, setting=family, roster_sha256=roster_sha256,
                                condition_sha256=condition.case_sha256, sources_sha256=condition.sources_sha256,
                                reference=reference)


def _project_proof(proof: SufficientEvidence) -> FixedDevelopmentProof:
    alternatives = tuple(FixedDevelopmentAlternative(members=tuple(
        Citation(source_id=pair.source_id, quote=pair.supporting_text) for pair in route))
        for route in proof.alternatives)
    multi_source: MultiSource = 'check_incomplete'
    if proof.joint_only:
        multi_source = 'qualified'
    elif any(len({member.source_id for member in route.members}) == 1 for route in alternatives):
        multi_source = 'single_source_alternative'
    return FixedDevelopmentProof(edge=_edge(*proof.edge), alternatives=alternatives, multi_source=multi_source)
