"""Run a provider-free implementation without the Research Coordinator."""
import argparse
import json
from pathlib import Path

from .contracts import ImplementationRequest
from .implementation import implement


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', type=Path, required=True)
    parser.add_argument('--receipts', type=Path, required=True)
    parser.add_argument('--image', default='pcg-rsi:provider-free')
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--fixture', type=Path, required=True)
    args = parser.parse_args()
    request = ImplementationRequest.model_validate_json(args.request.read_bytes())
    responses = json.loads(args.fixture.read_bytes())
    result = implement(args.repository.resolve(), args.receipts, args.image, request, responses)
    print(result.model_dump_json(indent=2))
    if result.disposition != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
