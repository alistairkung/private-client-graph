import { useEffect, useId, useRef, useState } from "react";
import type {
  BenchmarkRoster,
  Capabilities,
  CaseMetadata,
  ExecutionAvailability,
  RunDetail,
  RunDraft,
  RunStatus,
  WorkspaceDetail,
} from "../shared/contracts";
import {
  copyDraft,
  getAvailability,
  getCases,
  getRun,
  getWorkspace,
} from "./api";
import { DraftEditor } from "./DraftEditor";
import { RunChart } from "./RunChart";
import { RunInspection } from "./RunInspection";
import { RunExecution } from "./RunExecution";
import { readActiveRun, reconcileRuns, runsToRead } from "./workspace-snapshots";
import { WorkbenchRunActivity } from "./WorkbenchRunActivity";
import { WorkbenchRunBar } from "./WorkbenchRunBar";
import { hasPublishedEvaluationWarnings, hasUnifiedEvaluation, runStatusLabel, scorePublication, type GraphScope } from "./benchmark-metrics";
import { useRetainedAssessments } from "./use-retained-assessments";
import { WorkbenchFrame } from "./WorkbenchFrame";
import { BenchmarkRunSummary } from "./BenchmarkRunSummary";

export function Workspace({
  id,
  selected,
  openFrozenReview = false,
  select,
  capabilities,
  benchmark,
  changed,
  saving,
}: {
  id: string;
  selected: string | null;
  openFrozenReview?: boolean;
  select: (id: string | null) => void;
  capabilities: Capabilities | null;
  benchmark?: BenchmarkRoster | null;
  changed: () => void;
  saving: (busy: boolean) => void;
}) {
  const [workspace, setWorkspace] = useState<WorkspaceDetail>();
  const [runs, setRuns] = useState<RunDetail[]>([]);
  const assessments = useRetainedAssessments(runs);
  const [graphScope, setGraphScope] = useState<GraphScope>("combined_graph");
  const [defaultRunId, setDefaultRunId] = useState<string>();
  const retainedRuns = useRef<RunDetail[]>([]);
  const [cases, setCases] = useState<CaseMetadata[]>([]);
  const [availability, setAvailability] =
    useState<ExecutionAvailability | null>(null);
  const [executionProgress, setExecutionProgress] = useState<RunStatus>();
  const [failures, setFailures] = useState(new Map<string, string>());
  const [readError, setReadError] = useState("");
  const [copyError, setCopyError] = useState("");
  const [retry, setRetry] = useState(0);
  const [copiedDraft, setCopiedDraft] = useState<RunDraft>();
  const [draftBusy, setDraftBusy] = useState(true);
  const [copying, setCopying] = useState(false);
  const [executionId, setExecutionId] = useState<string | null>(() => openFrozenReview ? selected : null);
  const [trackedRunId, setTrackedRunId] = useState<string | null>(null);
  const evaluation = useRef<HTMLDivElement>(null);
  const draftTarget = useId();
  const [draftOpen, setDraftOpen] = useState(false);
  const focusRun = useRef<string | null>(null);
  const [selectionRevision, setSelectionRevision] = useState(0);
  const copyCommand = useRef<string | null>(null);
  const copyLock = useRef(false);
  useEffect(() => () => saving(false), []);
  const refresh = () => setRetry((value) => value + 1);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let refreshAll = true;
    let failed = new Set<string>();
    async function load() {
      let shouldPoll = true;
      try {
        const [detail, status, catalog] = await Promise.all([
          getWorkspace(id, controller.signal),
          getAvailability(controller.signal),
          refreshAll ? getCases(controller.signal) : undefined,
        ]);
        if (controller.signal.aborted) return;
        const active = status.active_run_id && detail.run_ids.includes(status.active_run_id) ? status.active_run_id : null;
        setWorkspace(previous => previous ? { ...detail, draft: previous.draft } : detail);
        if (catalog) setCases(catalog);
        setAvailability(status);
        if (active) setTrackedRunId(active);
        setExecutionProgress(previous => previous?.plan.id === active ? previous : undefined);
        const requested = runsToRead(detail.run_ids, retainedRuns.current, failed, active, refreshAll);
        const activeRead = active && !detail.read_only_import
          ? readActiveRun(id, active, retainedRuns.current.find(item => item.id === active), controller.signal, setExecutionProgress)
          : undefined;
        const results = await Promise.allSettled(requested.map(run => run === active && activeRead
          ? activeRead
          : getRun(id, run, controller.signal)));
        if (controller.signal.aborted) return;
        const reads = new Map(requested.map((run, index) => [run, results[index]]));
        failed = new Set(requested.filter(run => reads.get(run)?.status === "rejected"));
        const verifiedRuns = reconcileRuns(retainedRuns.current, detail.run_ids, reads);
        retainedRuns.current = verifiedRuns;
        setDefaultRunId(previous => previous && detail.run_ids.includes(previous)
          ? previous
          : (verifiedRuns.filter(run => run.lifecycle === "complete" || hasPublishedEvaluationWarnings(run)).at(-1) ?? verifiedRuns.at(-1))?.id);
        setReadError("");
        setRuns(verifiedRuns);
        setFailures(new Map([...failed].map(run => {
          const result = reads.get(run);
          return [run, result?.status === "rejected" && result.reason instanceof Error ? result.reason.message : ""];
        })));
        refreshAll = false;
        // Imported Runs are immutable and are verified again on each explicit read.
        shouldPoll = !detail.read_only_import;
      } catch (error) {
        if (!controller.signal.aborted) setReadError((error as Error).message);
      }
      if (shouldPoll && !controller.signal.aborted)
        timer = setTimeout(load, 2000);
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [id, retry]);
  const editCapabilities = workspace?.read_only_import ? null : capabilities;
  const run =
    runs.find((item) => item.id === (selected ?? defaultRunId)) ??
    (selected ? undefined : runs.at(-1));
  const resultsRun = run && (run.benchmark_v4 || run.benchmark) ? run : undefined;
  const activeId = availability?.active_run_id;
  const activeRun = runs.find(item => item.id === activeId)
    ?? runs.find(item => ["running", "stopping"].includes(item.lifecycle));
  const progressRun = activeRun ?? runs.find(item => item.id === trackedRunId);
  const progressId = progressRun?.id;
  const reviewedRun = runs.find(item => item.id === executionId);
  useEffect(() => {
    if (reviewedRun?.lifecycle !== "complete") return;
    setExecutionId(null);
    if (run?.id !== reviewedRun.id) select(reviewedRun.id);
  }, [reviewedRun, run?.id, select]);
  const executionRun = reviewedRun ?? activeRun ?? progressRun ?? run;
  const topExecutionRuns = activeRun ? [activeRun] : [];
  if (executionRun && executionRun !== activeRun && (reviewedRun || progressId === executionRun.id)) {
    topExecutionRuns.push(executionRun);
  }
  const historicalReplayUnavailable = selected && failures.get(selected)?.startsWith("Exact historical retrieval replay is unavailable.");
  const delayed = !!readError || failures.size > 0;
  useEffect(() => {
    if (!run || focusRun.current !== run.id) return;
    focusRun.current = null;
    const target = evaluation.current;
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({
      block: "start",
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
        ? "instant"
        : "smooth",
    });
  }, [run?.id, selectionRevision]);
  function selectEvaluation(id: string) {
    focusRun.current = id;
    setSelectionRevision((value) => value + 1);
    setExecutionId(null);
    setTrackedRunId(null);
    select(id);
  }
  function selectRunInPlace(id: string) {
    focusRun.current = null;
    setExecutionId(null);
    setTrackedRunId(null);
    select(id);
  }
  async function useRunConfiguration(runId: string) {
    if (!workspace || copyLock.current) return;
    copyLock.current = true;
    setDraftOpen(true);
    setCopying(true);
    setCopyError("");
    copyCommand.current ??= crypto.randomUUID();
    try {
      const draft = await copyDraft(id, {
        request_id: copyCommand.current,
        expected_revision: workspace.draft.revision,
        run_id: runId,
      });
      setWorkspace((value) => value && { ...value, draft });
      setCopiedDraft(draft);
      copyCommand.current = null;
    } catch (error) {
      setCopyError((error as Error).message);
    } finally {
      copyLock.current = false;
      setCopying(false);
    }
  }
  function removeFromHistory(runId: string) {
    retainedRuns.current = retainedRuns.current.filter(item => item.id !== runId);
    setRuns(retainedRuns.current);
    setWorkspace((value) => value && { ...value, run_ids: value.run_ids.filter((id) => id !== runId) });
    setExecutionId(null);
    if (selected === runId) select(null);
    refresh();
    changed();
  }
  const runNumber = (runId: string) =>
    workspace ? workspace.run_numbers?.[runId] ?? workspace.run_ids.indexOf(runId) + 1 : 0;
  const renderExecution = (executionRun: RunDetail, compact = false) => workspace && editCapabilities && (
    <RunExecution
      key={executionRun.id}
      run={executionRun}
      number={runNumber(executionRun.id)}
      compact={compact}
      reviewRequested={executionId === executionRun.id && executionRun.lifecycle === "frozen"}
      availability={availability}
      refresh={refresh}
      delayed={delayed}
      assessment={assessments.reads.get(executionRun.id)}
      copy={draftBusy || copying ? undefined : () => void useRunConfiguration(executionRun.id)}
      started={() => {
        setExecutionId(null);
        select(executionRun.id);
      }}
      archived={() => removeFromHistory(executionRun.id)}
    />
  );
  const draftEditor = workspace && editCapabilities && (
    <DraftEditor
      id={id}
      disabled={copying}
      copiedDraft={copiedDraft}
      dialog={workspace.run_ids.length ? { id: draftTarget, open: draftOpen, close: () => setDraftOpen(false), copyError } : undefined}
      copyConfiguration={run ? {
        label: `Copy Run ${runNumber(run.id)} configuration`,
        disabled: draftBusy,
        copy: () => void useRunConfiguration(run.id),
      } : undefined}
      draft={workspace.draft}
      runIds={workspace.run_ids}
      runNumbers={workspace.run_numbers}
      extractorRuns={runs}
      benchmark={benchmark}
      cases={cases}
      capabilities={editCapabilities}
      saving={(busy) => {
        setDraftBusy(busy);
        saving(busy);
      }}
      saved={(draft) =>
        setWorkspace((value) => value && { ...value, draft })
      }
      frozen={(id, started) => {
        setDraftOpen(false);
        if (started) {
          setExecutionId(null);
          select(id);
        } else {
          setExecutionId(id);
          select(run?.id ?? id);
        }
        refresh();
        changed();
      }}
    />
  );
  const activeProgressRun = activeRun && ["running", "stopping"].includes(activeRun.lifecycle) ? activeRun : undefined;
  const liveStatus = executionProgress && executionProgress.plan.id === activeId &&
    ["running", "stopping"].includes(executionProgress.state) ? executionProgress : undefined;
  const awaitingActive = activeId && workspace?.run_ids.includes(activeId) &&
    (!activeRun || activeRun.lifecycle === "frozen" || !!liveStatus);
  const activeProgressId = activeProgressRun?.id ?? (awaitingActive ? activeId : undefined);
  const candidate = progressRun ?? run;
  const completedAssessment = candidate && assessments.reads.get(candidate.id);
  const awaitingRetainedRun = trackedRunId && !progressRun && workspace?.run_ids.includes(trackedRunId) &&
    !failures.has(trackedRunId) ? trackedRunId : undefined;
  const awaitingAssessment = candidate?.lifecycle === "complete" && hasUnifiedEvaluation(candidate) &&
    !completedAssessment?.summary && !completedAssessment?.error ? candidate.id : undefined;
  const verifying = editCapabilities && (awaitingRetainedRun ?? awaitingAssessment);
  const runActivity = activeProgressId ? (editCapabilities && activeProgressRun && !liveStatus
    ? renderExecution(activeProgressRun, true)
    : <WorkbenchRunActivity key={activeProgressId} number={runNumber(activeProgressId)}
        lifecycle={activeProgressRun?.lifecycle ?? liveStatus?.state ?? "running"}
        coverage={activeProgressRun?.execution_progress ?? activeProgressRun?.evaluation.aggregate.coverage}
        starting={!activeProgressRun && !liveStatus}
        assessing={!liveStatus && !!activeProgressRun && hasUnifiedEvaluation(activeProgressRun) && activeProgressRun.benchmark_v4?.state === "complete"}
        assessment={assessments.reads.get(activeProgressId)}
        executionStatus={liveStatus}
        delayed={delayed && !liveStatus} />) : verifying && <WorkbenchRunActivity key={verifying}
        number={runNumber(verifying)} lifecycle="complete" assessing verifying delayed={delayed} />;
  const needsExecutionControls = (item: RunDetail) =>
    item.id !== activeProgressId && (["frozen", "stopped", "interrupted", "failed"].includes(item.lifecycle) || item.can_archive);
  const executionControls = [...new Set([...topExecutionRuns, run].filter((item): item is RunDetail => !!item && !!needsExecutionControls(item)))];
  return (
    <>
      {!workspace ? (
        readError ? <p role="alert">{readError} <button onClick={refresh}>Retry workspace</button></p>
          : <p role="status">Loading experiment…</p>
      ) : (
        <WorkbenchFrame
          title={workspace.name}
          summary={`${workspace.run_ids.length} Runs${editCapabilities ? "" : " · Read-only"}`}
          about={(workspace.hypothesis || workspace.description) && <>
            {workspace.hypothesis && <p>{workspace.hypothesis}</p>}
            {workspace.description && <p>{workspace.description}</p>}
          </>}
        >
          {workspace.run_ids.length > 0 && (
            <WorkbenchRunBar
              options={runs.map(item => ({
                id: item.id,
                label: [`Run ${runNumber(item.id)}`, item.agent_design?.name].filter(Boolean).join(" · "),
                lifecycle: runStatusLabel(item, assessments.reads.get(item.id)?.summary?.state),
              }))}
              selected={run?.id}
              select={selectRunInPlace}
              activity={runActivity}
              record={run?.benchmark && <BenchmarkRunSummary key={run.id} run={run} benchmark={run.benchmark} />}
              draft={editCapabilities ? { target: draftTarget, open: () => setDraftOpen(true) } : undefined}
            />
          )}
          {draftEditor}
          {executionControls.map(item => renderExecution(item))}
          {workspace.run_ids.length > 0 && (
            <RunChart
              workspace={workspace}
              runs={runs}
              assessments={assessments}
              selected={run?.id ?? null}
              select={selectEvaluation}
              selectInPlace={selectRunInPlace}
              resultsFirst
              scope={{ value: graphScope, select: setGraphScope }}
              overview={resultsRun ? { run: resultsRun, number: runNumber(resultsRun.id) } : undefined}
              collapseHistory={workspace.read_only_import && !!run?.benchmark}
            />
          )}
          {selected && !run && !failures.has(selected) && (
            <p role="status">Loading selected Run…</p>
          )}
          {historicalReplayUnavailable && (
            <p role="status">Exact historical retrieval replay is unavailable. <a href="#architecture-baseline=1">View the sealed canonical results</a>.</p>
          )}
          {run && (
            <div
              ref={evaluation}
              tabIndex={-1}
              className="selected-evaluation"
              role="region"
              aria-label="Selected Run evaluation"
            >
              <RunInspection
                key={`inspection-${run.id}`}
                workspace={workspace}
                run={run}
                number={runNumber(run.id)}
                runs={runs}
                graphScope={graphScope}
                canCompare={item => {
                  const read = assessments.reads.get(item.id);
                  return scorePublication(item, read?.summary?.state, read?.error) === "published";
                }}
              />
            </div>
          )}
          {delayed && (
            <p role="status">
              Refresh delayed. {runs.length ? "Showing the last verified results." : "Run results could not be read."}{" "}
              <button onClick={refresh}>Retry read</button>
            </p>
          )}
        </WorkbenchFrame>
      )}
    </>
  );
}
