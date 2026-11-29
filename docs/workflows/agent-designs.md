# Benchmark v4 Agent Designs

An **Agent Design** defines how PCG processes Sources into a final canonical
graph. A **Run** executes one design. An **Experiment** groups Runs for
comparison. The [Agent Design catalogue](../agent_architectures/README.md)
explains the architecture and experimental question behind each design.

| Agent Design | Execution | Extraction origin |
| --- | --- | --- |
| Extractor v1 | Original single-pass extraction and graph construction | Fresh, full-context Sources |
| Extractor v2 | Evidence-focused single-pass extraction and graph construction | Fresh, full-context Sources |
| Extractor v1 + Generative Resolver | Original extraction followed by one entity-name resolution pass and graph construction | A compatible, completed Extractor v1 Run in the same Experiment and task |

In **New run** or an Experiment's **Next run**, choose **PCG Benchmark v4**,
then select an **Agent Design**. The resolver design has a separate
**Verified extraction origin** control. It verifies the producing design,
extractor prompt, model settings, ordered Sources, provider receipts and
snapshots. The preview and authorization bind the selected design and attempt
limits to the frozen Run. The resolver design uses one new call per usable
retained extraction.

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
design at the reusable stage boundary. Keep the old registry entry when a
prompt or workflow changes, and use a new identity for the changed design.

The entry point uses the existing frozen plan, reserved provider-attempt
boundary and Run artifacts. Extend the finite matrix and retained-stage
verification when a new strategy earns additional stages. Retain their
outputs for inspection and pass one final canonical graph to the Benchmark
v4 evaluator. Add provider-free tests for the new design's dispatch, bounds
and artifact verification. The Workbench obtains its executable options from
the registry.

Old Benchmark v4 bundles are labelled from their frozen extractor and resolver
fields. The earlier v2 paired resolver variant remains attributable and
readable through that mapping. The selector offers the three supported designs
above. Existing frozen execution plans retain their original code and
environment checks.
