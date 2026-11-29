"""Versioned Benchmark v4 execution strategies and their stage commitments."""
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict

from private_client_graph.extraction import ExtractorVersion

from .provider import ModelSettings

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


_V1 = 'extractor-v1'
_V2 = 'extractor-v2'
_V1_RESOLVER = 'extractor-v1-generative-resolver'
_V2_RESOLVER = 'extractor-v2-generative-resolver'
_V1_PROMPT = ('sourced_extraction', 'd67afaeb19c26448a6779d9576800cc50ca399c634ad81a1a02b847be0a9dfae')
_V2_PROMPT = ('sourced_extraction', '171e3667000940230ee954b2994fae4d7d57de1325440173f23fb6260ebaed27')
_RESOLVER_PROMPT = ('resolution', 'b0264a7e3c85c222596d4d27b3b2d733a7285f301e664917ccea3f07702a50ab')
_PIPELINE = 'shared-analysis-v1'
_EXTRACT = ('extraction', 'canonical_graph')
_RESOLVE = ('extraction', 'resolution', 'canonical_graph')

_DESIGNS = {
    _V1: AgentDesign(AgentDesignLabel(id=_V1, version=1, name='Extractor v1',
        description='Original single-pass relationship extraction.'),
        'v1', 'none', _shared_pipeline, _PIPELINE, _EXTRACT, (_V1_PROMPT,)),
    _V2: AgentDesign(AgentDesignLabel(id=_V2, version=2, name='Extractor v2',
        description='Single-pass extraction with comprehensive evidence instructions.'),
        'v2', 'none', _shared_pipeline, _PIPELINE, _EXTRACT, (_V2_PROMPT,)),
    _V1_RESOLVER: AgentDesign(AgentDesignLabel(id=_V1_RESOLVER, version=1,
        name='Extractor v1 + Generative Resolver',
        description='Original extraction followed by entity-name resolution.',
        reuse_extraction_from=_V1),
        'v1', 'generative', _shared_pipeline, _PIPELINE, _RESOLVE, (_V1_PROMPT, _RESOLVER_PROMPT),
        execution_modes=('live',)),
    _V2_RESOLVER: AgentDesign(AgentDesignLabel(id=_V2_RESOLVER, version=1,
        name='Extractor v2 + Generative Resolver', description='Earlier v2 paired resolver configuration.',
        reuse_extraction_from=_V2),
        'v2', 'generative', _shared_pipeline, _PIPELINE, _RESOLVE, (_V2_PROMPT, _RESOLVER_PROMPT),
        execution_modes=('live',), selectable=False),
}
_LEGACY_DESIGNS = {('v1', 'none'): _V1, ('v2', 'none'): _V2,
                   ('v1', 'generative'): _V1_RESOLVER, ('v2', 'generative'): _V2_RESOLVER}


def get_agent_design(identity: str, *, selectable_only: bool = False) -> AgentDesign:
    design = _DESIGNS.get(identity)
    if design is None or (selectable_only and not design.selectable):
        raise ValueError(f'Agent Design is unavailable: {identity}')
    return design


def agent_design_catalogue() -> list[AgentDesignLabel]:
    return [design.label for design in _DESIGNS.values() if design.selectable]


def legacy_agent_design(extractor_version: ExtractorVersion, resolver: str) -> AgentDesign:
    return get_agent_design(_LEGACY_DESIGNS[(extractor_version, resolver)])
