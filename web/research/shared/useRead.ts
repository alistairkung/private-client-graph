import { useEffect, useState } from "react";

export function useRead<T>(
  load: (signal: AbortSignal) => Promise<T>,
  { retainData = false }: { retainData?: boolean } = {},
) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string>();
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    if (!retainData) setData(undefined);
    setError(undefined);
    load(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setData(value);
      })
      .catch((reason) => {
        if (!controller.signal.aborted)
          setError(
            reason instanceof Error ? reason.message : "Research read failed.",
          );
      });
    return () => controller.abort();
  }, [load, retainData, revision]);
  return { data, error, retry: () => setRevision((value) => value + 1) };
}
