import type { AgentDesignLabel, BenchmarkRoster, Capabilities, RunConfiguration, RunDetail } from "../shared/contracts";

export const REASONED_RECONCILIATION = "reasoned-reconciliation";

export function compatibleExtractionRuns(
  runs: RunDetail[], design: AgentDesignLabel | undefined, taskId?: string, roster?: BenchmarkRoster | null,
) {
  if (!taskId || !design?.reuse_extraction_from) return [];
  return runs.filter(run =>
    run.agent_design?.id === design.reuse_extraction_from &&
    (design.id !== REASONED_RECONCILIATION || (run.lifecycle === "complete" && run.agent_design.version === 1)) &&
    run.benchmark_v4?.state === "complete" &&
    run.plan.task_id === taskId &&
    run.plan.preview.proposal.execution_mode === "live" &&
    (!roster || run.plan.preview.proposal.benchmark_v4_sha256 === roster.sha256),
  );
}

export function fixtureConfiguration(caseIds: string[]): RunConfiguration {
  return {
    input_ids: caseIds,
    benchmark_v4_sha256: null,
    retained_experiment_id: null,
    retained_run_id: null,
    input_mode: "saved",
    execution_mode: "replay",
    resolver: "none",
    extraction_samples: 1,
    resolver_repetitions: 1,
    invocation_cap: 0,
    task_call_cap: 0,
    temperature: null,
    timeout_seconds: 90,
    model: "deepseek-flash",
  };
}

export function benchmarkConfiguration(
  design: AgentDesignLabel, roster: BenchmarkRoster, capabilities: Capabilities,
  origin?: RunDetail, invocationLimit: number = roster.definition.input_count,
): RunConfiguration {
  const settings = design.id === REASONED_RECONCILIATION ? undefined : origin?.plan.preview.proposal;
  const count = roster.definition.input_count;
  const inputIds = roster.inputs.map(({ sample_id }) => sample_id);
  return {
    ...fixtureConfiguration(inputIds),
    agent_design_id: design.id,
    benchmark_v4_sha256: roster.sha256,
    retained_experiment_id: origin?.experiment_id ?? null,
    retained_run_id: origin?.id ?? null,
    input_mode: design.reuse_extraction_from ? "saved" : "fresh",
    execution_mode: "live",
    invocation_cap: invocationLimit,
    task_call_cap: Math.max(count, capabilities.live_task?.cap ?? 0),
    temperature: settings?.temperature ?? null,
    timeout_seconds: settings?.timeout_seconds ?? 90,
  };
}
