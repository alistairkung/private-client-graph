"""Local-only inference for the pinned BGE publisher graph and tokenizer."""
from base64 import urlsafe_b64encode
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from hashlib import file_digest, sha256
from importlib import import_module
from importlib.metadata import PackageNotFoundError, distribution
import os
from pathlib import Path
import platform
import re
import sys
from threading import Lock
from time import perf_counter
from typing import Protocol

import numpy as np
import numpy.typing as npt
from packaging.requirements import Requirement

from .dense_retrieval import DIMENSIONS
from .digests import value_digest

MODEL_ID = 'BAAI/bge-small-en-v1.5'
MODEL_REVISION = '5c38ec7c405ec4b44b94cc5a9bb96e735b38267a'
MODEL_SHA256 = '828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35'
TOKENIZER_SHA256 = 'd241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66'
ASSET_DIRECTORY = 'PCG_DENSE_MODEL_DIR'
RUNTIME_LOCK = Path(__file__).resolve().parents[2] / 'research' / 'dense-runtime-requirements.txt'
ASSETS = {'model.onnx': MODEL_SHA256, 'tokenizer.json': TOKENIZER_SHA256}
BATCH_SIZE = 8
TOKEN_LIMIT = 512
_LOAD_LOCK = Lock()


class TokenizedInput(Protocol):
    @property
    def ids(self) -> list[int]: ...
    @property
    def attention_mask(self) -> list[int]: ...
    @property
    def type_ids(self) -> list[int]: ...


class LocalTokenizer(Protocol):
    def encode_batch(self, inputs: list[str], *, add_special_tokens: bool) -> Sequence[TokenizedInput]: ...


class EncoderSession(Protocol):
    def run(self, output_names: list[str], input_feed: dict[str, npt.NDArray[np.int64]], /) -> list: ...


@dataclass(frozen=True)
class EncodedRows:
    vectors: npt.NDArray[np.float32]
    tokenize_seconds: float
    inference_seconds: float


@dataclass(frozen=True)
class EncoderStartup:
    asset_verification_seconds: float
    tokenizer_load_seconds: float
    model_load_seconds: float


@dataclass(frozen=True)
class DenseEncoder:
    tokenizer: LocalTokenizer
    session: EncoderSession
    environment: dict[str, str]
    startup: EncoderStartup
    assets: tuple[tuple[Path, tuple[int, ...]], ...] = ()

    def require_verified_assets(self) -> None:
        for path, original in self.assets:
            if _file_identity(path) != original:
                raise ValueError(f'Loaded dense artifact changed: {path.name}')

    def token_lengths(self, texts: Sequence[str]) -> tuple[int, ...]:
        return tuple(len(row.ids) for batch in _batches(texts) for row in self._tokenize(batch))

    def encode(self, texts: Sequence[str]) -> EncodedRows:
        pooled = []
        tokenize_seconds = inference_seconds = 0.0
        for batch in _batches(texts):
            started = perf_counter()
            inputs = _model_inputs(self._tokenize(batch))
            encoded = perf_counter()
            states, = self.session.run(['last_hidden_state'], inputs)
            if states.shape != (*inputs['input_ids'].shape, DIMENSIONS) or states.dtype != np.float32:
                raise ValueError('Dense model returned an unexpected FP32 hidden state')
            pooled.append(np.ascontiguousarray(states[:, 0, :], dtype='<f4'))
            tokenize_seconds += encoded - started
            inference_seconds += perf_counter() - encoded
        vectors = np.concatenate(pooled) if pooled else np.empty((0, DIMENSIONS), dtype='<f4')
        return EncodedRows(vectors, tokenize_seconds, inference_seconds)

    def _tokenize(self, texts: list[str]) -> Sequence[TokenizedInput]:
        return self.tokenizer.encode_batch(texts, add_special_tokens=True)


def trusted_encoder() -> DenseEncoder:
    directory = os.getenv(ASSET_DIRECTORY)
    if not directory:
        raise ValueError(f'Set {ASSET_DIRECTORY} to the verified local BGE model directory')
    with _LOAD_LOCK:
        encoder = _load(Path(directory).resolve(strict=True))
    encoder.require_verified_assets()
    return encoder


