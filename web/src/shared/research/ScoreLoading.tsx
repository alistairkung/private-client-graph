import "./score-loading.css";

export function ScoreLoading({ label = "Loading…" }: { label?: string }) {
  return <span className="score-loading"><i aria-hidden="true" />{label}</span>;
}
