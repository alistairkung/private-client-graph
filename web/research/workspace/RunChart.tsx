import type { ReactNode } from "react";
import {
  RunPerformanceChart,
  type PerformanceRun,
} from "../../src/shared/research/RunPerformanceChart";
import type { BenchmarkStageUsage, RunDetail, SemanticRunSummary, WorkspaceDetail } from "../shared/contracts";
import { awaitingRunScores, evidenceMetricLabels, graphScopeLabel, graphScopes, runStatusLabel, scopedGraph, scorePublication, type GraphScope } from "./benchmark-metrics";
import { EvaluationControls, type EvaluationAction, type EvaluationScope } from "./EvaluationControls";
import { useRetainedAssessments, type AssessmentRead } from "./use-retained-assessments";
import { PCGEvaluation } from "./PCGEvaluation";
import { VerifiedRunScores } from "./VerifiedRunScores";
export { metric } from "../../src/shared/research/RunPerformanceChart";
export const money = (value: number | null, currency: string | null) =>
  value === null
    ? "Unavailable"
    : `${currency ?? "Currency unavailable"} ${value.toFixed(4)}`;

const supportingMetrics = [
  {
    key: "evidence_support",
    label: evidenceMetricLabels.evidence_support,
    description: "Formal targets with at least one required evidence member matched",
  },
  {
    key: "complete_proof",
    label: evidenceMetricLabels.complete_proof,
    description: "Formal targets with every required member of an approved proof matched",
  },
  {
    key: "joint_only_coverage",
    label: evidenceMetricLabels.joint_only_coverage,
    description: "Average share of required members matched across multi-source targets, using the best approved proof for each target",
  },
] as const;
const targetEquivalents = new Intl.NumberFormat("en", { maximumFractionDigits: 3 });

type RunChartProps = {
  workspace: WorkspaceDetail;
  runs: RunDetail[];
  selected: string | null;
  select: (id: string) => void;
  selectInPlace?: (id: string) => void;
  resultsFirst?: boolean;
  collapseHistory?: boolean;
  published?: boolean;
  publicationStatus?: ReactNode;
  overview?: { run: RunDetail; number: number };
  scope: EvaluationScope;
  assessments: ReturnType<typeof useRetainedAssessments>;
};

export function RunChart(props: RunChartProps) {
  const { workspace, runs, selected, select, overview, scope, assessments } = props;
  const experiment = { name: workspace.name, runIds: workspace.run_ids, runNumbers: workspace.run_numbers };
  const metric = graphMetric(runs, scope.value);
  const completedRuns = runs.filter(run => run.benchmark_v4?.state === "complete");
  const overviewRead = overview && assessments.reads.get(overview.run.id);
  const actions: EvaluationAction[] = [];
  if (!props.published && overview?.run.benchmark_v4?.state === "complete") {
    actions.push({ label: "Refresh evaluation", activate: () => assessments.refresh(overview.run.id), disabled: overviewRead?.loading });
  }
  if (!props.published && metric && completedRuns.some(run => run.id !== overview?.run.id && needsAssessmentRefresh(assessments.reads.get(run.id)))) {
    actions.push({ label: "Refresh evidence scores", activate: assessments.refreshAll,
      disabled: completedRuns.some(run => assessments.reads.get(run.id)?.loading) });
  }
  const scores = runs.map(run => performanceRun(run, assessments.reads.get(run.id)));
  const hasEvidence = (key: string) => scores.some(run =>
    run.awaitingEvidence || run.measures?.[key]?.value != null || run.measures?.[key]?.range);
  return <>
    {overview && (
      <PCGEvaluation
        run={overview.run}
        runNumber={overview.number}
        scope={scope}
        assessment={overviewRead}
        actions={actions}
      />
    )}
    {metric ? (
      <>
        {!overview && <div className="history-evaluation-controls"><EvaluationControls scope={scope} actions={actions} /></div>}
        {runHistory(<RunPerformanceChart
          experiment={experiment}
          runs={scores}
          selected={selected}
          select={props.selectInPlace ?? select}
          footer={props.publicationStatus}
          comparison={{
            graph: metric,
            adjusted: hasEvidence("evidence_adjusted") ? {
              key: "evidence_adjusted",
              label: evidenceMetricLabels.evidence_adjusted,
              description: "Relationship correctness with a penalty for incomplete proof · Qualified Conditions",
            } : undefined,
            supporting: supportingMetrics.filter(metric => hasEvidence(metric.key)),
            compactScores: props.resultsFirst,
          }}
        />, props.collapseHistory)}
      </>
    ) : (
      <>
        {props.resultsFirst && !overview && !runs.some(run => run.benchmark_v4) &&
          verifiedScores(workspace, scores, selected)}
        {runHistory(
          <RunPerformanceChart experiment={experiment} runs={scores}
            selected={selected} select={select} footer={props.publicationStatus}
            emptyHistory={props.published ? "The first verified evaluation is pending." : undefined} />,
          props.collapseHistory,
        )}
      </>
    )}
  </>;
}

