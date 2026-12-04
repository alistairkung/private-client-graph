"""Replay the owner-only synthetic vector service in two independent containers."""

import argparse
import json
from pathlib import Path
import subprocess

from private_client_graph.rsi.provisioning._vector_worker import DIMENSIONS, configuration
from private_client_graph.rsi.provisioning.vector_service import open_synthetic_vector_service
from private_client_graph.rsi.sandbox import OutputLimit

_EXPECTED = (
    ('synthetic-east', 'synthetic-southeast', 'synthetic-north', 'synthetic-west'),
    ('synthetic-north', 'synthetic-east', 'synthetic-west', 'synthetic-southeast'),
    ('synthetic-west', 'synthetic-north', 'synthetic-southeast', 'synthetic-east'),
)


def rehearse(docker_socket: Path) -> dict:
    runs = []
    for _ in range(2):
        with open_synthetic_vector_service(docker_socket) as service:
            queries = ((1, 0), (0, 1), (-1, 0))
            results = [
                service.search((*coordinates, *([0] * (DIMENSIONS - 2))), top_k=4)
                for coordinates in queries
            ]
            if tuple(tuple(hit.id for hit in hits) for hits in results) != _EXPECTED:
                raise ValueError('Vector-service replay returned unexpected rankings')
            runs.append({
                'identity': service.identity.model_dump(mode='json'),
                'results': [[hit.model_dump(mode='json') for hit in hits] for hits in results],
            })
    if runs[0] != runs[1]:
        raise ValueError('Vector-service replay differed between fresh containers')
    return {
        'mode': 'standalone-synthetic-vector-service',
        'configuration': json.loads(configuration()),
        'paid_calls': 0,
        'runs': runs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--docker-socket', type=Path, required=True)
    args = parser.parse_args()
    try:
        report = rehearse(args.docker_socket)
    except (ValueError, OSError, RuntimeError, OutputLimit, subprocess.SubprocessError) as exc:
        parser.exit(1, f'Vector-service rehearsal failed: {exc}\n')
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
