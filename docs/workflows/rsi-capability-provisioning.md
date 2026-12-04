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
- CPU inference and model tooling: `onnxruntime`, `tokenizers`, `transformers`.

Chroma and Sentence Transformers remain catalogue candidates for a later
resource-reviewed profile; this initial finite package policy does not admit
them. Inference libraries alone do not provision model weights.

Catalogue entries are independent of any particular candidate architecture.
They are not recommendations or a statement that a package is required. The
request must pin an admitted version. The complete transitive closure is locked
to compatible Linux wheels and each wheel is verified against its SHA-256 hash. Packages outside the finite catalogue and version ranges fail closed.

The first profile supports Linux x86_64 and arm64, Python 3.11, and PyPI as its
only configured package index. Binary wheels only are allowed; source archives,
VCS references, direct URL requirements, extra indexes, and arbitrary index
configuration are refused. A candidate may not install packages itself.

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
hashed. The returned wheelhouse is verified before it is published.

The trusted operation retains `request.json`, `requirements.txt`, `build.json`,
the verified `wheelhouse/`, the Docker build context, `image.iid`, and final
`profile.json` under the owner-selected output directory. Five OCI labels bind
the request, dependency lock, base image, candidate commit and candidate tree
to the built image. Evaluation verifies all five labels and recomputes every
file hash before admission.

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
digests, and wheel, installed-size and build-time accounting. Its `digest`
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
configuration. Evaluation must bind the profile receipt and image digest to the
candidate identity, and record provisioning time, downloaded bytes, installed
bytes, image size, and any later model inference/resource use in the trusted
execution record.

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
recipe, request, lock, wheel bytes and image labels before testing the sealed
candidate in the derived sandbox. It records both the profile and the
independent test receipt commitments. A recorded comparison with a changed
runtime requires explicit `allow_profile_change=True` and returns both
image commitments. The frozen live lane retains its original image.

An Arm64 rehearsal resolved one NumPy wheel through the broker and installed
it offline. The wheel was 14,312,005 bytes and the installed overlay was
49,878,705 bytes. The same synthetic response scored and replayed with
Graph F1 1.0 on both the base and derived images. The rehearsal verifies
runtime selection and replay on one synthetic fixture.
