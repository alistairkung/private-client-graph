"""Candidate-side worker for the application analyze interface."""
from importlib import import_module
import json
import sys

import httpx
from pydantic import TypeAdapter, ValidationError

from private_client_graph.models.source import Source


def _write(packet: dict) -> None:
    print(json.dumps(packet), flush=True)


def _complete(request: httpx.Request) -> httpx.Response:
    _write({'kind': 'complete', 'body': json.loads(request.content)})
    reply = json.loads(sys.stdin.readline())
    return httpx.Response(200, json=reply['response'])


def main() -> None:
    analyze = import_module('private_client_graph.candidate').analyze
    sources = TypeAdapter(list[Source]).validate_python(json.loads(sys.stdin.readline())['sources'])
    try:
        with httpx.Client(transport=httpx.MockTransport(_complete), trust_env=False) as client:
            extraction, state = analyze(sources, client)
    except ValidationError:
        _write({'kind': 'error', 'error': 'validation'})
    except RuntimeError:
        _write({'kind': 'error', 'error': 'runtime'})
    else:
        _write({'kind': 'analyzed', 'extraction': extraction.model_dump(mode='json'),
                'state': state.model_dump(mode='json')})


if __name__ == '__main__':
    main()
