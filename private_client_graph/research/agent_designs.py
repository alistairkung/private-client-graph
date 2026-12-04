"""Versioned Benchmark v4 execution strategies and their stage commitments."""
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ConfigDict

from private_client_graph.extraction import ExtractorVersion
from private_client_graph.extraction.final_supported_relationships import final_supported_prompt_for_commitment
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES

from .provider import ModelSettings, RECOVERY_STAGES, recovery_response_schema

from private_client_graph.extraction.evidence_recovery import (
    RecoveryPlanningVersion, RecoveryReassessmentVersion, recovery_planning_prompt, recovery_reassessment_prompt,
)

if TYPE_CHECKING:
    from .runner import MatrixExecutor


class AgentDesignLabel(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    id: str
    version: int
    name: str
    description: str
    reuse_extraction_from: str | None = None


class AgentDesignCommitment(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    id: str
    version: int
    implementation: str
    stages: tuple[str, ...]
    execution_modes: tuple[Literal['live', 'recorded'], ...]
    prompt_hashes: dict[str, str]
    reuse_extraction_from: str | None


def _shared_pipeline(*args, **kwargs):
    # Registry definitions are also used by the frozen plan reader.
    from .runner import execute_shared_pipeline
    return execute_shared_pipeline(*args, **kwargs)


def _parallel_discovery(*args, **kwargs):
    from .parallel_discovery import execute_parallel_discovery
    return execute_parallel_discovery(*args, **kwargs)


def _reasoned_reconciliation(*args, **kwargs):
    from .reasoned_reconciliation import REASONED, execute_reconciliation
    return execute_reconciliation(*args, behaviour=REASONED, **kwargs)


def _hybrid_reconciliation(*args, **kwargs):
    from .reasoned_reconciliation import HYBRID, execute_reconciliation
    return execute_reconciliation(*args, behaviour=HYBRID, **kwargs)


def _retrieved_hybrid_reconciliation(*args, **kwargs):
    from .reasoned_reconciliation import RETRIEVED_HYBRID, execute_reconciliation
    return execute_reconciliation(*args, behaviour=RETRIEVED_HYBRID, **kwargs)


def _dense_hybrid_reconciliation(*args, **kwargs):
    from .dense_execution import execute_dense_reconciliation
    return execute_dense_reconciliation(*args, **kwargs)


def _lexical_dense_hybrid_reconciliation(*args, **kwargs):
    from .lexical_dense_execution import execute_lexical_dense_reconciliation
    return execute_lexical_dense_reconciliation(*args, **kwargs)


def _reflection(*args, **kwargs):
    from .reflection import execute_reflection
    return execute_reflection(*args, **kwargs)


def _evidence_recovery(*args, **kwargs):
    from .recovery_run import execute_recovery
    return execute_recovery(*args, **kwargs)


def _completeness(*args, **kwargs):
    from .completeness import execute_completeness
    return execute_completeness(*args, **kwargs)


EVIDENCE_COMPLETENESS = 'parallel-discovery-reflector-evidence-completeness'
REASONED_RECONCILIATION = 'reasoned-reconciliation'
HYBRID_RECONCILIATION = 'hybrid-reconciliation'
RETRIEVED_HYBRID_RECONCILIATION = 'bm25-hybrid-reconciliation'
DENSE_HYBRID_RECONCILIATION = 'dense-hybrid-reconciliation'
LEXICAL_DENSE_HYBRID_RECONCILIATION = 'lexical-dense-hybrid-reconciliation'
LOCAL_EMBEDDING_DESIGNS = (DENSE_HYBRID_RECONCILIATION, LEXICAL_DENSE_HYBRID_RECONCILIATION)
RETRIEVED_RECONCILIATION_DESIGNS = (RETRIEVED_HYBRID_RECONCILIATION, *LOCAL_EMBEDDING_DESIGNS)
PARALLEL_DISCOVERY = 'parallel-discovery'
PARALLEL_DISCOVERY_REFLECTOR = 'parallel-discovery-reflector'
EVIDENCE_RECOVERY = 'parallel-discovery-reflector-evidence-recovery'
PARALLEL_DISCOVERY_ATTEMPT_LIMIT = 70


@dataclass(frozen=True)
class AgentDesign:
    label: AgentDesignLabel
    extractor_version: ExtractorVersion
    resolver: Literal['none', 'generative']
    entry_point: 'MatrixExecutor'
    implementation: str
    stages: tuple[str, ...]
    prompt_hashes: tuple[tuple[str, str], ...]
    model: Literal['deepseek-flash'] = 'deepseek-flash'
    execution_modes: tuple[Literal['live', 'recorded'], ...] = ('live', 'recorded')
    selectable: bool = True
    response_schema_sha256: str | None = None

    @property
    def workers_per_extraction(self) -> int:
        return len(WORKER_ROLES) if self.label.id == PARALLEL_DISCOVERY else 1

    @property
    def reconciles_retained_workers(self) -> bool:
        return self.label.id in (REASONED_RECONCILIATION, HYBRID_RECONCILIATION, *RETRIEVED_RECONCILIATION_DESIGNS)

    def default_settings(self) -> ModelSettings:
        return ModelSettings(model=self.model, temperature=None, timeout_seconds=90)

    @property
    def input_mode(self) -> Literal['fresh', 'saved']:
        return 'saved' if self.label.reuse_extraction_from else 'fresh'

    def commit(self) -> AgentDesignCommitment:
        return AgentDesignCommitment(id=self.label.id, version=self.label.version,
            implementation=self.implementation, stages=self.stages, execution_modes=self.execution_modes,
            prompt_hashes=dict(self.prompt_hashes),
            reuse_extraction_from=self.label.reuse_extraction_from)

    def matches_commitment(self, frozen: AgentDesignCommitment) -> bool:
        current = self.commit()
        if self.label.id == HYBRID_RECONCILIATION:
            digest = frozen.prompt_hashes.get('reconciliation', '')
            try:
                final_supported_prompt_for_commitment(digest)
            except ValueError:
                return False
            current = current.model_copy(update={'prompt_hashes': {**current.prompt_hashes, 'reconciliation': digest}})
        return frozen == current


_V1 = 'extractor-v1'
_V2 = 'extractor-v2'
_V1_RESOLVER = 'extractor-v1-generative-resolver'
_V2_RESOLVER = 'extractor-v2-generative-resolver'
_V1_PROMPT = ('sourced_extraction', 'd67afaeb19c26448a6779d9576800cc50ca399c634ad81a1a02b847be0a9dfae')
_V2_PROMPT = ('sourced_extraction', '171e3667000940230ee954b2994fae4d7d57de1325440173f23fb6260ebaed27')
_RESOLVER_PROMPT = ('resolution', 'b0264a7e3c85c222596d4d27b3b2d733a7285f301e664917ccea3f07702a50ab')
_PARALLEL_PROMPTS = (
    ('graph_worker', '84d4bc09afc8e1debfe077524704596a527f2280ec753b759a6f8d1e32ca2ea2'),
    ('evidence_worker', 'e0a507d63908f079b38dd1fd7b4e29cbf188624249364c718fba004093f3e5c6'),
)
_REFLECTOR_PROMPT_HASH = '1698e703fb59aef198ab495bf386800d1033da8a43e475c4f3c9435d49308f91'
_REFLECTOR_SCHEMA_HASH = '6ae0a8f8a343e3b1b6dc084778df15920a7447e23eed3b785e47d92dd9d14c5f'
_PIPELINE = 'shared-analysis-v1'
_EXTRACT = ('extraction', 'canonical_graph')
_RESOLVE = ('extraction', 'resolution', 'canonical_graph')

_DESIGNS = {
    _V1: AgentDesign(AgentDesignLabel(id=_V1, version=1, name='Hackathon Baseline',
        description='Original single-pass relationship extraction.'),
        'v1', 'none', _shared_pipeline, _PIPELINE, _EXTRACT, (_V1_PROMPT,)),
    _V2: AgentDesign(AgentDesignLabel(id=_V2, version=2, name='Evidence-Focused Extraction',
        description='Single-pass extraction prioritising comprehensive documentary evidence.'),
        'v2', 'none', _shared_pipeline, _PIPELINE, _EXTRACT, (_V2_PROMPT,)),
    _V1_RESOLVER: AgentDesign(AgentDesignLabel(id=_V1_RESOLVER, version=1,
        name='Extraction + Name Resolution',
        description='Baseline extraction followed by generative name resolution.',
        reuse_extraction_from=_V1),
        'v1', 'generative', _shared_pipeline, _PIPELINE, _RESOLVE, (_V1_PROMPT, _RESOLVER_PROMPT),
        execution_modes=('live',)),
    PARALLEL_DISCOVERY: AgentDesign(AgentDesignLabel(id=PARALLEL_DISCOVERY, version=1, name='Parallel Discovery',
        description='Independent Graph and Evidence Workers with deterministic merging.'),
        'v1', 'none', _parallel_discovery, 'parallel-discovery-v1', (*WORKER_ROLES, 'canonical_graph'),
        _PARALLEL_PROMPTS),
    REASONED_RECONCILIATION: AgentDesign(AgentDesignLabel(id=REASONED_RECONCILIATION, version=1,
        name='Reasoned Reconciliation',
        description='Independent Graph and Evidence Workers followed by one LLM pass that resolves documentary disagreements.',
        reuse_extraction_from=PARALLEL_DISCOVERY),
        'v1', 'none', _reasoned_reconciliation, 'reasoned-reconciliation-v1',
        (*WORKER_ROLES, 'reconciliation', 'canonical_graph'),
        (*_PARALLEL_PROMPTS, ('reconciliation', '12a155ce4960ecd6d9f6f4f952bcee769888778666a981ad52c478328bd9d4e2')), execution_modes=('live',)),
    HYBRID_RECONCILIATION: AgentDesign(AgentDesignLabel(id=HYBRID_RECONCILIATION, version=1,
        name='Hybrid Reconciliation',
        description='Independent Graph and Evidence Workers followed by LLM-supported relationship selection and deterministic candidate accounting.',
        reuse_extraction_from=PARALLEL_DISCOVERY),
        'v1', 'none', _hybrid_reconciliation, 'hybrid-reconciliation-v1',
        (*WORKER_ROLES, 'reconciliation', 'canonical_graph'),
        (*_PARALLEL_PROMPTS, ('reconciliation', 'e10f82531c897561c6c9fb335bc60ff53f7b85184d9233894ebd693a2448f14d')),
        execution_modes=('live',),
        response_schema_sha256='43bd6eaf6397184279bbd7d2635f7c5e1c4c02cc500ef02b778046a5ed846cef'),
    RETRIEVED_HYBRID_RECONCILIATION: AgentDesign(
        AgentDesignLabel(id=RETRIEVED_HYBRID_RECONCILIATION, version=1, name='BM25 Hybrid Reconciliation',
            description='Hybrid adjudication over retained Discovery and selected documentary excerpts.',
            reuse_extraction_from=PARALLEL_DISCOVERY),
        'v1', 'none', _retrieved_hybrid_reconciliation, 'bm25-hybrid-reconciliation-v1',
        (*WORKER_ROLES, 'reconciliation', 'canonical_graph'),
        (*_PARALLEL_PROMPTS, ('reconciliation', 'dde8946cd356e4e3b8a591ffccc9cc5e108d2053336a8c29a5dae6f82cc8f8dc')),
        execution_modes=('live',),
        response_schema_sha256='43bd6eaf6397184279bbd7d2635f7c5e1c4c02cc500ef02b778046a5ed846cef'),
    DENSE_HYBRID_RECONCILIATION: AgentDesign(
        AgentDesignLabel(id=DENSE_HYBRID_RECONCILIATION, version=1, name='Dense Hybrid Reconciliation',
            description='Hybrid adjudication over retained Discovery and documentary excerpts ranked by local BGE.',
            reuse_extraction_from=PARALLEL_DISCOVERY),
        'v1', 'none', _dense_hybrid_reconciliation, 'dense-bge-hybrid-reconciliation-v1',
        (*WORKER_ROLES, 'reconciliation', 'canonical_graph'),
        (*_PARALLEL_PROMPTS, ('reconciliation', 'dde8946cd356e4e3b8a591ffccc9cc5e108d2053336a8c29a5dae6f82cc8f8dc')),
        execution_modes=('live',),
        response_schema_sha256='43bd6eaf6397184279bbd7d2635f7c5e1c4c02cc500ef02b778046a5ed846cef'),
    LEXICAL_DENSE_HYBRID_RECONCILIATION: AgentDesign(
        AgentDesignLabel(id=LEXICAL_DENSE_HYBRID_RECONCILIATION, version=1, name='Lexical–Dense Hybrid Reconciliation',
            description='Hybrid adjudication over retained Discovery and excerpts ranked by BM25 and local BGE.',
            reuse_extraction_from=PARALLEL_DISCOVERY),
        'v1', 'none', _lexical_dense_hybrid_reconciliation, 'lexical-dense-hybrid-reconciliation-v1',
        (*WORKER_ROLES, 'reconciliation', 'canonical_graph'),
        (*_PARALLEL_PROMPTS, ('reconciliation', 'dde8946cd356e4e3b8a591ffccc9cc5e108d2053336a8c29a5dae6f82cc8f8dc')),
        execution_modes=('live',),
        response_schema_sha256='43bd6eaf6397184279bbd7d2635f7c5e1c4c02cc500ef02b778046a5ed846cef'),
    PARALLEL_DISCOVERY_REFLECTOR: AgentDesign(
        AgentDesignLabel(id=PARALLEL_DISCOVERY_REFLECTOR, version=1, name='Parallel Discovery + Reflector',
            description='One documentary review of a published Parallel Discovery graph, with removal-only changes.',
            reuse_extraction_from=PARALLEL_DISCOVERY),
        'v1', 'none', _reflection, 'parallel-discovery-reflector-v1',
        (*WORKER_ROLES, 'canonical_graph', 'reflection', 'reflected_graph'),
        (*_PARALLEL_PROMPTS, ('reflection', _REFLECTOR_PROMPT_HASH)),
        execution_modes=('live',), response_schema_sha256=_REFLECTOR_SCHEMA_HASH),
    _V2_RESOLVER: AgentDesign(AgentDesignLabel(id=_V2_RESOLVER, version=1,
        name='Extractor v2 + Generative Resolver', description='Earlier v2 paired resolver configuration.',
        reuse_extraction_from=_V2),
        'v2', 'generative', _shared_pipeline, _PIPELINE, _RESOLVE, (_V2_PROMPT, _RESOLVER_PROMPT),
        execution_modes=('live',), selectable=False),
}
_LEGACY_DESIGNS = {('v1', 'none'): _V1, ('v2', 'none'): _V2,
                   ('v1', 'generative'): _V1_RESOLVER, ('v2', 'generative'): _V2_RESOLVER}
_REFLECTOR_V1 = replace(_DESIGNS[PARALLEL_DISCOVERY_REFLECTOR], selectable=False)
_DESIGNS[PARALLEL_DISCOVERY_REFLECTOR] = replace(_REFLECTOR_V1,
    label=_REFLECTOR_V1.label.model_copy(update={'version': 2,
        'description': 'One documentary review of a published Parallel Discovery graph with exact-edge removal checks.'}),
    implementation='parallel-discovery-reflector-v2', selectable=True,
    prompt_hashes=(*_PARALLEL_PROMPTS, ('reflection', '275885ef34df1f3cef47b6907237a6092967037164852a1ce994ccaea5d6a116')),
    response_schema_sha256='7bf4638f7c7dde9ff2d8685323e7a8b65572179cfcd8e4c9575c51a52e1c7526')
_REFLECTOR_NO_ECHO = replace(_DESIGNS[PARALLEL_DISCOVERY_REFLECTOR],
    label=_REFLECTOR_V1.label.model_copy(update={'version': 3,
        'description': 'Experimental Exact-Edge documentary review with relationship identity resolved from the parent ID.'}),
    implementation='parallel-discovery-reflector-no-echo-v3', selectable=False,
    prompt_hashes=(*_PARALLEL_PROMPTS, ('reflection', '4659843d760d066977e4f3111e35b51d9224442ef6f9a09701723b4eb52c7216')),
    response_schema_sha256=_REFLECTOR_SCHEMA_HASH)

CURRENT_RECOVERY_DESIGN_VERSION: Final = 3


def recovery_stage_versions(design_version: int) -> tuple[RecoveryPlanningVersion, RecoveryReassessmentVersion]:
    if design_version not in (1, 2, 3):
        raise ValueError('Unknown Evidence Recovery design version')
    return (1 if design_version == 1 else 2, 2 if design_version == 3 else 1)


def recovery_prompts(version: int) -> dict[str, str]:
    planning, reassessment = recovery_stage_versions(version)
    return {'recovery_planning': recovery_planning_prompt(planning),
            'recovery_reassessment': recovery_reassessment_prompt(reassessment)}


def recovery_schema_digest() -> str:
    from .retained_inputs import value_digest

    return value_digest({stage: recovery_response_schema(stage).model_json_schema() for stage in RECOVERY_STAGES})


_RECOVERY_V1 = AgentDesign(
    AgentDesignLabel(id=EVIDENCE_RECOVERY, version=1, name='Parallel Discovery + Reflector + Evidence Recovery',
        description='Investigates unresolved Exact-Edge flags using bounded search of the frozen Sources.',
        reuse_extraction_from=PARALLEL_DISCOVERY_REFLECTOR),
    'v1', 'none', _evidence_recovery, 'parallel-discovery-reflector-evidence-recovery-v1',
    (*RECOVERY_STAGES, 'canonical_graph'),
    (('recovery_planning', 'ecf2b1ba76f128f5ba1ac7b190f95b4c1ad71d7b356c02b89957080a84e061f1'),
     ('recovery_reassessment', '989018c99eb4a76c57ce504c921760e5dd2c60adae1e4177b0d178df2a0a0aa1')),
    response_schema_sha256='c9bf9042bc5764c5cab32acaf98d7bfdd0f43d746dbf9a49ff2aa402b39fc15d', selectable=False,
)
_RECOVERY_V2 = replace(_RECOVERY_V1,
    label=_RECOVERY_V1.label.model_copy(update={'version': 2}),
    implementation='parallel-discovery-reflector-evidence-recovery-v2',
    prompt_hashes=(('recovery_planning', 'f88e36f735345f775592f968bc8e675c49623cee0a50aa51febe2e8aed3914b3'),
                   _RECOVERY_V1.prompt_hashes[1]))
_DESIGNS[EVIDENCE_RECOVERY] = replace(_RECOVERY_V2,
    label=_RECOVERY_V2.label.model_copy(update={
        'version': CURRENT_RECOVERY_DESIGN_VERSION,
        'description': 'Experimental investigation of unresolved Exact-Edge flags using bounded frozen Source search.',
    }),
    implementation='parallel-discovery-reflector-evidence-recovery-v3',
    prompt_hashes=(_RECOVERY_V2.prompt_hashes[0],
                   ('recovery_reassessment', '85a9eb1ca4c539f30735a0c7daf7eba3a0fa8a0338b4f12f9baee14712436b78')),
    selectable=True)


_COMPLETENESS_V1 = AgentDesign(
    AgentDesignLabel(id=EVIDENCE_COMPLETENESS, version=1, name='Parallel Discovery + Reflector + Evidence Completeness',
        description='Adds material Evidence to retained Exact-Edge Reflector relationships.',
        reuse_extraction_from=PARALLEL_DISCOVERY_REFLECTOR),
    'v1', 'none', _completeness, 'reflector-evidence-completeness-v1', ('completeness_search', 'completeness_selection', 'completeness', 'canonical_graph'),
    (('completeness', '539ac8078d6fb8718c58de6f80bd377a038820b4eb768eef8ee988237665e16b'),
     ('completeness_search', 'b97222706fe927562ccef99f9eacb29956d78d82ef8605cd5cf9dc093f1c3014'),
     ('completeness_selection', '0f06258d6988065be5cf2c350cdfc4c10e4af18879dadf41bc7580ce034cccfe')),
    execution_modes=('live',), selectable=False,
    response_schema_sha256='a6cd7df82a2bc7ad9242cfd9e2c2800cf8f8e3e49730d2decc38ea8999c15433')
_COMPLETENESS_V2 = replace(_COMPLETENESS_V1,
    label=_COMPLETENESS_V1.label.model_copy(update={'version': 2}),
    implementation='reflector-evidence-completeness-v2',
    prompt_hashes=(*_COMPLETENESS_V1.prompt_hashes[:-1],
                   ('completeness_selection', 'a78d99c4ba6d6f25ddb1e6af62d38f51bd396dbb89b621711cc443f4168275b2')))
_COMPLETENESS_V3 = replace(_COMPLETENESS_V2,
    label=_COMPLETENESS_V2.label.model_copy(update={'version': 3}),
    implementation='reflector-evidence-completeness-v3')
_DESIGNS[EVIDENCE_COMPLETENESS] = replace(_COMPLETENESS_V3,
    label=_COMPLETENESS_V3.label.model_copy(update={
        'version': 4,
        'description': 'Experimental additive Evidence enrichment for retained Exact-Edge Reflector relationships.',
    }),
    implementation='reflector-evidence-completeness-v4', selectable=True,
    prompt_hashes=(*_COMPLETENESS_V3.prompt_hashes[:-1],
                   ('completeness_selection', '673db0aefd84b63b563da7ecf388e3cd4d3937e867628001fd2f2ed61c7bb356')))


def completeness_selector_version(design_version: int) -> int:
    return {1: 1, 2: 2, 3: 2, 4: 3}[design_version]


def get_agent_design(identity: str, *, selectable_only: bool = False, version: int | None = None) -> AgentDesign:
    design = _DESIGNS.get(identity)
    if identity == PARALLEL_DISCOVERY_REFLECTOR:
        if version == 1:
            design = _REFLECTOR_V1
        elif version == 3:
            design = _REFLECTOR_NO_ECHO
    elif identity == EVIDENCE_RECOVERY:
        if version == 1:
            design = _RECOVERY_V1
        elif version == 2:
            design = _RECOVERY_V2
    elif identity == EVIDENCE_COMPLETENESS:
        if version == 1:
            design = _COMPLETENESS_V1
        elif version == 2:
            design = _COMPLETENESS_V2
        elif version == 3:
            design = _COMPLETENESS_V3
    if (design is None or (version is not None and version != design.label.version)
            or (selectable_only and not design.selectable)):
        raise ValueError(f'Agent Design is unavailable: {identity}')
    return design


def executable_reflector_contract(commitment: AgentDesignCommitment | None) -> bool:
    return commitment == _DESIGNS[PARALLEL_DISCOVERY_REFLECTOR].commit()


def executable_recovery_contract(commitment: AgentDesignCommitment | None) -> bool:
    return commitment == _DESIGNS[EVIDENCE_RECOVERY].commit()


def agent_design_catalogue() -> list[AgentDesignLabel]:
    return [design.label for design in _DESIGNS.values() if design.selectable]


def legacy_agent_design(extractor_version: ExtractorVersion, resolver: str) -> AgentDesign:
    return get_agent_design(_LEGACY_DESIGNS[(extractor_version, resolver)])
