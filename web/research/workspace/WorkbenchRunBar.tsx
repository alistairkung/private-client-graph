import { useId, type ReactNode } from "react";
import { Select } from "@base-ui/react/select";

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
  const selectionId = useId();
  const stateId = useId();
  const current = options.find(option => option.id === selected);
  return (
    <section className="workbench-run-bar" aria-label="Run controls">
      {options.length > 0 && (
        <Select.Root value={current?.id ?? null} onValueChange={id => { if (id !== null) select(id); }}
          items={options.map(({ id, label }) => ({ value: id, label }))} modal={false}>
          <Select.Trigger className="workbench-run-selection" aria-label={selectionLabel}
            aria-describedby={current ? `${selectionId} ${stateId}` : undefined}>
            <Select.Value id={selectionId} className="workbench-run-value" placeholder="Loading selection…" />
            {current && <span id={stateId} className="selected-run-state">{current.lifecycle.replaceAll("_", " ")}</span>}
            <Select.Icon className="workbench-run-caret">
              <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none">
                <path d="m4 6 4 4 4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </Select.Icon>
          </Select.Trigger>
          <Select.Portal>
            <Select.Positioner className="workbench-run-positioner" align="start" sideOffset={6} alignItemWithTrigger={false}>
              <Select.Popup className="workbench-run-menu">
                <Select.List aria-label={selectionLabel}>
                  {options.map(option => (
                    <Select.Item key={option.id} value={option.id} className="workbench-run-option">
                      <Select.ItemText>{option.label}</Select.ItemText>
                      <Select.ItemIndicator className="workbench-run-check">
                        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none">
                          <path d="m3.5 8 3 3 6-6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                        </svg>
                      </Select.ItemIndicator>
                    </Select.Item>
                  ))}
                </Select.List>
              </Select.Popup>
            </Select.Positioner>
          </Select.Portal>
        </Select.Root>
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
