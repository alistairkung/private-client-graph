import { useEffect, useState } from "react";
import { PublicHeader } from "../../shared/public/PublicHeader";
import { campaigns, roles, type Campaign, type Intervention, type ResearchEvent, type Resources, type Role } from "./campaigns";
import { liveEvents, useLiveObservatory, usePublicArchives } from "./live";
import { Trajectory } from "./Trajectory";
import "../../styles/global.css";
import "./observatory.css";

const defaultCampaign = campaigns[0];
const roleOrder: Role[] = ["analyst", "designer", "coordinator", "coding", "evaluator"];
const roleDescriptions = {
  analyst: "Finds gaps in existing evidence",
  designer: "Proposes a testable change",
  coordinator: "Commits or declines the experiment",
  coding: "Investigates and implements",
  evaluator: "Checks admission and measures results",
};
const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

export default function Observatory() {
  const [selection, setSelection] = useState(() => window.location.hash.slice(1));
  const live = selection === "live";
  const archiveId = /^archive-([a-f0-9]{16})$/.exec(selection)?.[1];
  const campaign = campaigns.find(item => item.id === selection) ?? defaultCampaign;

  useEffect(() => {
    document.title = "RSI Research Observatory · Private Client Graph";
    function onHashChange() { setSelection(window.location.hash.slice(1)); }
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  return <div className="obs-shell">
    <a className="obs-skip" href="#observatory-main" onClick={event => {
      event.preventDefault();
      document.getElementById("observatory-main")?.focus();
    }}>Skip to Observatory</a>
    <PublicHeader currentPage="observatory" />
    <main id="observatory-main" className="obs-main" tabIndex={-1}>
      <header className="obs-heading">
        <div>
          <h1>RSI Research Observatory</h1>
          <p>Follow how autonomous agents investigate, implement and test changes to Private Client Graph.</p>
        </div>
        <nav className="obs-modes" aria-label="Observatory mode">
          <a href={`#${campaign.id}`} aria-current={!live ? "page" : undefined}>Historical replay</a>
          <a href="#live" aria-current={live ? "page" : undefined}>Live</a>
        </nav>
      </header>
      {live || archiveId ? <LiveView key={archiveId ?? "live"} archiveId={archiveId} /> : <Replay key={campaign.id} campaign={campaign} />}
    </main>
  </div>;
}

function Replay({ campaign }: { campaign: Campaign }) {
  const [step, setStep] = useState<number | null>(null);
  const archives = usePublicArchives();
  const visible = step === null ? campaign.events : campaign.events.slice(0, step + 1);

  return <>
    <div className="obs-mode-bar">
      <p><span className="obs-indicator" /> Recorded campaign</p>
      <label>Campaign
        <select value={campaign.id} onChange={event => { window.location.hash = event.target.value; }}>
          {archives.map(item => <option key={item.id} value={`archive-${item.id}`}>Campaign started {formatTime(item.started_at)}</option>)}
          {campaigns.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select>
      </label>
    </div>
    <div className="obs-summary">
      <section className="obs-story">
        <p className="obs-eyebrow">{campaign.era}</p>
        <h2>{campaign.problem}</h2>
        <p>{campaign.conclusion}</p>
        <strong className="obs-incumbent">{campaign.incumbent}</strong>
      </section>
      <ResourcesPanel data={campaign.resources} costBasis={campaign.costBasis} />
    </div>
    <Team events={visible} />
    <div className="obs-columns">
      <section className="obs-panel" aria-labelledby="trajectory-heading">
        <h2 id="trajectory-heading">Scientific trajectory</h2>
        {campaign.baseline && <p className="obs-baseline">{campaign.baseline}</p>}
        <div className="obs-interventions">
          {campaign.interventions.map(intervention => <InterventionCard item={intervention} key={intervention.title} />)}
        </div>
      </section>
      <section className="obs-panel" aria-labelledby="feed-heading">
        <h2 id="feed-heading">Research activity</h2>
        <div className="obs-controls" aria-label="Replay controls">
          <button type="button" disabled={step === 0} onClick={() => setStep((step ?? campaign.events.length - 1) - 1)}>Previous</button>
          <button type="button" disabled={step === campaign.events.length - 1}
            onClick={() => setStep(step === null ? 0 : step + 1)}>{step === null ? "Start replay" : "Next"}</button>
          {step !== null && <button type="button" onClick={() => setStep(null)}>Show all</button>}
        </div>
        <p className="obs-position" aria-live="polite">
          {step === null ? `All ${visible.length} recorded events` : `Event ${step + 1} of ${campaign.events.length}`}
        </p>
        <ActivityFeed events={visible} focusedIndex={step} />
      </section>
    </div>
  </>;
}

function LiveView({ archiveId }: { archiveId?: string }) {
  const { snapshot, status } = useLiveObservatory(archiveId);
  const events = snapshot ? liveEvents(snapshot) : [];

  return <>
    <div className="obs-mode-bar">
      <p role="status"><span className={`obs-indicator ${status === "Receiving live updates" ? "obs-indicator-live" : ""}`} /> {status}</p>
      {snapshot && <p>Last update <time dateTime={snapshot.observed_at}>{formatTime(snapshot.observed_at)}</time></p>}
      {!archiveId && snapshot?.state === "closed" && snapshot.campaign &&
        <a href={`#archive-${snapshot.campaign.id}`}>Permanent campaign replay</a>}
    </div>
    {snapshot ? <>
      {snapshot.campaign && <Trajectory key={snapshot.campaign.id} campaign={snapshot.campaign} />}
      <div className="obs-summary">
        <section className="obs-story">
          <h2>{archiveId ? "Last recorded activity" : "Current research activity"}</h2>
          {snapshot.campaign && events.at(-1) && <strong>{events.at(-1)?.title}</strong>}
          <p>{events.at(-1)?.detail ?? "The publisher has connected. No public research events have arrived yet."}</p>
        </section>
        <ResourcesPanel data={snapshot.resources} costBasis="Settled ledger charges and remaining commitments come from separate accounting records." />
      </div>
      <Team events={events} />
      <div className={snapshot.campaign ? undefined : "obs-columns"}>
        {!snapshot.campaign && <section className="obs-panel">
          <h2>Scientific trajectory</h2>
          <p className="obs-baseline">{snapshot.events.some(event => event.code === "baseline")
            ? "Independent baseline recorded" : "Independent baseline update pending"}</p>
          <p>{snapshot.events.some(event => event.code === "paired")
            ? "A paired Evaluation has been recorded."
            : "Awaiting a public paired Evaluation update."}</p>
          {snapshot.events.some(event => event.code === "promoted") && <strong>Incumbent replaced</strong>}
        </section>}
        <section className="obs-panel">
          <h2>Research activity</h2>
          <ActivityFeed events={[...events].reverse().slice(0, 12)} focusedIndex={null} />
          {events.length > 12 && <details className="obs-feed-more">
            <summary>Show earlier activity</summary>
            <ActivityFeed events={[...events].reverse().slice(12)} focusedIndex={null} />
          </details>}
        </section>
      </div>
    </> : <section className="obs-panel obs-empty">
      <h2>{archiveId ? "Campaign replay unavailable" : "No live snapshot yet"}</h2>
      <p>{archiveId ? "Open the historical catalogue to find a published campaign." : "This view shows updates when a research host publishes an opted-in campaign."}</p>
      <a href={`#${defaultCampaign.id}`}>Open a recorded campaign</a>
    </section>}
  </>;
}

function Team({ events }: { events: ResearchEvent[] }) {
  const latestFirst = [...events].reverse();
  const handoff = latestFirst.find(event => event.to);
  return <section className="obs-team" aria-labelledby="team-heading">
    <div className="obs-team-heading">
      <h2 id="team-heading">Research team</h2>
      {handoff?.to && <p>Latest recorded handoff <strong>{roles[handoff.role]} → {roles[handoff.to]}</strong></p>}
    </div>
    <ul className="obs-roles">
      {roleOrder.map(role => {
        const activity = latestFirst.find(event => event.role === role);
        return <li key={role} data-active={handoff?.role === role || handoff?.to === role}>
          <span className="obs-role-icon" aria-hidden="true">{role === "evaluator" ? "✓" : "✦"}</span>
          <h3>{roles[role]}</h3>
          <p>{activity?.title ?? roleDescriptions[role]}</p>
          {!activity && <small>Awaiting recorded activity</small>}
        </li>;
      })}
    </ul>
  </section>;
}

function InterventionCard({ item }: { item: Intervention }) {
  return <article className="obs-intervention">
    <span className="obs-disposition" data-disposition={item.disposition}>{item.disposition}</span>
    <h3>{item.title}</h3>
    <p>{item.finding}</p>
    {item.paired && <div className="obs-pair">
      <strong>{item.paired.metric}</strong>
      <div><span><small>Baseline</small>{item.paired.baseline.toFixed(4)}</span>
        <span aria-hidden="true">→</span><span><small>Candidate</small>{item.paired.candidate.toFixed(4)}</span></div>
      <p>{item.paired.scope}</p>
    </div>}
  </article>;
}

function ActivityFeed({ events, focusedIndex }: { events: ResearchEvent[]; focusedIndex: number | null }) {
  if (events.length === 0) return <p>No recorded public events yet.</p>;
  return <ol className="obs-feed">
    {events.map((event, index) => <li key={`${event.at ?? index}-${index}`} data-kind={event.kind} data-focus={index === focusedIndex}>
      <details key={`detail-${index === focusedIndex}`} open={index === focusedIndex ? true : undefined}>
        <summary>
          <span className="obs-feed-meta">{roles[event.role]}{event.at && <time dateTime={event.at}>{formatTime(event.at)}</time>}</span>
          <span>{event.title}</span>
        </summary>
        <p>{event.detail}</p>
        {event.to && <small>Received by {roles[event.to]}</small>}
      </details>
    </li>)}
  </ol>;
}

function ResourcesPanel({ data, costBasis }: { data: Resources; costBasis?: string }) {
  const formatUSD = (value?: number | null) => value == null ? "Unavailable" : currency.format(value);
  const duration = data.elapsed_seconds;
  const elapsed = duration == null ? "Unavailable" :
    `${Math.floor(duration / 60)}m ${String(duration % 60).padStart(2, "0")}s`;
  const remaining = data.remaining_requests == null ? "Unavailable" :
    `${data.remaining_requests} requests${data.remaining_usd == null ? "" : ` · ${formatUSD(data.remaining_usd)}`}`;
  return <section className="obs-resources" aria-label="Campaign resources">
    <dl>
      <div className="obs-cost"><dt>Estimated provider spend</dt><dd data-unavailable={data.receipt_usd == null || undefined}>{formatUSD(data.receipt_usd)}</dd></div>
      <div><dt>Conservative ledger charges</dt><dd>{formatUSD(data.ledger_usd)}</dd></div>
      <div><dt>Requests consumed</dt><dd>{data.requests ?? "Unavailable"}</dd></div>
      <div><dt>Elapsed time</dt><dd>{elapsed}</dd></div>
      <div><dt>Remaining execution authority</dt><dd>{remaining}</dd></div>
    </dl>
    {costBasis && <p>{costBasis}</p>}
  </section>;
}

function formatTime(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium", timeStyle: "medium",
  }).format(new Date(value));
}