def verify_asset(path: Path, expected: str) -> bytes:
    """Return the bytes verified for local loading, so a path swap cannot substitute the graph."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Dense model asset unavailable: {path.name}')
    content = path.read_bytes()
    if sha256(content).hexdigest() != expected:
        raise ValueError(f'Dense model asset hash differs: {path.name}')
    return content


def _batches(texts: Sequence[str]) -> list[list[str]]:
    return [list(texts[start:start + BATCH_SIZE]) for start in range(0, len(texts), BATCH_SIZE)]


def _model_inputs(rows: Sequence[TokenizedInput]) -> dict[str, npt.NDArray[np.int64]]:
    width = max(len(row.ids) for row in rows)
    if width > TOKEN_LIMIT:
        raise ValueError(f'Dense input has {width} tokens, exceeding the {TOKEN_LIMIT}-token limit')
    return {key: np.asarray([values + [0] * (width - len(values)) for values in columns], dtype=np.int64)
            for key, columns in {'input_ids': [row.ids for row in rows],
                                 'attention_mask': [row.attention_mask for row in rows],
                                 'token_type_ids': [row.type_ids for row in rows]}.items()}


@lru_cache(maxsize=1)
def _load(directory: Path) -> DenseEncoder:
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    try:
        import onnxruntime as ort  # type: ignore[import-not-found,import-untyped]
        from tokenizers import Tokenizer  # type: ignore[import-not-found,import-untyped]
    except ImportError as error:
        raise ValueError('Install the pinned dense runtime before selecting Dense Hybrid Reconciliation') from error

    started = perf_counter()
    assets = tuple((directory / name, _file_identity(directory / name)) for name in ASSETS)
    model = verify_asset(directory / 'model.onnx', MODEL_SHA256)
    tokenizer_json = verify_asset(directory / 'tokenizer.json', TOKENIZER_SHA256)
    environment = _verified_environment(ort.get_build_info())
    verified = perf_counter()
    tokenizer = Tokenizer.from_str(tokenizer_json.decode())
    tokenizer.no_padding()
    tokenizer.no_truncation()
    if tokenizer.token_to_id('[PAD]') != 0:
        raise ValueError('Dense tokenizer padding differs from the frozen rule')
    tokenized = perf_counter()
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    options.use_deterministic_compute = True
    session = ort.InferenceSession(model, sess_options=options, providers=['CPUExecutionProvider'])
    if session.get_providers() != ['CPUExecutionProvider']:
        raise ValueError('Dense inference requires the registered CPU execution provider')
    startup = EncoderStartup(verified - started, tokenized - verified, perf_counter() - tokenized)
    return DenseEncoder(tokenizer, session, environment, startup, assets)


def _file_identity(path: Path) -> tuple[int, ...]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Dense model asset unavailable: {path.name}')
    status = path.stat()
    return status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns


def _verified_environment(onnx_build: str) -> dict[str, str]:
    lock = RUNTIME_LOCK.read_bytes()
    requirements = (Requirement(line.rstrip(' \\')) for line in lock.decode().splitlines()
                    if re.match(r'^\w[\w-]*==', line))
    pins = {requirement.name: str(requirement.specifier).removeprefix('==') for requirement in requirements
            if requirement.marker is None or requirement.marker.evaluate()}
    environment = {'python': sys.version, 'platform': platform.platform(), 'onnx_build': onnx_build,
                   'cpu_profile_sha256': value_digest(_cpu_profile()), 'runtime_lock_sha256': sha256(lock).hexdigest()}
    if not {'onnxruntime', 'tokenizers', 'numpy'} <= pins.keys():
        raise ValueError('Dense runtime lock is incomplete')
    for name, version in pins.items():
        try:
            installed = distribution(name).version
        except PackageNotFoundError as error:
            raise ValueError(f'Dense runtime dependency is unavailable: {name}') from error
        if installed != version:
            raise ValueError(f'Dense runtime dependency differs from its lock: {name}')
    environment['resolved_versions_sha256'] = value_digest(pins)
    for name in ('onnxruntime', 'tokenizers', 'numpy'):
        environment[name] = f'{pins[name]}:{_verify_distribution(name, pins[name])}'
    return environment


def _verify_distribution(name: str, version: str) -> str:
    try:
        installed = distribution(name)
    except PackageNotFoundError as error:
        raise ValueError(f'Dense runtime dependency is unavailable: {name}') from error
    if installed.version != version or not installed.files:
        raise ValueError(f'Dense runtime dependency differs from its lock: {name}')
    payload = []
    for item in installed.files:
        fingerprint = item.hash
        if fingerprint is None or not item.parts[0].startswith(name.replace('-', '_')):
            continue
        with Path(str(installed.locate_file(item))).open('rb') as stream:
            content = urlsafe_b64encode(file_digest(stream, fingerprint.mode).digest()).rstrip(b'=').decode('ascii')
        if content != fingerprint.value:
            raise ValueError(f'Dense runtime installed file differs from its wheel: {item}')
        payload.append((str(item), fingerprint.mode, content))
    if not payload:
        raise ValueError(f'Dense runtime distribution has no verifiable files: {name}')
    return value_digest(sorted(payload))


def _cpu_profile() -> tuple[str, ...]:
    if platform.system() == 'Darwin':
        # The sandbox can deny sysctl. Bind the kernel's CPU target and the
        # effective dispatch features reported by the pinned NumPy build.
        features = getattr(import_module('numpy._core._multiarray_umath'), '__cpu_features__', None)
        if not isinstance(features, dict) or not features:
            raise ValueError('Dense replay cannot identify the macOS CPU profile')
        return (platform.version(), *(f'{name}={value}' for name, value in sorted(features.items())))
    if platform.system() == 'Linux':
        keys = {'flags', 'Features', 'model name', 'vendor_id', 'cpu family', 'model',
                'stepping', 'CPU implementer', 'CPU architecture', 'CPU variant', 'CPU part', 'CPU revision'}
        return tuple(sorted({line for line in Path('/proc/cpuinfo').read_text().splitlines()
                             if line.split(':', 1)[0].strip() in keys}))
    raise ValueError('Dense replay requires a supported Linux or macOS CPU profile')
