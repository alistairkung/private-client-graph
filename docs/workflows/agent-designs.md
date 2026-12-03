# Benchmark v4 Agent Designs

An **Agent Design** defines how PCG processes Sources into a final canonical
graph. A **Run** executes one design. An **Experiment** groups Runs for
comparison. See the [Agent Design architectures](../agent_architectures/README.md).

| Agent Design | Execution | Extraction origin |
| --- | --- | --- |
| Hackathon Baseline | Original single-pass extraction and graph construction | Fresh, full-context Sources |
| Evidence-Focused Extraction | Evidence-focused single-pass extraction and graph construction | Fresh, full-context Sources |
| Extraction + Name Resolution | Original extraction followed by one entity-name resolution pass and graph construction | A compatible, completed Hackathon Baseline Run in the same Experiment and task |
| Parallel Discovery | Independent Graph and Evidence Workers followed by deterministic merging | Fresh, full-context Sources |
| [Reasoned Reconciliation](../agent_architectures/reasoned-reconciliation.md) | One adjudication pass over verified worker outputs | A compatible, completed Parallel Discovery Run in the same Experiment and task |
| [Hybrid Reconciliation](../agent_architectures/hybrid-reconciliation.md) | One pass to select supported relationships, followed by deterministic candidate accounting | A compatible, completed Parallel Discovery Run in the same Experiment and task |
| [Parallel Discovery + Reflector](../agent_architectures/parallel-discovery-reflector.md) | One documentary review with exact-edge removal checks followed by deterministic pruning | Successfully published graphs from a compatible, completed Parallel Discovery Run in the same Experiment and task |
| [Parallel Discovery + Reflector + Evidence Completeness](../agent_architectures/evidence-reflector-completeness.md) | Select Shared Source search or Full frozen Sources, then validate additive Evidence | A verified, completed Exact-Edge Reflector v2 Run in the same Experiment |
| [Parallel Discovery + Reflector + Evidence Recovery](../agent_architectures/reflector-led-evidence-recovery.md) | One planner, deterministic Source scan, and one conditional reassessment per verified unresolved flag | A verified, completed Exact-Edge Reflector v2 Run in the same Experiment |

In **New run** or an Experiment's **Next run**, choose **PCG Benchmark v4**,
then select an **Agent Design**. The resolver design has a separate
**Verified extraction origin** control. It verifies the producing design,
extractor prompt, model settings, ordered Sources, provider receipts and
snapshots. The preview and authorization bind the selected design and attempt
limits to the frozen Run. The resolver design uses one new call per usable
retained extraction. Reasoned Reconciliation and Hybrid Reconciliation use the
**Verified Parallel Discovery origin** control and one new call per
worker-validated Condition.

Parallel Discovery + Reflector uses the same origin control. Its preview
counts only published parent graphs, with one Reflector attempt per eligible
Condition. Unavailable parent graphs retain their original outcome and
consume zero Reflector calls. The Reflector can request removals with verbatim
Source citations and an exact echo of the referenced relationship, or flag
uncertainty. Omitted and flagged relationships keep
their existing Evidence. A failed review leaves the child graph unavailable.
Workbench shows the decisions, citations, and the exact parent Run link in
retained stage outputs. The evaluation uses the existing Benchmark v4 scope and
scorer.

Evidence Recovery uses **Verified Exact-Edge v2 origin**. Preview shows
both per-flag attempt ceilings and exact-only evaluation. Independently
validated changes can publish alongside unresolved flags. Recovery audit shows
the original flag, search spans, verdict, and applied or withheld changes.
Fallback publishes the verified reflected graph with the reason visible.
The [pilot procedure](../agent_architectures/reflector-led-evidence-recovery.md#budget-and-execution-gates)
requires separate approval.

The existing [Workbench approval sequence](persistent-research-workspaces.md)
can also prepare an invocation for the CLI. In the same configured local
Workbench environment, run:

```sh
uv run python -m private_client_graph.research run RUN_DIRECTORY --live --invocation APPROVED_INVOCATION_ID
uv run python -m private_client_graph.research summarize RUN_DIRECTORY
```

The CLI uses the existing worker, frozen bounds and retained authorization.
Run inspection shows the design and stage outputs. The evaluation and
comparisons use the final graph on the same frozen benchmark scope.

## Recapture the original Reflector pilot requests

Use the retained two-parent archive, the configured Benchmark v4 custody
directory and a verified peak-rate pricing snapshot.

```sh
uv run python -m private_client_graph.research.reflector_pilot \
  --root RETAINED_ARCHIVE --custody BENCHMARK_CUSTODY \
  --pricing PEAK_PRICING_JSON --output NEW_PILOT_PLAN_JSON
```

The freezer verifies five published parent graphs and captures the historical
v1 request bodies through a mock transport. It records the implementation, model,
prompt, schema, lineage, request digests, and the cache-miss spending ceiling.
Keep this plan in owner-only storage. The pilot requires separate paid
approval from a full Benchmark v4 campaign.

## Add an implemented design

Register it in `private_client_graph/research/agent_designs.py` with a stable
ID and version, display name, description, execution entry point, ordered
stages, model defaults and prompt commitments. Declare any allowed producing
design at the reusable stage boundary. Use a separate identity for a distinct
architecture. Workbench Runs freeze their own execution commitments.

The entry point uses the existing frozen plan, reserved provider-attempt
boundary and Run artifacts. Extend the finite matrix and retained-stage
verification when a new strategy earns additional stages. Retain their
outputs for inspection and pass one final canonical graph to the Benchmark
v4 evaluator. Add provider-free tests for the new design's dispatch, bounds
and artifact verification. The Workbench obtains its executable options from
the registry.

Old Benchmark v4 bundles are labelled from their frozen extractor and resolver
fields. The earlier v2 paired resolver variant remains attributable and
readable through that mapping. Existing frozen execution plans retain their
original code and environment checks.


## Evidence Completeness

In New Run, choose **Parallel Discovery + Reflector + Evidence Completeness**, a verified
Exact-Edge v2 origin, and an Evidence context. **Shared Source search** is the default.
Review the attempt maximum and peak-rate estimate before freezing. The retained stage
outputs show search coverage, the exact passages, proposal dispositions and parent
fallbacks. Workbench uses exact-only evidence evaluation for this design.

For a predeclared pilot, prepare a private JSON panel with `experiment_id` and
`parents`, an object mapping the two retained Reflector Run IDs to their three
Condition input IDs in roster order. Freeze the agreement with the private benchmark
custody and verified peak-price file configured. The command reads and verifies retained
artifacts and creates a private approval packet.

```bash
uv run python -m private_client_graph.research.completeness_pilot \
  --root RUNS_ROOT --panel PANEL_JSON --output PILOT_PACKET
```

Use `--verify PILOT_PACKET` in place of `--output` to replay preflight. Use the exact
configurations and lineage from the packet when freezing both native Workbench Runs.
Each native digest requires its own approval in the existing task ledger.
Use `--full` to calculate a proposed full comparison packet. Feasibility review and
separate approval precede execution of that comparison.
