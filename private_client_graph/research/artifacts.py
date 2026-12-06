"""Append-only observations with durable pre-dispatch budget reservations."""
import fcntl
import hashlib
import importlib.metadata
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TYPE_CHECKING, Any, Iterator
from uuid import uuid4

from .fixtures import ROOT
from .plan import ExperimentPlan, FiniteExperimentPlan
from .retained_graph_plan import RetainedGraphPlan
from .run_plan import RunPlan
from private_client_graph.resolution import RESOLUTION_PROMPT
from private_client_graph.extraction import EXTRACTION_PROMPT, ExtractorVersion, sourced_extraction_prompt
from private_client_graph.extraction.parallel_discovery import WORKER_ROLES, worker_prompt

if TYPE_CHECKING:
    from .agent_designs import AgentDesign


class BudgetExceeded(ValueError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def checksum(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def write_json_once(path: Path, value: Any) -> None:
    """Publish a complete JSON record without replacing an existing observation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        os.unlink(temporary)


def code_snapshot() -> dict[str, str]:
    paths = sorted((ROOT / 'private_client_graph').glob('*.py'))
    for package in ('models', 'pipeline', 'extraction', 'research'):
        paths += sorted((ROOT / 'private_client_graph' / package).rglob('*.py'))
    return {str(p.relative_to(ROOT)): p.read_text() for p in paths}


def benchmark_v4_scoring_digest() -> str:
    # The protected v3 evaluator lives outside the research snapshot.
    paths = [
        'benchmark_v3/evaluation_protocol.py', 'benchmark_v3/replay_evidence.py',
        'benchmark_v3/replay_manifest.py', 'private_client_graph/evaluation.py',
        'private_client_graph/canonical_state.py', 'private_client_graph/graph.py',
        'private_client_graph/pipeline/config.py', 'private_client_graph/pipeline/executor.py',
        'private_client_graph/research/benchmark_v4.py',
        'private_client_graph/research/benchmark_v4_scoring.py',
        'private_client_graph/research/benchmark_v4_run.py',
        'private_client_graph/research/benchmark_v4_origin.py',
        'private_client_graph/research/parallel_discovery_replay.py',
        'private_client_graph/research/benchmark_v4_discovery_origin.py',
        'private_client_graph/research/reconciliation_replay.py',
        'private_client_graph/research/reflection_replay.py',
        'private_client_graph/extraction/reasoned_reconciliation.py',
        'private_client_graph/extraction/reflector.py',
        'private_client_graph/extraction/reflector_exact_edge.py',
        'private_client_graph/resolution.py',
        'private_client_graph/research/source_attribution.py',
    ]
    files = {path: checksum((ROOT / path).read_bytes()) for path in paths}
    return checksum(json.dumps(files, sort_keys=True).encode())


# These verifier revisions use the same graph and proof scoring rules.
_LEGACY_V4_SCORING_DIGEST = '348fb75728cfbf2375bb2c69c5196da101288908d68867b4a1c553ca85d77efd'
_V2_PROMPT_COMPATIBLE_SCORING_DIGEST = '8af40f2e1fcc516880a3086c2f2cace56569216c12a8d940fa7f2aeabf181030'
_AGENT_DESIGN_SCORING_DIGEST = '41e11ec5166becb9767bc55a4cd057ec9922adceac4a86f98552183941a32f45'
_UNIFIED_RUN_SCORING_DIGEST = 'aecf5d22e48d69770c92726bf5361ef4ab2bcdee90988fd20ff805945a9ee64f'
_PARALLEL_DISCOVERY_SCORING_DIGEST = '416f96433f3530ab68d3c71fc3a46c26e91276d99da59ed71a27cdacf52f698e'

_REASONED_RECONCILIATION_SCORING_DIGEST = '74de3f62cfc1d56cc802e9c92ce022ec32b5f88472760d945e8baa7c73b49c83'
_HYBRID_RECONCILIATION_SCORING_DIGEST = '941b23a395aa92a6b7a8d481cdbb7d8e5dc203aa9f544767de8f2a7cde0718f9'
_RELIABILITY_SPRINT_SCORING_DIGEST = '0ee436fa563507fac0153a35429801fb6727781275692aecf10aa3da6d555614'
_REFLECTOR_SCORING_DIGEST = '0de0d63d09b80bdb0df912572dd766a1cd6d872e4bd005bdbf0ef3cd822c15b4'
_EXACT_EDGE_REFLECTOR_SCORING_DIGEST = '07751cef80e4d7fd18657fc3cbfd7e638a59c9ea6b20ef0dec6b8bee2646cf15'
_NO_ECHO_PILOT_SCORING_DIGEST = '4c09e011a370c7a31910725494cf78bb5e094febfffc88815ef0d3fdf7f5f1b2'
_RECOVERY_SCORING_DIGEST = 'fbadf9743e15a732badef55ee0cb5f543c4b33ea68bbac79927babf6db4c93ce'

_COMPLETENESS_SCORING_DIGEST = '5bc0a790951d382eacec75800809c6a2b6df23eac9f9c6c907753fa2a028ec0e'
_COMPOSABLE_EXECUTION_SCORING_DIGEST = '1465cfdc67b9fc6cbea69e4ea1a1501f10cfdc20222d9f28c3ec8e5bab3e88a0'
_SHARED_PRUNING_SCORING_DIGEST = '3a10afb571ea80a15bd0e96b260cde93f8b87713731a83ac460c6c212d15830e'
_RETRIEVED_HYBRID_SCORING_DIGEST = '54b426b03769a0a7709ca11a336c5d01f62dd3d148ff2634c6edb1cc6bcdd2c4'
_RETRIEVED_HYBRID_PROVIDER_LIMIT_DIGEST = 'be84c2e4bab72b4789009edb017326e43fc7cc815a7f84dc086235741f56cd25'
_DENSE_HYBRID_SCORING_DIGEST = '58262b4e9089c89a4d76538e1ccbefc426263603ef8f839a2f42b968f15206d9'

# Shared retained packet projection preserves v4 graph and proof semantics.
_SHARED_RETAINED_ORIGIN_SCORING_DIGEST = 'dd72cda8a9e32561408ae19e32d944ce43923091d057771a561ebe92c51c03c8'
_INTEGRATED_RETAINED_ORIGIN_SCORING_DIGEST = 'b96923f8f1f6bf2cf3d229abb03d998cd1d3337daabfcc5a6072b4749cc29c7e'
# The merged retained-origin and retrieval paths use the same scoring rules.
_INTEGRATED_RETRIEVAL_SCORING_DIGEST = 'af320c7af31a07603178fc8e54b1e2194cd779b9196c68879443b895576c0bf1'
# The bundled workload verifies the same ordered Sources and references.
_BUNDLED_WORKLOAD_SCORING_DIGEST = 'f0f82f8db13658609b2f94a9629201658366534c486a6b00b96edca0f5c05c60'


def benchmark_v4_scoring_identity(digest: str) -> str:
    """Group reviewed compatible scoring revisions without changing frozen digests."""
    if digest in (_V2_PROMPT_COMPATIBLE_SCORING_DIGEST, _AGENT_DESIGN_SCORING_DIGEST,
                  _UNIFIED_RUN_SCORING_DIGEST, _PARALLEL_DISCOVERY_SCORING_DIGEST,
                  _REASONED_RECONCILIATION_SCORING_DIGEST, _HYBRID_RECONCILIATION_SCORING_DIGEST,
                  _RELIABILITY_SPRINT_SCORING_DIGEST, _REFLECTOR_SCORING_DIGEST, _EXACT_EDGE_REFLECTOR_SCORING_DIGEST,
                  _NO_ECHO_PILOT_SCORING_DIGEST, _RECOVERY_SCORING_DIGEST, _COMPLETENESS_SCORING_DIGEST,
                  _COMPOSABLE_EXECUTION_SCORING_DIGEST, _SHARED_PRUNING_SCORING_DIGEST, _RETRIEVED_HYBRID_SCORING_DIGEST,
                  _RETRIEVED_HYBRID_PROVIDER_LIMIT_DIGEST, _DENSE_HYBRID_SCORING_DIGEST,
                  _SHARED_RETAINED_ORIGIN_SCORING_DIGEST, _INTEGRATED_RETAINED_ORIGIN_SCORING_DIGEST,
                  _INTEGRATED_RETRIEVAL_SCORING_DIGEST, _BUNDLED_WORKLOAD_SCORING_DIGEST):
        return _LEGACY_V4_SCORING_DIGEST
    return digest


def dependency_versions() -> dict[str, str]:
    packages = ('pydantic', 'pydantic-core', 'langchain-core', 'langchain-deepseek',
                'langchain-openai', 'openai', 'langsmith', 'httpx', 'httpcore')
    return {package: importlib.metadata.version(package) for package in packages}


def _provenance(extractor_version: ExtractorVersion = 'v1', *, parallel_discovery: bool = False,
                reconciliation: str | None = None, reflection: str | None = None) -> dict[str, Any]:
    def git(*args: str) -> str | None:
        try:
            result = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True)
        except FileNotFoundError:
            return None
        return result.stdout.strip() if result.returncode == 0 else None
    prompts: dict[str, str] = ({role: worker_prompt(role) for role in WORKER_ROLES}
                              if parallel_discovery or reconciliation or reflection else {
        'extraction': EXTRACTION_PROMPT,
        'sourced_extraction': sourced_extraction_prompt(extractor_version),
        'resolution': RESOLUTION_PROMPT,
    })
    if reconciliation is not None:
        prompts['reconciliation'] = reconciliation
    if reflection is not None:
        prompts['reflection'] = reflection
    return {'git_sha': git('rev-parse', 'HEAD'),
            'dirty': bool(git('status', '--porcelain')),
            'dependencies': dependency_versions(),
            'code': code_snapshot(),
            'prompts': prompts,
            'prompt_hashes': {stage: checksum(prompt.encode()) for stage, prompt in prompts.items()}}


def _safe_id(value: str) -> str:
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', value):
        raise ValueError('Invalid artifact ID')
    return value


def _require_reflector_contract(plan: RunPlan) -> str:
    from private_client_graph.extraction.reflector_exact_edge import reflection_prompt_for_version, reflection_schema_for_version
    from .retained_inputs import value_digest

    design = plan.benchmark_design()
    version = design.label.version
    prompt = reflection_prompt_for_version(version)
    schema = reflection_schema_for_version(version).model_json_schema()
    if (dict(design.prompt_hashes)['reflection'] != checksum(prompt.encode())
            or design.response_schema_sha256 != value_digest(schema)):
        raise ValueError('Reflector implementation differs from its versioned prompt or response schema')
    return prompt


def _recovery_provenance(plan: RunPlan) -> dict[str, Any]:
    from .agent_designs import recovery_prompts, recovery_schema_digest
    from .recovery_inputs import recovery_execution_commitment

    design = plan.benchmark_design()
    prompts = recovery_prompts(design.label.version)
    prompt_hashes = {stage: checksum(prompt.encode()) for stage, prompt in prompts.items()}
    schema_hash = recovery_schema_digest()
    if prompt_hashes != dict(design.prompt_hashes) or schema_hash != design.response_schema_sha256:
        raise ValueError('Recovery prompts or schemas differ from their versioned design')
    return {'prompts': prompts, 'prompt_hashes': prompt_hashes,
            'response_schema_sha256': schema_hash,
            'recovery_execution': recovery_execution_commitment()}


def _verify_recovery_commitment(plan: RunPlan, provenance: dict[str, Any]) -> None:
    if any(provenance.get(key) != value for key, value in _recovery_provenance(plan).items()):
        raise ValueError('Recovery implementation differs from its frozen prompts, schema or execution commitment')


def _completeness_provenance(design: 'AgentDesign') -> dict[str, Any]:
    from private_client_graph.extraction.evidence_completeness import (
        COMPLETENESS_PROMPT, COMPLETENESS_SEARCH_PROMPT, completeness_selection_prompt,
        COMPLETENESS_INPUT_LIMIT, COMPLETENESS_OUTPUT_LIMIT, CompletenessResponse, CompletenessSearchResponse,
    )
    from .agent_designs import completeness_selector_version
    from .provider import REFLECTOR_BASE_URL
    from .retained_inputs import value_digest

    prompts = {'completeness': COMPLETENESS_PROMPT, 'completeness_search': COMPLETENESS_SEARCH_PROMPT,
               'completeness_selection': completeness_selection_prompt(completeness_selector_version(design.label.version))}
    hashes = {stage: checksum(prompt.encode()) for stage, prompt in prompts.items()}
    schema = value_digest({'search': CompletenessSearchResponse.model_json_schema(),
                           'additions': CompletenessResponse.model_json_schema()})
    if hashes != dict(design.prompt_hashes) or schema != design.response_schema_sha256:
        raise ValueError('Completeness prompts or schemas differ from their versioned design')
    return {'prompts': prompts, 'prompt_hashes': hashes, 'response_schema_sha256': schema,
            'completeness_execution': {'version': 2 if design.label.version >= 3 else 1,
                'input_tokens': COMPLETENESS_INPUT_LIMIT,
                'output_tokens': COMPLETENESS_OUTPUT_LIMIT, 'retries': 0, 'base_url': REFLECTOR_BASE_URL,
                'thinking': 'disabled', 'response_format': 'json_object',
                'scanner_sha256': checksum((ROOT / 'private_client_graph/extraction/recovery_search.py').read_bytes())}}


class Bundle:
    """One experiment's immutable manifest and persistent attempt ledger."""
    def __init__(self, path: Path, manifest: dict[str, Any]):
        self.path = path
        self.manifest = manifest
        self.check_funding_dispatch: Callable[[], None] = lambda: None
        plan_types: dict[int, type[ExperimentPlan]] = {1: ExperimentPlan, 2: FiniteExperimentPlan,
            3: FiniteExperimentPlan, 4: RunPlan, 5: RetainedGraphPlan}
        self.plan = plan_types[manifest['schema_version']].model_validate(manifest['plan'])
        if isinstance(self.plan, RunPlan) and self.plan.agent_design is not None:
            hashes = manifest['provenance']['prompt_hashes']
            if any(hashes.get(stage) != digest for stage, digest in self.plan.agent_design.prompt_hashes.items()):
                raise ValueError('Frozen prompts do not match the Agent Design commitment')
            if self.plan.uses_final_supported_response:
                from private_client_graph.extraction.final_supported_relationships import FinalSupportedResponse
                from .retained_inputs import value_digest

                expected = self.plan.benchmark_design().response_schema_sha256
                frozen = manifest['provenance'].get('response_schema_sha256', expected)
                if frozen != expected or value_digest(FinalSupportedResponse.model_json_schema()) != expected:
                    raise ValueError('Hybrid response schema differs from the frozen Agent Design commitment')
            if self.plan.is_reflection:
                prompt = _require_reflector_contract(self.plan)
                if manifest['provenance']['prompts'].get('reflection') != prompt:
                    raise ValueError('Reflection prompt differs from the frozen Agent Design commitment')
                if (manifest['provenance'].get('response_schema_sha256')
                        != self.plan.benchmark_design().response_schema_sha256):
                    raise ValueError('Reflection response schema differs from the frozen Agent Design commitment')
            if self.plan.is_evidence_recovery:
                _verify_recovery_commitment(self.plan, manifest['provenance'])
            if self.plan.is_completeness and any(
                    manifest['provenance'].get(key) != value
                    for key, value in _completeness_provenance(self.plan.benchmark_design()).items()):
                raise ValueError('Completeness implementation differs from the frozen commitment')
        self.task_ledger = Path(manifest['task_ledger'])
        self.authorization_id: str | None = None

    @classmethod
    def create(cls, path: Path, plan: ExperimentPlan, *, task_ledger: Path | None = None) -> "Bundle":
        from .agent_designs import executable_recovery_contract, executable_reflector_contract
        from .provider import reconciliation_prompt

        if isinstance(plan, RunPlan) and plan.benchmark_v4_sha256 and plan.agent_design is None:
            plan = plan.model_copy(update={'agent_design': plan.benchmark_design().commit()})
        if (isinstance(plan, RunPlan) and plan.uses_final_supported_response
                and plan.agent_design != plan.benchmark_design().commit()):
            raise ValueError('New Hybrid Runs require the current prompt commitment')
        if (isinstance(plan, RunPlan) and plan.is_evidence_recovery
                and not executable_recovery_contract(plan.agent_design)):
            raise ValueError('New Evidence Recovery Runs require the current planning contract')
        reconciliation = (reconciliation_prompt(hybrid=plan.uses_final_supported_response, retrieved=plan.is_retrieved_reconciliation)
                          if isinstance(plan, RunPlan) and plan.is_reconciliation else None)
        reflection = None
        if isinstance(plan, RunPlan) and plan.is_reflection:
            if not executable_reflector_contract(plan.agent_design):
                raise ValueError('New Reflector Runs require the current contract')
            reflection = _require_reflector_contract(plan)
        path.mkdir(parents=True, exist_ok=False)
        manifest: dict[str, Any] = {'schema_version': plan.plan_version if isinstance(plan, (FiniteExperimentPlan, RetainedGraphPlan)) else 1, 'experiment_id': uuid4().hex,
                    'created_at': utc_now(), 'plan': plan.model_dump(mode='json'),
                    'task_ledger': str((task_ledger or ROOT / 'runs/research/task-ledgers' / plan.task_id).resolve()),
                    'provenance': _provenance(plan.extractor_version if isinstance(plan, RunPlan) else 'v1',
                                              parallel_discovery=isinstance(plan, RunPlan) and plan.is_parallel_discovery,
                                              reconciliation=reconciliation, reflection=reflection)}
        if isinstance(plan, RunPlan) and plan.benchmark_v4_sha256:
            manifest['provenance']['extractor_version'] = plan.extractor_version
            manifest['provenance']['benchmark_v4_scoring_sha256'] = benchmark_v4_scoring_digest()
            if plan.is_evidence_recovery:
                manifest['provenance'].update(_recovery_provenance(plan))
            if plan.is_completeness:
                manifest['provenance'].update(_completeness_provenance(plan.benchmark_design()))
        if isinstance(plan, RunPlan) and (plan.uses_final_supported_response or plan.is_reflection):
            manifest['provenance']['response_schema_sha256'] = plan.benchmark_design().response_schema_sha256
        write_json_once(path / 'manifest.json', manifest)
        write_json_once(path / 'manifest-checksum.json', checksum((path / 'manifest.json').read_bytes()))
        return cls(path, manifest)

    @classmethod
    def open(cls, path: Path) -> "Bundle":
        data = (path / 'manifest.json').read_bytes()
        if checksum(data) != json.loads((path / 'manifest-checksum.json').read_text()):
            raise ValueError('Manifest checksum mismatch')
        manifest = json.loads(data)
        if manifest['schema_version'] not in (1, 2, 3, 4, 5):
            raise ValueError('Unsupported artifact schema version')
        return cls(path, manifest)

    @contextmanager
    def execution_lock(self, *, read_only: bool = False, wait: bool = False) -> Iterator[None]:
        path = self.path / '.execution.lock'
        busy = 'Another process is executing this experiment'
        try:
            stream = path.open('r' if read_only else 'a')
        except FileNotFoundError:
            if not read_only:
                raise
            # An unstarted Run may have no lock. Reject a snapshot that raced its first execution.
            try:
                yield
            finally:
                if path.exists():
                    raise ValueError(busy) from None
            return
        mode = fcntl.LOCK_SH if read_only else fcntl.LOCK_EX
        with stream:
            try:
                fcntl.flock(stream, mode if wait else mode | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError(busy) from error
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)

    @property
    def attempt_count(self) -> int:
        return len(list((self.path / 'attempts').glob('*.started.json')))

    @property
    def task_attempt_count(self) -> int:
        if self.plan.kind == 'demonstration':
            return self.attempt_count
        if self.plan.kind == 'live_experiment':
            from .live_accounting import task_state
            return task_state(self.task_ledger)['used']
        return len(list(self.task_ledger.glob('*.json')))

    def reserve(self, attempt_id: str, request: dict[str, Any], *, commitment: dict[str, Any] | None = None) -> bool:
        """Reserve a provider call, returning false when a shared reservation is recovered."""
        path = self.path / 'attempts' / f'{_safe_id(attempt_id)}.started.json'
        record = {'attempt_id': attempt_id, 'started_at': utc_now(),
                  'request': request, 'status': 'uncertain'}
        if commitment is not None:
            record['commitment'] = commitment
        if self.plan.kind == 'demonstration':
            self._reserve_demonstration(path, record)
            return True

        if self.plan.kind == 'live_experiment':
            from .live_accounting import reserve
            return reserve(self, path, record)
        return self._reserve_paid_attempt(path, record)

    def reserve_pair(self, requests: Mapping[str, dict[str, Any]]) -> bool:
        """Admit both fresh worker attempts together before either may be dispatched."""
        if len(requests) != 2:
            raise ValueError('Discovery requires a pair of worker requests')
        entries = [(self.path / 'attempts' / f'{_safe_id(attempt_id)}.started.json',
                    {'attempt_id': attempt_id, 'started_at': utc_now(),
                     'request': request, 'status': 'uncertain'})
                   for attempt_id, request in requests.items()]
        if self.plan.kind == 'live_experiment':
            from .live_accounting import reserve_pair
            return reserve_pair(self, entries)
        if self.plan.kind != 'demonstration':
            raise ValueError('Discovery pairs require a demonstration or approved live Run')
        if self.attempt_count + len(entries) > self.plan.max_calls:
            raise BudgetExceeded('Frozen matrix allowance exhausted')
        for path, _ in entries:
            if path.exists():
                raise FileExistsError(path)
        for path, record in entries:
            write_json_once(path, record)
        return True

    def _reserve_demonstration(self, path: Path, record: dict[str, Any]) -> None:
        self._check_budget(path)
        write_json_once(path, record)

    def _reserve_paid_attempt(self, path: Path, record: dict[str, Any]) -> bool:
        self.task_ledger.mkdir(parents=True, exist_ok=True)
        with (self.task_ledger / '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self._validate_task_ledger()
            shared = self._task_reservation_path(record['attempt_id'])
            if self._recover_bundle_reservation(path, shared):
                return False
            self._check_budget(path)
            if self.task_attempt_count >= self._task_call_limit():
                raise BudgetExceeded('Shared task allowance exhausted; approval required')
            write_json_once(shared, record)
            write_json_once(path, record)
            return True

    def _validate_task_ledger(self) -> None:
        for previous in self.attempts():
            if not self._task_reservation_path(previous['attempt_id']).exists():
                raise ValueError('Task ledger is incomplete; restore it before paid execution')

    def _task_reservation_path(self, attempt_id: str) -> Path:
        return self.task_ledger / f"{self.manifest['experiment_id']}-{attempt_id}.json"

    @staticmethod
    def _recover_bundle_reservation(path: Path, shared: Path) -> bool:
        if shared.exists() and not path.exists():
            # Recover a crash between the task-wide and bundle reservations.
            write_json_once(path, json.loads(shared.read_text()))
            return True
        return False

    def _task_call_limit(self) -> int:
        return 5 if self.plan.kind == 'task_a_diagnostic' else 38

    def _check_budget(self, path: Path) -> None:
        if path.exists():
            raise FileExistsError(path)
        if self.attempt_count >= self.plan.max_calls:
            raise BudgetExceeded('Task call allowance exhausted; obtain approval before more calls')

    def complete(self, attempt_id: str, observation: dict[str, Any]) -> None:
        started = self.path / 'attempts' / f'{_safe_id(attempt_id)}.started.json'
        if not started.exists():
            raise ValueError('Cannot finish an unreserved attempt')
        finished = self.path / 'attempts' / f'{attempt_id}.finished.json'
        write_json_once(finished,
                        {**observation, 'attempt_id': attempt_id, 'finished_at': utc_now()})
        from .rolling_funding import settle_funding

        settle_funding(self, json.loads(started.read_bytes()), finished)
        if isinstance(self.plan, (RunPlan, RetainedGraphPlan)) and not attempt_id.startswith('evidence-'):
            from .live_accounting import require_graph_usage_within_approval
            require_graph_usage_within_approval(self.plan, observation)
            if observation.get('response') is not None and 'wallet_hold' in json.loads(started.read_text()):
                from .provider import ModelResponse
                from .live_accounting import settle_wallet_run_attempt

                settle_wallet_run_attempt(self, attempt_id, ModelResponse.model_validate(observation['response']))

    def attempts(self) -> list[dict[str, Any]]:
        attempts = []
        for path in sorted((self.path / 'attempts').glob('*.started.json')):
            start = json.loads(path.read_text())
            finish = path.with_name(path.name.replace('.started.', '.finished.'))
            attempts.append({**start, **(json.loads(finish.read_text()) if finish.exists() else {})})
        return attempts

    def attempt(self, attempt_id: str) -> dict[str, Any] | None:
        return next(
            (attempt for attempt in self.attempts() if attempt['attempt_id'] == attempt_id),
            None,
        )

    def save_result(self, result_id: str, result: dict[str, Any]) -> None:
        write_json_once(self._result_path(result_id), result)

    def has_result(self, result_id: str) -> bool:
        return self._result_path(result_id).exists()

    def _result_path(self, result_id: str) -> Path:
        return self.path / 'results' / f'{_safe_id(result_id)}.json'

    def results(self) -> list[dict[str, Any]]:
        from .results import ResearchResult

        if isinstance(self.plan, RetainedGraphPlan):
            from .retained_graph import RetainedGraphResult
            return [RetainedGraphResult.model_validate_json(path.read_text()).model_dump(mode='json')
                    for path in sorted((self.path / 'results').glob('*.json'))]
        return [
            ResearchResult.model_validate_json(path.read_text()).model_dump(mode='json')
            for path in sorted((self.path / 'results').glob('*.json'))
        ]