function needsAssessmentRefresh(read?: AssessmentRead) {
  return read?.error || (read?.summary && read.summary.state !== "complete");
}

function runHistory(chart: ReactNode, collapsed = false) {
  return collapsed ? <details className="imported-run-history">
    <summary>Run history and selection</summary>
    {chart}
  </details> : chart;
}

function verifiedScores(workspace: WorkspaceDetail, runs: PerformanceRun[], selected: string | null) {
  const verified = runs.filter(run => run.scoreState === "complete" && run.f1 !== null);
  const run = verified.find(item => item.id === selected) ?? verified.at(-1);
  return run && <VerifiedRunScores run={run}
    number={workspace.run_numbers?.[run.id] ?? workspace.run_ids.indexOf(run.id) + 1} />;
}

function verifiedBenchmarkCost(run: RunDetail) {
  const cost = run.evaluation?.cost;
  if (
    run.benchmark?.scope.observation_origin !== "live" ||
    !cost ||
    !Number.isFinite(run.benchmark.cohort.all_condition_micro_f1) ||
    cost.total === null ||
    !Number.isFinite(cost.total) ||
    cost.total < 0 ||
    !cost.currency ||
    cost.unpriced_attempts !== 0 ||
    cost.reasons.length
  ) {
    return null;
  }
  // The imported projection is verified on read. RunCost.total is the
  // complete estimate for incurred attempts, excluding full-pipeline costs.
  return { total: cost.total, currency: cost.currency };
}

