export type ResearchText = (key: string, values?: Record<string, string | number>) => string;

export const researchText: ResearchText = (key, values = {}) =>
  key.replace(/\{(\w+)\}/g, (token, name: string) => String(values[name] ?? token));

export const metric = (value: number | null) =>
  value === null ? "Unavailable" : value.toFixed(3);

export function percentMetric(value: number | null) {
  return value === null ? "Unavailable" : `${(value * 100).toFixed(2)}%`;
}

export type ScoreRange = { lower: number; upper: number };

export function percentScore(value: number | null, range?: ScoreRange) {
  return range ? `${percentMetric(range.lower)}–${percentMetric(range.upper)}` : percentMetric(value);
}
