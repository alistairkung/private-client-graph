import type { Preview } from "../shared/contracts";
import { PlanSummary } from "../configuration/PlanSummary";

export function ReviewSummary({
  preview,
  frozen = false,
}: {
  preview: Preview;
  frozen?: boolean;
}) {
  const configuration = preview.proposal;
  const completeness = preview.completeness_call_maximum != null;
  const recovery = preview.recovery_flag_count != null;
  const reflection = preview.reflection_call_maximum != null;
  const reconciliation = preview.reconciliation_call_maximum != null;
  const stageAttempts = completeness ? `${preview.completeness_call_maximum} Evidence Completeness` : recovery
    ? `${preview.recovery_planning_call_maximum} recovery planning · ${preview.recovery_reassessment_call_maximum} conditional reassessment`
    : reflection ? `${preview.reflection_call_maximum} Reflector`
    : reconciliation ? `${preview.reconciliation_call_maximum} reconciliation`
    : `${preview.resolution_call_maximum} resolver`;
  return (
    <>
      <p>
        {configuration.execution_mode === "live"
          ? "Live provider execution · Authorization required"
          : configuration.execution_mode === "recorded"
            ? "Recorded demonstration · Not live quality"
            : "Provider-free replay"}
      </p>
      {configuration.benchmark_v4_sha256 && <p>Benchmark v4 · Mixed reference methodologies</p>}
      <dl className="review-summary">
        <dt>Pipeline</dt>
        <dd>
          {completeness ? configuration.completeness_mode === "full_context"
            ? "Read full frozen Sources → Validate additions → Publish Evidence"
            : "Plan gaps → Search frozen Sources → Select Evidence → Validate additions"
            : recovery ? "Plan missing fact → Search frozen Sources → Reassess exact target → Build graph"
            : reflection ? "Reflect on published parent graph → Build graph"
            : reconciliation ? "Reconcile retained worker outputs → Build graph"
            : configuration.resolver === "generative"
            ? "Generative Resolver → Build graph"
            : configuration.benchmark_v4_sha256 ? "Extractor only → Build graph" : "Build graph · No resolver"}
        </dd>
        <dt>Inputs</dt>
        <dd>
          {completeness || recovery ? "Verified Exact-Edge v2 parent Run and frozen Sources"
            : reflection ? "Verified Parallel Discovery parent Run and frozen Sources"
            : reconciliation ? "Verified Parallel Discovery worker outputs"
            : configuration.input_mode === "saved"
            ? configuration.benchmark_v4_sha256 ? "Verified candidates inherited from the selected Run" : "Saved extractions"
            : "Fresh extraction"}{" "}
          · {configuration.input_ids.length} inputs
        </dd>
        {configuration.benchmark_v4_sha256 && <>
          {preview.agent_design && <>
            <dt>Agent Design</dt>
            <dd>{preview.agent_design.name}</dd>
          </>}
          {(completeness || recovery || reflection || reconciliation) && configuration.retained_run_id && <>
            <dt>Verified parent Run</dt>
            <dd><code>{configuration.retained_run_id}</code></dd>
          </>}
          {preview.graph_request_input_limit_bytes != null && <><dt>Graph request envelope</dt>
            <dd>{preview.graph_request_input_limit_bytes.toLocaleString()} bytes</dd></>}
          {configuration.evaluation_mode && <>
            <dt>Evaluation</dt><dd>{configuration.evaluation_mode === "semantic" ? "Canonical semantic evaluation" : "Exact-only diagnostic"}</dd>
          </>}
          {preview.graph_maximum_usd != null && <>
            <dt>Graph authorization ceiling</dt>
            <dd>{preview.matrix_call_maximum} attempts · USD {preview.graph_maximum_usd}</dd>
          </>}
          {preview.judge_maximum_usd != null && <>
            <dt>Semantic authorization ceiling</dt>
            <dd>{preview.evidence_call_maximum} attempts · USD {preview.judge_maximum_usd}</dd>
          </>}
          {preview.evidence_call_maximum != null && <>
            <dt>Whole Run limit</dt>
            <dd>{preview.total_call_maximum} calls · USD ${(Math.ceil((preview.maximum_cost_usd ?? 0) * 100) / 100).toFixed(2)} estimated maximum</dd>
            <dt>Task allowance</dt>
            <dd>{preview.task_paid_usage} used · cap {preview.task_paid_allowance} → {configuration.task_call_cap}</dd>
            {preview.judge_provider_context_tokens && <><dt>Provider limits</dt>
              <dd>Graph context/output {preview.agent_token_limits?.join(" / ")} · Judge context/output{" "}
                {preview.judge_provider_context_tokens} / {preview.evidence_token_limits?.[1]}</dd></>}
          </>}
          {recovery && <><dt>Original unresolved flags</dt><dd>{preview.recovery_flag_count}</dd></>}
          <dt>Provider attempt maxima</dt>
          <dd>{preview.extraction_call_maximum} extraction · {stageAttempts}
            {preview.evidence_call_maximum != null && ` · ${preview.evidence_call_maximum} evidence judge`}
          </dd>
          {preview.eligible_resolution_inputs != null && <>
            <dt>Inputs eligible for resolution</dt>
            <dd>{preview.eligible_resolution_inputs} / {preview.planned_observations}</dd>
          </>}
          {preview.eligible_reconciliation_inputs != null && <>
            <dt>Inputs eligible for reconciliation</dt>
            <dd>{preview.eligible_reconciliation_inputs} / {preview.planned_observations}</dd>
          </>}
          {preview.eligible_reflection_inputs != null && <>
            <dt>Inputs with a published parent graph</dt>
            <dd>{preview.eligible_reflection_inputs} / {preview.planned_observations}</dd>
          </>}
        </>}
        <dt>Observations</dt>
        <dd>{preview.planned_observations} planned</dd>
        <dt>{preview.evidence_call_maximum == null ? "Model" : "Agent model"}</dt>
        <dd>{configuration.model}</dd>
        {preview.evidence_judge_model && <><dt>Evidence judge</dt><dd>{preview.evidence_judge_model}</dd></>}
        {preview.total_call_maximum == null && <>
          <dt>Invocation limit</dt>
          <dd>{preview.invocation_cap} new attempts maximum</dd>
        </>}
      </dl>
      <p className="muted">{preview.cost_reason}</p>
      <details>
        <summary>Inputs, limits &amp; provenance</summary>
        <PlanSummary preview={preview} frozen={frozen} />
      </details>
    </>
  );
}