function performanceRun(run: RunDetail, assessment?: AssessmentRead): PerformanceRun {
  const { benchmark, benchmark_v4: mixed, evaluation, quality } = run;
  if (mixed) {
    const frozenCost = mixed.observation_origin === "live"
      ? verifiedFullPipelineCost(run.pipeline_usage?.full_pipeline)
      : null;
    const versioned = run.plan?.preview.proposal.evaluation_mode != null;
    const reference = versioned && frozenCost ? undefined : run.reference_cost;
    const cost = reference ?? frozenCost;
    const score = mixed.combined;
    const state = quality?.state ?? mixed.state;
    const complete = state === "complete";
    const waitingForRun = awaitingRunScores(run.lifecycle);
    const assessmentReady = mixed.state === "complete";
    const summary = assessmentReady ? assessment?.summary : undefined;
    const unified = run.plan.preview.evidence_call_maximum != null;
    const publication = scorePublication(run, summary?.state, assessment?.error);
    const published = publication === "published";
    const evaluationAllowsCost = !unified || summary?.state === "complete" ||
      (versioned && (summary?.state === "complete_with_failures" || summary?.state === "pending"));
    const includesAdditionalJudging = !!summary?.supplements_assessment_sha256;
    const costReady = published && complete && evaluationAllowsCost && !includesAdditionalJudging;
    const partial = complete && !cost ? run.partial_pipeline_cost : undefined;
    const measuredSeconds = run.pipeline_usage?.full_pipeline_seconds;
    return {
      id: run.id,
      lifecycle: runStatusLabel(run, summary?.state),
      designName: run.agent_design?.name,
      designDescription: run.agent_design?.description,
      designId: run.agent_design?.id,
      resolver: run.plan.preview.proposal.resolver === "generative",
      inputMode: run.plan.preview.proposal.input_mode,
      model: run.plan.preview.proposal.model,
      recorded: mixed.observation_origin === "offline_fixture",
      f1: published ? score?.f1 ?? null : null,
      measures: published ? {
        ...graphMeasures(run, summary),
        ...assessmentMeasures(summary, versioned),
      } : undefined,
      awaitingGraph: unified ? publication === "loading" : waitingForRun,
      awaitingEvidence: unified ? publication === "loading" : assessmentReady ? !summary && !assessment?.error : waitingForRun,
      metricLabel: "Benchmark v4 Graph F1 · mixed references",
      coverageLabel: "valid graphs / planned inputs",
      scoreState: publication === "loading" ? "pending" : !published || state === "unmeasured" ? "unavailable" : state,
      coverage: { scored: score?.valid_graphs ?? 0, planned: run.observations.length },
      cost: (published && !includesAdditionalJudging ? cost : null) ?? { total: null, currency: null },
      pipelineSeconds: costReady && measuredSeconds != null && Number.isFinite(measuredSeconds) && measuredSeconds >= 0
        ? measuredSeconds : undefined,
      costBasis: reference ? "reference_rate_estimate" : frozenCost ? "verified_provider_estimate" : undefined,
      fullPipelineCost: true,
      incompleteCost: partial ? {
        knownSubtotal: partial.known_subtotal,
        currency: partial.currency,
        unpricedAttempts: partial.unpriced_attempts,
        unknownUsageAttempts: partial.unknown_usage_attempts,
        upperBound: partial.upper_bound,
        basis: partial.basis,
      } : undefined,
      scopeIdentity: `${mixed.scope_sha256}:${mixed.scoring_sha256}:${mixed.observation_origin}`,
      eligibility: {
        f1_by_run: published && (quality ? state !== "unmeasured" : complete),
        f1_vs_cost: costReady && cost !== null,
        f1_reasons: complete ? [] : ["Benchmark v4 coverage is incomplete."],
        cost_reasons: includesAdditionalJudging ? ["The verified pipeline cost excludes the additional judging assessment."]
          : !costReady ? ["Cost points require a complete evaluation."]
          : !cost ? ["F1 vs Cost needs complete provider token usage and pricing for the full pipeline."] : [],
      },
    };
  }
  const verifiedCost = verifiedBenchmarkCost(run);
  const costReasons = evaluation?.cost.reasons ?? [];
  return {
    id: run.id,
    lifecycle: run.lifecycle,
    designName: run.agent_design?.name,
    designDescription: run.agent_design?.description,
    designId: run.agent_design?.id,
    resolver: run.plan?.preview.proposal.resolver === "generative",
    inputMode: run.plan?.preview.proposal.input_mode ?? null,
    model: run.plan?.preview.proposal.model ?? null,
    recorded: run.plan?.preview.proposal.execution_mode === "recorded",
    f1: benchmark
      ? benchmark.cohort.all_condition_micro_f1
      : (evaluation?.aggregate.f1 ?? null),
    metricLabel: benchmark ? "All-condition Graph F1 · Protocol v1" : undefined,
    coverageLabel: benchmark ? "valid graphs / planned Conditions" : undefined,
    scoreState: benchmark
      ? benchmark.cohort.outcomes.not_attempted
        ? "provisional"
        : "complete"
      : (evaluation?.aggregate.state ?? "unavailable"),
    coverage: benchmark
      ? {
          scored: benchmark.cohort.valid_graphs,
          planned: benchmark.cohort.planned_conditions,
        }
      : (evaluation?.aggregate.coverage ?? { scored: 0, planned: 0 }),
    cost: (benchmark ? verifiedCost : evaluation?.cost) ?? {
      total: null,
      currency: null,
    },
    costBasis: verifiedCost ? "verified_provider_estimate" : undefined,
    scopeIdentity: benchmark
      ? benchmark.scope_identity
      : (evaluation?.scope?.identity ?? null),
    eligibility: benchmark
      ? {
          f1_by_run: true,
          f1_vs_cost: verifiedCost !== null,
          f1_reasons: [],
          cost_reasons: verifiedCost
            ? []
            : costReasons.length
              ? costReasons
              : ["Verified provider cost is unavailable."],
        }
      : (evaluation?.eligibility ?? {
          f1_by_run: false,
          f1_vs_cost: false,
          f1_reasons: ["Evaluation unavailable"],
          cost_reasons: ["Evaluation unavailable"],
        }),
  };
}

function verifiedFullPipelineCost(usage: BenchmarkStageUsage | undefined) {
  if (
    !usage || usage.estimated_cost === null || !Number.isFinite(usage.estimated_cost) ||
    usage.estimated_cost < 0 || !usage.currency || usage.unpriced_attempts > 0 || usage.attempts === 0
  ) {
    return null;
  }
  return { total: usage.estimated_cost, currency: usage.currency };
}

