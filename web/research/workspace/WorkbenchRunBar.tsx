import { useId, type ReactNode } from "react";

export type WorkbenchRunOption = { id: string; label: string; lifecycle: string };

export function WorkbenchRunBar({ options, selected, select, activity, record, recordOpen, draft, selectionLabel = "Selected Run" }: {
  options: WorkbenchRunOption[];
  selected?: string;
  select: (id: string) => void;
  activity?: ReactNode;
  record?: ReactNode;
  recordOpen?: boolean;
  draft?: { target: string; open: () => void };
  selectionLabel?: string;
}) {
  const recordId = useId();
  const current = options.find(option => option.id === selected);
  return (
    <section className="workbench-run-bar" aria-label="Run controls">
      {options.length > 0 && (
        <div className="workbench-run-selection">
          <select aria-label={selectionLabel} value={current?.id ?? ""} onChange={event => select(event.target.value)}>
            {!current && <option value="" disabled>Loading selection</option>}
            {options.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
          </select>
          {current && <span className="selected-run-state">{current.lifecycle.replaceAll("_", " ")}</span>}
        </div>
      )}
      <div className="workbench-run-actions">
        {record && (
          <details className="workbench-run-record" name="workbench-run-panels" open={recordOpen}>
            <summary aria-controls={recordId}>Run record</summary>
            <div id={recordId} className="workbench-record-panel">{record}</div>
          </details>
        )}
        {draft && (
          <button className="next-run-toggle" type="button" aria-haspopup="dialog"
            aria-controls={draft.target} onClick={draft.open}>Next run</button>
        )}
      </div>
      {activity}
    </section>
  );
}
