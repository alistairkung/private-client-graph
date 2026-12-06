import type {
  AdditionalJudgingApproval,
  AdditionalJudgingReview,
  AdditionalJudgingStart,
  CaseMetadata,
  BenchmarkRoster,
  BenchmarkCostResult,
  RunObservation,
  Command,
  CopyRunDraft,
  CreateExperiment,
  DraftUpdate,
  ExecutionAvailability,
  FreezeRun,
  FrozenPlan,
  LiveApproval,
  Preview,
  RunAuthorization,
  RunComparison,
  RunConfiguration,
  RunDetail,
  RunDraft,
  RunStatus,
  SemanticComparison,
  SemanticEvidenceReport,
  SemanticRunSummary,
  ArchitectureLeaderboard as ArchitectureBaselineContract,
  HybridStudy,
  WorkspaceDetail,
  WorkspaceHistory,
} from "../shared/contracts";

export async function request<T>(
  path: string,
  body?: unknown,
  method = "POST",
  signal?: AbortSignal,
): Promise<T> {
  const publicPath = /^\/research-results\/?$/.test(window.location.pathname) ? publishedRead(path, body) : null;
  const response = await fetch(
    publicPath ?? `/api/research/v2${path}`,
    body === undefined
      ? { signal }
      : {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal,
        },
  );
  if (!response.ok) {
    const result = await response.json().catch(() => null);
    const detail = result?.detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((item: { msg: string }) => item.msg).join("; ")
          : `Research request failed (${response.status}). Retry the request.`,
    );
  }
  return response.json() as Promise<T>;
}
function publishedRead(path: string, body: unknown) {
  const base = "/api/research-results/showcase";
  const evaluation = /^\/semantic-evidence\/runs\/([a-f0-9]{32})(?:\/summary)?$/.exec(path);
  if (body === undefined && evaluation) return `${base}/evaluations/${evaluation[1]}`;
  const [route, query] = path.split("?");
  if (body === undefined && query && route === "/semantic-evidence/comparison") {
    return `${base}/evidence-comparison?${query}`;
  }
  if (body === undefined && query && /^\/experiments\/[a-f0-9]{32}\/comparison$/.test(route)) {
    return `${base}/graph-comparison?${query}`;
  }
  throw new Error("This operation is unavailable on the public showcase.");
}

const workspacePath = (id: string) => `/experiments/${encodeURIComponent(id)}`;
export const runPath = (experiment: string, run: string) =>
  `${workspacePath(experiment)}/runs/${encodeURIComponent(run)}`;
export const listWorkspaces = (signal?: AbortSignal) =>
  request<WorkspaceHistory>("/experiments", undefined, undefined, signal);
export const getWorkspace = (id: string, signal?: AbortSignal) =>
  request<WorkspaceDetail>(workspacePath(id), undefined, undefined, signal);
export const getRuns = (id: string, signal?: AbortSignal) =>
  request<RunDetail[]>(
    `${workspacePath(id)}/runs`,
    undefined,
    undefined,
    signal,
  );
export const getRun = (id: string, run: string, signal?: AbortSignal) =>
  request<RunDetail>(runPath(id, run), undefined, undefined, signal);
export const getCases = (signal?: AbortSignal) =>
  request<CaseMetadata[]>("/cases", undefined, undefined, signal);
export const getAvailability = (signal?: AbortSignal) =>
  request<ExecutionAvailability>("/status", undefined, undefined, signal);
export const createWorkspace = (body: CreateExperiment) =>
  request<WorkspaceDetail>("/experiments", body);
export const saveDraft = (id: string, body: DraftUpdate) =>
  request<RunDraft>(`${workspacePath(id)}/draft`, body, "PUT");
export const copyDraft = (id: string, body: CopyRunDraft) =>
  request<RunDraft>(`${workspacePath(id)}/draft/copy`, body);
export const previewDraft = (body: RunConfiguration, signal?: AbortSignal) =>
  request<Preview>("/preview", body, "POST", signal);
