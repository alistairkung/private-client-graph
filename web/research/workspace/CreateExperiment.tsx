import { useRef, useState } from "react";
import { createWorkspace } from "./api";

export function CreateExperiment({
  created,
}: {
  created: (id: string) => void;
}) {
  const [name, setName] = useState("");
  const [hypothesis, setHypothesis] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const command = useRef(crypto.randomUUID());
  const locked = useRef(false);
  return (
    <section className="rounded-workbench create-workspace">
      <header className="workspace-heading">
        <h1>New experiment</h1>
        <p>Name the question you want to investigate.</p>
      </header>
      <form
        className="workbench-form"
        aria-label="New experiment details"
        aria-busy={busy}
        onSubmit={async (event) => {
          event.preventDefault();
          if (locked.current) return;
          locked.current = true;
          setBusy(true);
          setError("");
          try {
            const result = await createWorkspace({
              request_id: command.current,
              name,
              hypothesis: hypothesis || null,
              description: description || null,
            });
            created(result.id);
          } catch (error) {
            setError((error as Error).message);
          } finally {
            locked.current = false;
            setBusy(false);
          }
        }}
      >
        <fieldset
          disabled={busy}
          onChange={() => {
            command.current = crypto.randomUUID();
          }}
        >
          <label className="experiment-name">
            Experiment name
            <input
              required
              maxLength={200}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label>
            Hypothesis (optional)
            <textarea
              maxLength={4000}
              value={hypothesis}
              onChange={(e) => setHypothesis(e.target.value)}
            />
          </label>
          <label>
            Description (optional)
            <textarea
              maxLength={4000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <div className="experiment-form-actions">
            <button type="submit" disabled={!name.trim() || busy}>
              {busy ? "Creating…" : "Create experiment"}
            </button>
          </div>
        </fieldset>
        {error && <p role="alert">{error}</p>}
      </form>
    </section>
  );
}
