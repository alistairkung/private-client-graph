# Benchmark v4 Agent Designs

An **Agent Design** defines how PCG processes Sources into a final canonical
graph. A **Run** executes one design. An **Experiment** groups Runs for
comparison. See the [Agent Design architectures](../agent_architectures/README.md) and [evaluation methodology](../evaluation-methodology.md).

| Agent Design | Execution | Extraction origin |
| --- | --- | --- |
| [Hackathon Baseline](../agent_architectures/hackathon-baseline.md) | Original single-pass extraction and graph construction | Fresh, full-context Sources |
| [Evidence-Focused Extraction](../agent_architectures/evidence-focused-extraction.md) | Evidence-focused single-pass extraction and graph construction | Fresh, full-context Sources |
| [Extraction + Name Resolution](../agent_architectures/extraction-name-resolution.md) | Original extraction followed by one entity-name resolution pass and graph construction | A compatible, completed Hackathon Baseline Run in the same Experiment and task |
| [Parallel Discovery](../agent_architectures/parallel-discovery.md) | Independent Graph and Evidence Workers followed by deterministic merging | Fresh, full-context Sources |
| [Reasoned Reconciliation](../agent_architectures/reasoned-reconciliation.md) | One adjudication pass over verified worker outputs | A compatible, completed Parallel Discovery Run in the same Experiment and task |
| [Hybrid Reconciliation](../agent_architectures/hybrid-reconciliation.md) | One pass to select supported relationships, followed by deterministic candidate accounting | A compatible, completed Parallel Discovery Run in the same Experiment and task |

The [Parallel Discovery + Reflector](../agent_architectures/parallel-discovery-reflector.md) is implemented in [PR #250](https://github.com/alistairkung/private-client-graph/pull/250), not yet merged into `main`. It reviews only successfully published Parallel Discovery graphs, applies verified sparse removals, preserves unresolved edges with flags and does not fall back after a failed review.

In **New run** or an Experiment's **Next run**, choose **PCG Benchmark v4**,
then select an **Agent Design**. The resolver design has a separate
**Verified extraction origin** control. It verifies the producing design,
extractor prompt, model settings, ordered Sources, provider receipts and
snapshots. The preview and authorization bind the selected design and attempt
limits to the frozen Run. The resolver design uses one new call per usable
retained extraction. Reasoned Reconciliation and Hybrid Reconciliation use the
**Verified Parallel Discovery origin** control and one new call per
worker-validated Condition.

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
readable through that mapping. The selector on `main` offers the six designs above. Existing frozen execution plans retain their original code and environment checks.
