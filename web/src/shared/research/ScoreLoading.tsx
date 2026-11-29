import "./score-loading.css";

export function ScoreLoading({ label = "Loading…", quiet = false }: { label?: string; quiet?: boolean }) {
  return quiet
    ? <span className="score-loading" data-quiet><span>{label}</span></span>
    : <span className="score-loading"><i aria-hidden="true" />{label}</span>;
}
