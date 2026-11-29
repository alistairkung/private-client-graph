import { useId } from "react";
import { Menu } from "@base-ui/react/menu";
import { graphScopes, type GraphScope } from "./benchmark-metrics";

export type EvaluationScope = { value: GraphScope; select: (scope: GraphScope) => void };
export type EvaluationAction = { label: string; activate: () => void; disabled?: boolean };

export function EvaluationControls({ scope, actions }: {
  scope: EvaluationScope;
  actions: EvaluationAction[];
}) {
  const id = useId();
  return (
    <div className="evaluation-controls">
      <div className="evaluation-scope" role="radiogroup" aria-label="Graph scope">
        {graphScopes.map(value => (
          <label key={value}>
            <input type="radio" name={id} checked={value === scope.value} onChange={() => scope.select(value)} />
            <span>{value === "combined_graph" ? "Combined" : "Qualified"}</span>
          </label>
        ))}
      </div>
      {actions.length > 0 && (
        <Menu.Root modal={false}>
          <Menu.Trigger className="secondary evaluation-menu-trigger" aria-label="Evaluation actions">
            <svg width="20" height="20" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
              <circle cx="4" cy="10" r="1.5" />
              <circle cx="10" cy="10" r="1.5" />
              <circle cx="16" cy="10" r="1.5" />
            </svg>
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Positioner className="evaluation-menu-positioner" align="end" sideOffset={6}>
              <Menu.Popup className="evaluation-menu">
                {actions.map(({ label, activate, disabled }) => (
                  <Menu.Item key={label} className="evaluation-menu-action" onClick={activate} disabled={disabled}>
                    {label}
                  </Menu.Item>
                ))}
              </Menu.Popup>
            </Menu.Positioner>
          </Menu.Portal>
        </Menu.Root>
      )}
    </div>
  );
}
