import { useState, type ReactNode } from "react";
import { roles, type ResearchEvent, type Role } from "./campaigns";
import "../../shared/research/research-progress.css";

const stages = [
  ["analyst", "Analysis"],
  ["designer", "Intervention design"],
  ["coordinator", "Coordination"],
  ["coding", "Implementation"],
  ["evaluator", "Evaluation"],
] as const;

export function ResearchProgress({ events, current, children }: {
  events: ResearchEvent[];
  current: boolean;
  children?: ReactNode;
}) {
  const [selection, setSelection] = useState<Role | null>(null);
  const recent = [...events].reverse();
  const latest = recent[0];
  const handoff = recent.find(event => event.to);
  const selected = selection ?? latest?.role ?? stages[0][0];
  const activity = recent.find(event => event.role === selected);

  return <section className="research-progress-band obs-progress" aria-labelledby="obs-progress-title">
    <div className="obs-progress-header">
      <h2 id="obs-progress-title">Research progress</h2>
      {handoff?.to && <p>Latest handoff <strong>{roles[handoff.role]} → {roles[handoff.to]}</strong></p>}
    </div>
    <div className="obs-progress-stages" role="group" aria-label="Research stages">
      {stages.map(([role, label]) => (
        <button key={role} type="button" aria-pressed={role === selected}
          aria-current={current && role === latest?.role ? "step" : undefined}
          aria-controls="obs-stage-activity" onClick={() => setSelection(role === latest?.role ? null : role)}>
          {label}
        </button>
      ))}
    </div>
    <div className="obs-progress-detail" id="obs-stage-activity" aria-live="polite" aria-atomic="true">
      <div className="research-progress-status">
        <strong>{activity?.title ?? "No activity recorded"}</strong>
        <span>{roles[selected]}</span>
      </div>
      {activity && <p>{activity.detail}</p>}
    </div>
    {children}
  </section>;
}