export const freezeDraft = (id: string, body: FreezeRun) =>
  request<FrozenPlan>(`${workspacePath(id)}/runs`, body);
export const authorizeRun = (id: string, run: string, body: LiveApproval) =>
  request<RunAuthorization>(`${runPath(id, run)}/authorize`, body);
export const authorizeAndStartRun = (id: string, run: string, body: LiveApproval) =>
  request<RunStatus>(`${runPath(id, run)}/authorize-and-start`, body);
export const reviewAdditionalJudging = (id: string, run: string) =>
  request<AdditionalJudgingReview>(`${runPath(id, run)}/additional-judging/review`, {});
export const authorizeAdditionalJudging = (id: string, run: string, body: AdditionalJudgingApproval) =>
  request<AdditionalJudgingStart>(`${runPath(id, run)}/additional-judging/authorize-and-start`, body);
export function authorizeReviewedRun(id: string, run: FrozenPlan, reviewed: Preview, request_id: string) {
  if (!reviewed.task_id || JSON.stringify(reviewed) !== JSON.stringify(run.preview)) {
    throw new Error("The frozen Run differs from this review. Review the current Run before authorizing.");
  }
  return authorizeAndStartRun(id, run.id, {
    request_id,
    approved: true,
    plan_digest: run.digest,
    continuation: false,
    task_id: reviewed.task_id,
    expected_task_usage: reviewed.task_paid_usage,
    expected_task_cap: reviewed.task_paid_allowance,
    task_cap: reviewed.proposal.task_call_cap,
  });
}
export const archiveRun = (id: string, run: string) =>
  request<WorkspaceDetail>(`${runPath(id, run)}/archive`, {});
export const controlRun = (
  id: string,
  run: string,
  action: "start" | "stop" | "continue",
  body: Command,
) => request<RunStatus>(`${runPath(id, run)}/${action}`, body);
export const compareRuns = (
  id: string,
  left: string,
  right: string,
  signal?: AbortSignal,
) =>
  request<RunComparison>(
    `${workspacePath(id)}/comparison?${new URLSearchParams({ left, right })}`,
    undefined,
    undefined,
    signal,
  );


export async function benchmarkV4Roster(signal: AbortSignal) {
  const response = await fetch("/api/research/v2/benchmark-v4", { signal });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error("Benchmark v4 roster is unavailable.");
  return (await response.json()) as BenchmarkRoster;
}

export const benchmarkV4Input = (id: string, signal: AbortSignal) =>
  request<RunObservation>(`/benchmark-v4/inputs/${encodeURIComponent(id)}`, undefined, undefined, signal);

export const getEvaluation = (run: string, signal?: AbortSignal) =>
  request<SemanticEvidenceReport>(
    `/semantic-evidence/runs/${encodeURIComponent(run)}`, undefined, undefined, signal,
  );
export async function getEvaluationSummary(run: string, signal: AbortSignal): Promise<SemanticRunSummary> {
  const summary = await request<SemanticRunSummary>(
    `/semantic-evidence/runs/${encodeURIComponent(run)}/summary`, undefined, undefined, signal,
  );
  // Older Workbench servers only include the matrix population in the full report.
  if (summary.run_id === run && !("proof_population" in summary)) return getEvaluation(run, signal);
  return summary;
}
export const compareEvaluations = (left: string, right: string, signal?: AbortSignal) =>
  request<SemanticComparison>(
    `/semantic-evidence/comparison?${new URLSearchParams({ left, right })}`, undefined, undefined, signal,
  );

export const getArchitectureBaseline = (signal?: AbortSignal) =>
  request<ArchitectureBaselineContract>("/benchmark-v4/architecture-baseline", undefined, undefined, signal);

export const getHybridStudy = (signal?: AbortSignal) =>
  request<HybridStudy | null>("/benchmark-v4/hybrid-study", undefined, undefined, signal);

export const getCIBenchmarkCost = (signal?: AbortSignal) =>
  request<BenchmarkCostResult[]>("/benchmark-v4/cost-results", undefined, undefined, signal);
