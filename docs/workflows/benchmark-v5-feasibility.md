# Two-Matter Benchmark v5 Case Generation feasibility pilot

This document records the original feasibility protocol. Use revision `921d797393297e462f985e0c7496227ac5833e31` for its plans and offline verification. See the [output reliability investigation](benchmark-v5-output-reliability.md) for the proposed follow-up under Case protocol v3.

Use the standalone Case Generation interface for two separate development commissions. Run the [exploratory request](../../research/protocols/benchmark-v5-feasibility/exploratory.yml) first and the [hypothesis-driven request](../../research/protocols/benchmark-v5-feasibility/hypothesis-driven.yml) second. The exploratory request leaves the hypothesis and documentary brief unset. The second exercises whether an operative trustee appointment can require complementary documentary proof. The hypothesis describes an observation to investigate. The designer determines the documentary history and the qualification workflow independently determines the reference.

The exploratory request asks for four to six Sources and at least one formal Evidence target. The hypothesis-driven request asks for four to six Sources and one qualified Multi-Source trusteeship target. Record each Matter's independent qualification outcome and each criterion's attainment. A shortfall is a pilot result. Keep both commissions' artifacts, including diagnostic or rejected attempts.

## Authorization proposal

- Use a fresh private task ledger with a cumulative ceiling of 30 provider attempts. Run one Matter at a time with up to five concurrent calls within each Matter.
- Allow 15 attempts, 45 minutes and USD 1.20 per Matter. Cover one Designer, at most six Source Author calls, the five blind seats, a search plan, an Evidence adjudication and a dispute review. Plan for zero repairs and zero additional Matters.
- Freeze the 2–2–1 panel across DeepSeek V4 Flash, GPT-5 Mini and Claude Haiku 4.5, with Gemini 3.8 Flash independently adjudicating. The committed input and output ceilings are 32,768 and 4,096 tokens. At the versioned USD 1.50 and USD 7.50 per million token ceilings, the maximum reservation is USD 0.079872 per attempt, USD 1.19808 per Matter and USD 2.39616 for both requests. The proposed authorized ceiling is USD 2.40 overall.
- Check serving-route availability and applicable account terms before authorizing. During the pilot retain the provider identities, actual usage and latency, and spent reservations even when the response is unavailable. Pause for owner review if a committed route or envelope fails.
- The pilot measures generation feasibility and documentary qualification. Candidate execution and generalisation evaluation have separate authorization and are outside its budget.

## Provider-free preflight

```sh
uv run --locked python -m private_client_graph.research.benchmark_v5 preflight research/protocols/benchmark-v5-feasibility/exploratory.yml
uv run --locked python -m private_client_graph.research.benchmark_v5 preflight research/protocols/benchmark-v5-feasibility/hypothesis-driven.yml
```

From a clean reviewed checkout, retain both resolved plans and obtain owner approval for their exact digests and the shared ceiling. For authorized execution, initialize an owner-only artifact root and provision it with `python -m private_client_graph.workbench.approval ROOT --label 'V5 two-Matter generation feasibility'`. Submit each plan with its own request key, approved digest and approval reference. The shared `--task-cap` is 30. Use the existing authorized OpenRouter credential boundary. Continue interruptions by original case ID and account for every reservation. Run `verify CASE_ID` for each result from the original checkout and report the disposition, unmet criteria, qualification diagnostics, actual and unpriced usage, and replay outcome.

Keep pilot cases in development custody. An untouched generalisation run requires a fresh independent snapshot and separately precommitted candidate Runs.
