"""Fixed frame and seed protocol, shared by the owner and isolated worker."""

from hashlib import sha256
import json
from math import fsum, sqrt
from pathlib import Path
import re
import struct
import sys

DIMENSIONS = 384
MAX_QUERIES = 128
MAX_HITS = 10
MAX_VECTORS = 1024
FRAME_BYTES = 64 * 1024  # Includes the newline delimiter.
CPUS = 1
MEMORY_MIB = 512
PIDS = 32
READY_SECONDS = 2
REQUEST_SECONDS = 5
SERVICE_SECONDS = 15
ROW = struct.Struct(f'<64s{DIMENSIONS}f')
_CONFIG = {
    'protocol': 'exact-vector-v1',
    'dimensions': DIMENSIONS,
    'max_queries': MAX_QUERIES,
    'max_hits': MAX_HITS,
    'max_vectors': MAX_VECTORS,
    'frame_bytes': FRAME_BYTES,
    'cpus': CPUS,
    'memory_mib': MEMORY_MIB,
    'pids': PIDS,
    'ready_seconds': READY_SECONDS,
    'request_seconds': REQUEST_SECONDS,
    'service_seconds': SERVICE_SECONDS,
}
_DOCUMENT_ID = re.compile(rb'[a-z0-9][a-z0-9._-]{0,62}')


def configuration() -> bytes:
    return json.dumps(_CONFIG, sort_keys=True, separators=(',', ':')).encode()


def frame(packet: dict) -> bytes:
    encoded = json.dumps(packet, separators=(',', ':'), allow_nan=False).encode() + b'\n'
    if len(encoded) > FRAME_BYTES:
        raise ValueError('Vector-service frame exceeds the byte ceiling')
    return encoded


def packet(line: bytes) -> dict:
    if not line.endswith(b'\n') or len(line) > FRAME_BYTES:
        raise ValueError('Expected one bounded vector-service frame')
    value = json.loads(line.decode('utf-8'), object_pairs_hook=_unique_keys)
    if not isinstance(value, dict):
        raise ValueError('Expected a JSON object in the vector-service frame')
    return value


def read_seed(data: bytes) -> dict[str, tuple[tuple[float, ...], float]]:
    if not data or len(data) % ROW.size or len(data) > MAX_VECTORS * ROW.size:
        raise ValueError('Vector-service seed has an invalid row count or length')
    index = {}
    for padded_id, *values in ROW.iter_unpack(data):
        document_id = padded_id.rstrip(b'\0')
        if not _DOCUMENT_ID.fullmatch(document_id):
            raise ValueError('Vector-service seed contains an invalid document ID')
        key = document_id.decode('ascii')
        if key in index:
            raise ValueError('Vector-service seed contains a duplicate document ID')
        index[key] = (tuple(values), _norm(values))
    return index


def request(value: dict) -> tuple[tuple[float, ...], int]:
    if set(value) != {'kind', 'vector', 'top_k'} or value['kind'] != 'search':
        raise ValueError('Unsupported vector-service request')
    top_k = value['top_k']
    if type(top_k) is not int or not 1 <= top_k <= MAX_HITS:
        raise ValueError('Vector-service top_k is outside the permitted range')
    vector = value['vector']
    if type(vector) not in (list, tuple) or len(vector) != DIMENSIONS:
        raise ValueError('Vector-service queries require exactly 384 components')
    if any(type(component) not in (int, float) or not -1 <= component <= 1
           for component in vector):
        raise ValueError('Expected finite numeric vector components in [-1, 1]')
    fp32 = struct.unpack(f'<{DIMENSIONS}f', struct.pack(f'<{DIMENSIONS}f', *vector))
    _norm(fp32)
    return fp32, top_k


def search(index: dict[str, tuple[tuple[float, ...], float]], query: tuple[float, ...],
           top_k: int) -> list[dict]:
    query_norm = _norm(query)
    ranked = []
    for document_id, (values, norm) in index.items():
        score = fsum(left * right for left, right in zip(query, values, strict=True))
        cosine = max(-1.0, min(1.0, score / (norm * query_norm)))
        ranked.append((cosine, document_id))
    ranked.sort(key=lambda entry: (-entry[0], entry[1]))
    return [{'id': document_id, 'cosine': cosine} for cosine, document_id in ranked[:top_k]]


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Vector-service frames require distinct keys')
    return result


def _norm(values: tuple[float, ...] | list[float]) -> float:
    squared_norm = fsum(value * value for value in values)
    if not 0.99999 <= squared_norm <= 1.00001:
        raise ValueError('Vector-service vectors must be finite and normalized')
    return sqrt(squared_norm)


def _verified_input(path: str, ceiling: int, expected_sha256: str) -> bytes:
    with Path(path).open('rb') as stream:
        content = stream.read(ceiling + 1)
    if len(content) > ceiling or sha256(content).hexdigest() != expected_sha256:
        raise ValueError('Vector-service mount differs from the owner commitment')
    return content


def _serve(seed_sha256: str, config_sha256: str) -> None:
    config = _verified_input('/service-config.json', FRAME_BYTES, config_sha256)
    if config != configuration():
        raise ValueError('Unsupported vector-service configuration')
    index = read_seed(_verified_input('/service-seed.bin', ROW.size * MAX_VECTORS, seed_sha256))
    _send({'kind': 'ready', 'config_sha256': config_sha256, 'seed_sha256': seed_sha256})
    for count in range(MAX_QUERIES + 1):
        line = sys.stdin.buffer.readline(FRAME_BYTES + 1)
        if not line:
            return
        if count == MAX_QUERIES:
            raise ValueError('Vector-service query ceiling reached')
        vector, top_k = request(packet(line))
        _send({'kind': 'result', 'hits': search(index, vector, top_k)})


def _send(value: dict) -> None:
    sys.stdout.buffer.write(frame(value))
    sys.stdout.buffer.flush()


if __name__ == '__main__':
    _serve(*sys.argv[1:])
