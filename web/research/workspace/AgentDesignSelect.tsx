import { useId } from "react";
import type { AgentDesignLabel } from "../shared/contracts";

export function AgentDesignSelect({ designs, selected, change, disabled }: {
  designs: AgentDesignLabel[];
  selected?: AgentDesignLabel;
  change: (id: string) => void;
  disabled?: boolean;
}) {
  const description = useId();
  return <>
    <label>
      Agent Design
      <select value={selected?.id ?? ""} disabled={disabled || !designs.length}
        aria-describedby={description} onChange={event => change(event.target.value)}>
        {(!selected || !designs.some(design => design.id === selected.id)) &&
          <option value={selected?.id ?? ""} disabled>{selected?.name ?? "Choose an Agent Design"}</option>}
        {designs.map(design => <option key={design.id} value={design.id}>{design.name}</option>)}
      </select>
    </label>
    <p className="muted" id={description}>{selected?.description ?? (designs.length ? "Choose an available Agent Design." : "No Agent Designs are available.")}</p>
  </>;
}
