import { useId, useRef, useState } from "react";
import type { CaseMetadata } from "../shared/contracts";
import { ReviewDialog } from "./ReviewDialog";

export function CasePicker({
  cases,
  selected,
  update,
  disabled,
  onInlineOpenChange,
}: {
  cases: CaseMetadata[];
  selected: string[];
  update: (ids: string[]) => void;
  disabled: boolean;
  onInlineOpenChange?: (open: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(selected);
  const inline = !!onInlineOpenChange;
  const selectionId = useId();
  const trigger = useRef<HTMLButtonElement>(null);

  function close() {
    setOpen(false);
    onInlineOpenChange?.(false);
    if (inline) trigger.current?.focus();
  }

  const actions = <>
    <button type="button" className="secondary" onClick={close}>Cancel</button>
    <button type="button" disabled={!pending.length} onClick={() => {
      update(pending);
      close();
    }}>
      Apply cases
    </button>
  </>;
  const choices = <>
    <div className="run-actions">
      <button type="button" className="secondary" onClick={() =>
        setPending(cases.filter(item => item.kind === "benchmark").map(item => item.id))
      }>
        All benchmark cases
      </button>
      <button type="button" className="secondary" onClick={() => setPending([])}>Clear selection</button>
    </div>
    {cases.map((item) => (
      <label className="input-option" key={item.id}>
        <input
          type="checkbox"
          checked={pending.includes(item.id)}
          onChange={(event) => setPending(event.target.checked
            ? [...pending, item.id]
            : pending.filter(id => id !== item.id))}
        />
        <span>
          <strong>{item.name}</strong>
          <span className="case-description">{item.description ?? "Description unavailable"}</span>
          <small>{item.id} · {item.kind}</small>
          <span className="case-description">{item.fixture_name}</span>
          <small>{item.fixture_description ?? "Fixture description unavailable"}</small>
        </span>
      </label>
    ))}
  </>;

  return (
    <div className="case-picker">
      <span>{selected.length} benchmark inputs selected</span>
      <button
        ref={trigger}
        type="button"
        className="secondary"
        disabled={disabled}
        aria-haspopup={inline ? undefined : "dialog"}
        aria-expanded={inline ? open : undefined}
        aria-controls={inline ? selectionId : undefined}
        onClick={() => {
          if (inline && open) {
            close();
            return;
          }
          setPending(selected);
          setOpen(true);
          onInlineOpenChange?.(true);
        }}
      >
        Choose cases
      </button>
      {inline ? (
        <div id={selectionId} className="inline-case-choices" role="group" aria-label="Benchmark cases" hidden={!open}>
          {open && <>{choices}<div className="run-actions case-selection-actions">{actions}</div></>}
        </div>
      ) : open && (
        <ReviewDialog title="Benchmark cases" close={close} actions={actions}>{choices}</ReviewDialog>
      )}
    </div>
  );
}
