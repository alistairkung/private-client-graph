"""Owner commitments and typed dispatch receipts for recorded RSI admission."""

from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from private_client_graph.research.benchmark_v5.contracts import Contract, Key
from private_client_graph.rsi.contracts import Commit, Digest, Disposition
from private_client_graph.rsi.execution import Observation


RsiPhase = Literal['implementation', 'provisioning', 'graph']


class RsiRecordedGrant(Contract):
    repository: Path
    registry: Path
    implementation_receipts: Path
    implementation_attempt: str = Field(pattern=r'^[a-f0-9]{32}$')
    implementation: Digest
    publication: Path
    profile: Digest
    graphs: Path
    graph_receipt: Digest

    @model_validator(mode='after')
    def owner_paths(self):
        paths = (self.repository, self.registry, self.implementation_receipts, self.publication, self.graphs)
        if any(not path.is_absolute() for path in paths):
            raise ValueError('Recorded RSI receipts require absolute owner-side paths')
        return self


class RsiAdmissionRequest(Contract):
    phase: RsiPhase


class ImplementationAdmission(Contract):
    phase: Literal['implementation'] = 'implementation'
    commitment: Digest
    candidate: Commit
    parent: Commit
    tree: Commit
    disposition: Disposition


class ProvisioningAdmission(Contract):
    phase: Literal['provisioning'] = 'provisioning'
    implementation: Digest
    profile: Digest
    admission: Digest
    candidate: Commit
    image: Digest
    tests: Digest


class GraphPublication(Contract):
    admission: Digest
    snapshot: Digest
    observations: dict[Key, Observation] = Field(min_length=1)


class GraphAdmission(Contract):
    phase: Literal['graph'] = 'graph'
    admission: Digest
    publication: Digest
    run_id: Key
    snapshot: Digest
    result: Digest


RsiAdmission = ImplementationAdmission | ProvisioningAdmission | GraphAdmission
