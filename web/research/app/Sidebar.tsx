import { useCallback, useEffect, useRef, useState } from "react";
import { listWorkspaces } from "../workspace/api";
import { useRead } from "../shared/useRead";
import { ReadState } from "../shared/presentation";

export function Sidebar({
  selected,
  executable,
  benchmarkAvailable,
  benchmarkSelected,
  exploratoryAvailable,
  exploratorySelected,
  revision,
  collapsed,
  toggle,
  saving,
}: {
  selected: string | null;
  executable: boolean;
  benchmarkAvailable?: boolean;
  benchmarkSelected?: boolean;
  exploratoryAvailable: boolean;
  exploratorySelected: boolean;
  revision: number;
  collapsed: boolean;
  toggle: () => void;
  saving: boolean;
}) {
  const [query, setQuery] = useState("");
  const [narrow, setNarrow] = useState(
    () => matchMedia("(width < 760px)").matches,
  );
  const [open, setOpen] = useState(false);
  const drawer = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const load = useCallback(
    (signal: AbortSignal) => {
      void revision;
      return listWorkspaces(signal);
    },
    [revision],
  );
  const { data, error, retry } = useRead(load);
  function close() {
    drawer.current?.close();
    setOpen(false);
    trigger.current?.focus();
  }
  useEffect(() => {
    const media = matchMedia("(width < 760px)");
    const change = () => {
      drawer.current?.close();
      setOpen(false);
      setNarrow(media.matches);
    };
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, []);
  const identity = (
    <div className="experiment-sidebar-identity">
      <strong>Private Client Graph</strong>
      <p>Research Workbench</p>
    </div>
  );
  const content = (
    <>
      {executable && (
        <a
          className="new-experiment"
          href="#new=1"
          onClick={(event) => {
            if (saving) {
              event.preventDefault();
              return;
            }
            if (narrow) close();
          }}
        >
          New experiment
        </a>
      )}
      {saving && (
        <p role="status">
          Save or correct the draft before switching experiments.
        </p>
      )}
      <label>
        Find an experiment
        <input
          type="search"
          placeholder="Search workspaces"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </label>
      {!data ? (
        <ReadState error={error} retry={retry} />
      ) : (
        <nav aria-label="Experiments">
          {data.items
            .filter((item) =>
              `${item.name} ${item.hypothesis ?? ""} ${item.id}`
                .toLowerCase()
                .includes(query.toLowerCase()),
            )
            .map((item) => (
              <a
                key={item.id}
                href={`#workspace=${item.id}`}
                aria-current={selected === item.id ? "page" : undefined}
                onClick={(event) => {
                  if (saving) {
                    event.preventDefault();
                    return;
                  }
                  if (narrow) close();
                }}
              >
                <strong>{item.name}</strong>
                <small>
                  {item.run_ids.length} Runs · {item.integrity}
                </small>
                {item.hypothesis && <small>{item.hypothesis}</small>}
                {item.reason && <small>{item.reason}</small>}
              </a>
            ))}
          {!data.items.length && <p>No experiments yet.</p>}
        </nav>
      )}
      <nav className="research-reference-links" aria-label="Research references">
        {executable && <a href="#new-run=1" onClick={(event) => {
          if (saving) event.preventDefault();
          else if (narrow) close();
        }}>New run</a>}
        <a href="#experiments=1" onClick={(event) => {
          if (saving) event.preventDefault();
          else if (narrow) close();
        }}>Experiments</a>
        <a href="#browse=1"
          onClick={(event) => {
            if (saving) event.preventDefault();
            else if (narrow) close();
          }}>
          Legacy study history
        </a>
        {benchmarkAvailable && (
          <a href="#benchmark=v4" aria-current={benchmarkSelected ? "page" : undefined}
            onClick={(event) => {
              if (saving) event.preventDefault();
              else if (narrow) close();
            }}>
            <strong>Benchmark v4</strong>
            <small>20 Matters · 35 evaluation inputs</small>
          </a>
        )}
      </nav>
      {exploratoryAvailable && (
        <nav
          aria-label="Exploratory workloads"
          className="exploratory-sidebar-link"
        >
          <a
            href="#exploratory=1"
            aria-current={exploratorySelected ? "page" : undefined}
            onClick={(event) => {
              if (saving) {
                event.preventDefault();
                return;
              }
              if (narrow) close();
            }}
          >
            <strong>Exploratory Scale Workload</strong>
            <small>65 Sources · Unqualified · Unscored</small>
          </a>
        </nav>
      )}
      <p className="muted">Local · Synthetic research</p>
    </>
  );
  if (!narrow) {
    const action = collapsed ? "Expand experiments" : "Collapse experiments";
    return (
      <div className="experiment-sidebar" data-collapsed={collapsed}>
        <header className="experiment-sidebar-header">
          {!collapsed && identity}
          <button
            type="button"
            className="experiment-sidebar-icon"
            aria-label={action}
            title={action}
            aria-expanded={!collapsed}
            aria-controls="experiment-sidebar"
            onClick={toggle}
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <rect x="3" y="4" width="18" height="16" rx="2" />
              <path d="M9 4v16" />
              <path d={collapsed ? "m14 9 3 3-3 3" : "m17 9-3 3 3 3"} />
            </svg>
          </button>
        </header>
        <aside id="experiment-sidebar" className="experiment-sidebar-content" aria-label="Experiment sidebar" hidden={collapsed}>
          {content}
        </aside>
      </div>
    );
  }
  return (
    <>
      <button
        type="button"
        className="workspace-sidebar-toggle secondary"
        ref={trigger}
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-controls="experiment-sidebar"
        onClick={() => {
          drawer.current?.showModal();
          setOpen(true);
        }}
      >
        Experiments
      </button>
      <dialog
        id="experiment-sidebar"
        ref={drawer}
        className="experiment-drawer"
        aria-label="Experiments"
        onKeyDown={(event) => {
          if (event.key !== "Tab") return;
          const controls = Array.from(
            event.currentTarget.querySelectorAll<HTMLElement>(
              "button:not(:disabled), a[href], input:not(:disabled)",
            ),
          );
          const first = controls[0],
            last = controls.at(-1);
          if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last?.focus();
          } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first?.focus();
          }
        }}
        onClose={() => {
          setOpen(false);
          trigger.current?.focus();
        }}
      >
        <header className="experiment-sidebar-header">
          {identity}
          <button type="button" className="experiment-sidebar-icon" aria-label="Close experiments" onClick={close}>
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
              <path d="m5 5 10 10M15 5 5 15" />
            </svg>
          </button>
        </header>
        {content}
      </dialog>
    </>
  );
}
