# FTEC poster data and functional figures

[A0 quantitative asset pack](quantitative/README.md)

[Contact sheet](figures/contact-sheet.png) · [Figure captions and shortlist](CAPTIONS.md) · [Provenance and measurement coverage](COVERAGE.md) · [Canonical JSON](data/poster.json)

## Reproduce

Run from the repository root with Python 3.11 and the project lockfile.

```sh
uv run --locked python research/poster/extract.py --custody /absolute/path/to/private/benchmark-v3
uv run --locked --with matplotlib==3.10.8 python research/poster/render.py
uv run --locked pytest research/poster/test_poster.py
```

The extraction command uses the retained run tree in `runs/` and the same owner-only Benchmark v4 custody as Workbench. Pass `--runs` to use a relocated run tree and `--output` to write elsewhere. The renderer needs only the exported JSON and accepts `--data` and `--output`. The render command installs Matplotlib and its local plotting dependencies in a separate uv environment. Extraction uses local files and the existing evaluation and accounting code. Both commands run without model dispatch.

The export holds aggregate results, synthetic Condition IDs, operational metadata and input digests from synthetic studies. Retained source documents, quotations, raw provider bodies and reference graphs stay in their original custody.

## Tables

| CSV | Grain |
| --- | --- |
| [v4_designs.csv](data/v4_designs.csv) | One equal-arm row per Workbench comparable Agent Design |
| [v4_arms.csv](data/v4_arms.csv) | One Workbench row per design and arm, including score bounds, lineage, usage, cost and time |
| [v4_conditions.csv](data/v4_conditions.csv) | One delivered or unavailable outcome per arm and Condition, with Benchmark v4 U8 identified as consensus |
| [v4_proof_targets.csv](data/v4_proof_targets.csv) | One semantic Evidence target per arm where target details reconcile with the adopted score bounds |
| [v4_retrieval_savings.csv](data/v4_retrieval_savings.csv) | Historical matched input or cost savings by treatment, comparator, metric and scope |
| [v4_full_roster_arms.csv](data/v4_full_roster_arms.csv) · [v4_supplementary_designs.csv](data/v4_supplementary_designs.csv) | Full-roster Reflector-led Recovery and Completeness studies |
| [v4_reflector_variants.csv](data/v4_reflector_variants.csv) · [v4_selector_verdicts.csv](data/v4_selector_verdicts.csv) | Earlier independently scoped Reflector variants and documentary selector decisions |
| [u8_arms.csv](data/u8_arms.csv) · [u8_attempts.csv](data/u8_attempts.csv) | Live U8, one arm or provider slot per packet |
| [v5_authoring_studies.csv](data/v5_authoring_studies.csv) · [v5_qualification.csv](data/v5_qualification.csv) | Benchmark v5 live authoring studies and commissioned Case outcomes |
| [v5_rsi_trajectory.csv](data/v5_rsi_trajectory.csv) · [v5_rsi_assessments.csv](data/v5_rsi_assessments.csv) | Protected fixed-development rounds and retained assessed Runs |

JSON keeps the three experimental populations in separate top-level objects and preserves structured fields. CSV uses dotted column names for nested objects, JSON arrays for repeated fields and empty fields for missing values. The JSON also records V4 paired comparisons, progression verdicts, campaign accounting, historical Workbench clocks and artifact hashes relative to `runs/`.

The figures are functional review material. Poster theme and composition are separate milestones.
