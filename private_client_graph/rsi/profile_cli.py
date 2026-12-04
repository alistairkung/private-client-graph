"""Discover approved CPU packages or provision one verified candidate profile."""
import argparse
import json
from pathlib import Path

from .implementation import private_root
from .provisioning.contracts import PackageProfileRequest
from .provisioning.policy import CPU_PACKAGES, PACKAGE_SOURCE
from .provisioning.resolver import provision_profile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('catalog', help='Show approved exact package versions')
    build = actions.add_parser('build', help='Provision a package-only candidate profile on the trusted host')
    build.add_argument('--request', type=Path, required=True)
    build.add_argument('--output', type=Path, required=True)
    build.add_argument('--base-image', required=True, help='Approved locally present OCI reference pinned by digest')
    args = parser.parse_args()
    if args.action == 'catalog':
        print(json.dumps({
            'package_source': PACKAGE_SOURCE,
            'packages': {name: sorted(versions) for name, versions in CPU_PACKAGES.items() if versions},
        }, indent=2))
        return
    output = private_root(args.output.parent) / args.output.name
    request = PackageProfileRequest.model_validate_json(args.request.read_bytes())
    profile = provision_profile(request, output, base_image_reference=args.base_image)
    print(profile.model_dump_json(indent=2))


if __name__ == '__main__':
    main()
