import { useRef, useState } from "react";
import type { AdditionalJudgingReview } from "../shared/contracts";
import { authorizeAdditionalJudging, reviewAdditionalJudging } from "./api";
import { ReviewDialog } from "./ReviewDialog";

const usd = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", maximumFractionDigits: 8,
});

export function AdditionalJudging({ experiment, run, disabled, onStart }: {
  experiment: string;
  run: string;
  disabled: boolean;
  onStart: () => void;
}) {
  const [review, setReview] = useState<AdditionalJudgingReview>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const requestId = useRef("");

  async function act(approve: boolean) {
    if (inFlight.current || disabled) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      if (approve && review) {
        await authorizeAdditionalJudging(experiment, run, {
          request_id: requestId.current,
          plan_digest: review.plan_digest,
          approved: true,
        });
        setReview(undefined);
        onStart();
      } else {
        const result = await reviewAdditionalJudging(experiment, run);
        requestId.current = crypto.randomUUID();
        setReview(result);
      }
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  return <>
    <button disabled={busy || disabled} onClick={() => void act(false)}>Review additional judging</button>
    {!review && error && <p role="alert">{error}</p>}
    {review && <ReviewDialog title="Review additional judging" busy={busy} close={() => setReview(undefined)}
      actions={<button disabled={busy || disabled} onClick={() => void act(true)}>
        {busy ? "Starting…" : "Authorize and run judging"}
      </button>}>
      <p>Use this Run’s existing graphs and verified judgments.</p>
      <dl>
        <dt>Remaining new judgment attempts</dt>
        <dd>{review.remaining_attempts}</dd>
        <dt>Maximum cost for the additional assessment</dt>
        <dd>{usd.format(Number(review.maximum_usd))}</dd>
      </dl>
      {error && <p role="alert">{error}</p>}
    </ReviewDialog>}
  </>;
}
