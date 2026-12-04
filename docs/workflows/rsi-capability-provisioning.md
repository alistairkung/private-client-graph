# RSI capability provisioning

The CPU package profile adds reviewed general-purpose Python distributions to
an immutable candidate runtime. A candidate submits exact package pins. Trusted
provisioning resolves the complete dependency closure, downloads wheel artifacts
from the configured public index, verifies the generated hashes and publishes
an offline install layer. Candidate code has no package or model download access.

## Initial catalogue

This lane uses a small, curated CPU catalogue with finite package versions.
Package profiles are optional; a candidate can continue to use its parent
runtime. The initial selections cover:

- lexical retrieval and graphs: `bm25s`, `rank-bm25`, `networkx`;
- vector and numerical work: `numpy`, `scipy`, `scikit-learn`, `faiss-cpu`;
- local vector storage client: `qdrant-client`;
- Model tooling includes `tokenizers` and `transformers`.

Chroma and Sentence Transformers remain candidates for a later profile.
ONNX Runtime 1.21.0 is excluded because its `coloredlogs` dependency ships
an executable `.pth` startup hook. Model weights require a separate profile.

Catalogue entries are independent of any particular candidate architecture.
The finite catalogue approves exact versions of directly requested packages.
The resolver selects transitive dependencies from the same PyPI index and
locks the complete closure to exact versions with SHA-256 hashes.

The first profile requires an approved RSI runtime image with CPython 3.11
under `/opt/venv`, `uv` on its executable path, and glibc 2.28 or later
on Linux x86_64 or arm64. The resolver accepts compatible binary wheels
from PyPI and rejects source archives, VCS references, direct URL
requirements, additional indexes and executable `.pth` hooks.

## Trusted API

The public types are in `private_client_graph.rsi.provisioning`:

```python
profile = provision_profile(
    request,
    owner_output_directory,
    base_image_reference='pcg-rsi@sha256:<approved-image-digest>',
)
```

The resolver is trusted host code. Its caller must configure the host or
container's external egress policy to permit only PyPI index metadata and
`files.pythonhosted.org` wheel downloads, while denying all other destinations.
The resolver strips inherited package-manager configuration and credentials.
Its commands use exact requested pins, emit a full hash lock, download binary
artifacts only, and reject dependency lock entries that are not pinned and
hashed. The returned wheelhouse is checked against compressed byte and package
limits before reading wheel metadata. The verifier also caps archive members
and the amount of metadata it decompresses per wheel.

The trusted operation retains `request.json`, `requirements.txt`, `build.json`,
the verified `wheelhouse/`, `Dockerfile`, `image.iid`, and final
`profile.json` under the owner-selected output directory. OCI labels bind the
request, dependency lock, base image, candidate commit, candidate tree and
recipe manifest to the built image. The manifest commits to the Dockerfile,
the pinned base reference and the selected wheel artifacts.

`verify_wheelhouse` rechecks that the directory contains exactly the committed
wheel filenames, bytes, sizes, and hashes. `install_offline` accepts only that
verified wheelhouse and the hash lock, then invokes `uv` with offline mode and
no index. The image builder must run this installation in a disposable derived
image build, install into the candidate environment's Python path, and capture
the resulting immutable image digest. The derived image must run with network
disabled. Its builder must not expose credentials or protected material.

The current Python API limits the number of packages, resolver/install time,
published wheel bytes, and installed bytes. Deployment still needs a bounded
temporary volume and CPU/memory limits for the resolver subprocess: post-download
size checks do not by themselves limit scratch disk use while an untrusted or
unexpected package is being resolved. The image build context and resulting
image size also need a host-level quota. Fail the profile when any reported
limit is exceeded. Never extend an authorization by silently raising a quota.

## Profile identity and accounting

`ProvisionedPackageProfile` commits to the candidate Git commit and tree, the
canonical request digest, canonical requirements lock digest, every wheel's
source/name/version/file/size/hash, the immutable base and derived image
digests, and the retained recipe digest. It records compressed wheel bytes,
installed overlay bytes, wall-clock build time rounded up to whole seconds,
and Docker's reported total image size in bytes, including inherited layers.
The image store quota governs disk consumption. The receipt's `digest`
property is a canonical JSON SHA-256 commitment for registry admission. A
registry must recompute and check that digest, verify candidate lineage, and
record the profile receipt with Evaluation before running the candidate.

The image digest commits to runtime packages and system libraries. Separate
model weights or local services are not provisioned in this first lane:
requests for either are rejected. A later profile can add a content-addressed
model artifact cache with its own source, hash, storage quota and inference
accounting, and service profiles with explicit image/configuration commitments.
Until that profile exists, no model download, daemon or external service is
available to candidate execution.

## Resource and isolation boundary

The intended flow is:

```text
candidate package pins
  -> trusted policy admission
  -> network-restricted resolver and bounded artifact cache
  -> hash-verified CPU wheels and lock
  -> network-disabled derived image build
  -> immutable profile receipt
  -> Evaluation selects the receipt's exact image
```

The coding and evaluation containers do not receive package credentials, a
registry credential, model cache credentials, or general network access. The
package index is fixed by trusted code; it cannot be overridden by candidate
configuration. The trusted registry retains the provisioning measurements
and Evaluation records the profile and image commitments with the candidate.

## Owner command and protected evaluation

Discover admitted versions without a build. Run the build command from the
trusted host with an owner-only output parent and an already available,
digest-pinned Linux base image.

```text
python -m private_client_graph.rsi.profile_cli catalog
python -m private_client_graph.rsi.profile_cli build --request REQUEST.json --output OWNER_DIR/PROFILE --base-image IMAGE@sha256:DIGEST
```

Pass the owner publication directory to
`register_provisioned_implementation()`. The registry checks the build
recipe, request, lock, wheel bytes, retained image ID, compatible base layers,
image size and OCI labels before testing the sealed candidate in the derived
sandbox. It checks the owner's build-time and installed-overlay measurements
against the authorized limits and independently measures the retained wheels and
Docker's reported total image size. Previously built publications with the
original labels retain their receipt identity and can be admitted with a
complete retained recipe.
Each distinct test result is retained by digest, including failures, so an
owner can retry the same profile. Admission records the passing test receipt
and its package profile. A same-image child inherits these runtime commitments
after passing its own implementation tests. A recorded comparison with a changed
runtime requires explicit `allow_profile_change=True` and returns both
image commitments. The frozen live lane retains its original image.

An Arm64 rehearsal resolved one NumPy wheel through the broker and installed
it offline. The wheel was 14,312,005 bytes and the installed overlay was
49,878,705 bytes. The same synthetic response scored and replayed with
Graph F1 1.0 on both the base and derived images. The rehearsal verifies
runtime selection and replay on one synthetic fixture.

The separate [offline model asset rehearsal](rsi-model-rehearsal.md) exercises
owner-side model staging and synthetic vector retrieval in a standalone
network-disabled worker.