function runGraphScope(run: RunDetail, scope: GraphScope) {
  const { quality, benchmark_v4: benchmark } = run;
  const planned = scope === "qualified_graph" ? quality?.qualified_inputs : quality?.planned_inputs;
  const inputs = planned ?? scopedGraph(scope, benchmark, quality)?.inputs;
  return inputs === undefined ? undefined : graphScopeLabel(scope, inputs, quality?.qualified_inputs ?? benchmark?.qualified?.inputs);
}

function graphMetric(runs: RunDetail[], scope: GraphScope) {
  const benchmarkRuns = runs.filter(run => run.benchmark_v4);
  if (!benchmarkRuns.length) return undefined;
  const labels = new Set(benchmarkRuns.flatMap(run => runGraphScope(run, scope) ?? []));
  return { key: scope, label: evidenceMetricLabels[scope], description: labels.size > 1 ? "Scope varies by Run" : [...labels][0] };
}

function graphMeasures(run: RunDetail, assessment?: SemanticRunSummary): PerformanceRun["measures"] {
  const { quality, benchmark_v4: benchmark } = run;
  return Object.fromEntries(graphScopes.map(scope => {
    const qualified = scope === "qualified_graph";
    const graph = scopedGraph(scope, benchmark, quality, assessment?.graph_f1);
    const basis = runGraphScope(run, scope);
    const coverage = quality
      ? qualified ? { scored: quality.observed_qualified_inputs, planned: quality.qualified_inputs }
        : { scored: quality.observed_inputs, planned: quality.planned_inputs }
      : graph ? { scored: graph.valid_graphs, planned: graph.inputs } : undefined;
    return [scope, {
      value: graph?.f1 ?? null,
      label: basis ? `${evidenceMetricLabels[scope]} · ${basis}` : evidenceMetricLabels[scope],
      coverage,
      coverageLabel: quality ? qualified ? "observed qualified Conditions" : "observed evaluation inputs" : "valid graphs",
    }];
  }));
}

function assessmentMeasures(assessment: SemanticRunSummary | null | undefined, versioned: boolean): PerformanceRun["measures"] {
  if (!assessment || (versioned && assessment.state === "exact_only")) return undefined;
  const { graph_f1: graph, evidence_adjusted_f1: adjusted, target_summary: targets } = assessment;
  const qualifier = {
    exact_only: "Exact-only",
    pending: "Evaluation pending",
    complete: "Exact and equivalent",
    complete_with_failures: "Evidence equivalence finished with failures",
  }[assessment.state];
  const bound = versioned ? assessment.score_bounds?.evidence_adjusted_f1 : undefined;
  const range = bound?.determinate === false && bound.lower != null && bound.upper != null
    ? { lower: bound.lower, upper: bound.upper } : undefined;
  const adjustedMeasure = {
    ...(graph && adjusted && {
      evidence_adjusted: {
        value: bound?.determinate === false ? null : adjusted.f1,
        range,
        state: assessment.state === "pending" ? "pending"
          : assessment.state === "complete_with_failures" ? "complete with warnings" : undefined,
        label: `${evidenceMetricLabels.evidence_adjusted} · ${graph.inputs} qualified Conditions`,
        coverage: { scored: graph.valid_graphs, planned: graph.inputs },
        coverageLabel: "valid graphs",
        qualifier,
      },
    }),
  };
  if (versioned && assessment.state === "pending") return range ? adjustedMeasure : undefined;
  const support = targets.evidence_support;
  const completion = targets.proof_completion;
  const coverage = targets.multi_source_evidence_coverage;
  return {
    ...adjustedMeasure,
    evidence_support: {
      value: versioned && assessment.score_bounds?.evidence_support?.determinate === false ? null : support.rate,
      label: evidenceMetricLabels.evidence_support,
      basis: `${support.count} of ${support.targets} formal targets`,
      qualifier,
    },
    complete_proof: {
      value: versioned && assessment.score_bounds?.proof_completion?.determinate === false ? null : completion.rate,
      label: evidenceMetricLabels.complete_proof,
      basis: `${completion.count} of ${completion.targets} formal targets`,
      qualifier,
    },
    joint_only_coverage: {
      value: versioned && assessment.score_bounds?.multi_source_coverage?.determinate === false ? null : coverage.mean,
      label: evidenceMetricLabels.joint_only_coverage,
      basis: `${targetEquivalents.format(coverage.matched_target_equivalents)} of ${coverage.targets} target-equivalents`,
      qualifier,
    },
  };
}
