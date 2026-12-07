export interface SourcePriorityScore {
  metric_id: number;
  score: number;
  prev_score?: number | null;
  reason?: string | null;
  modified?: string | null;
  expires_at?: string | null;
}

export const formatPriorityScore = (score: number): string => {
  if (!Number.isFinite(score)) return String(score);
  const abs = Math.abs(score);
  if (abs === 0) return "0";
  if (abs >= 1000 || abs < 0.001) return score.toExponential(2);
  if (abs >= 100) return Number(score.toFixed(1)).toString();
  if (abs >= 10) return Number(score.toFixed(2)).toString();
  return Number(score.toFixed(3)).toString();
};

export type PriorityTrend = "up" | "down" | "flat";

export const getPriorityTrend = (
  score: number,
  prevScore: number | null | undefined,
): PriorityTrend => {
  if (prevScore == null || !Number.isFinite(prevScore)) return "flat";
  const diff = score - prevScore;
  if (Math.abs(diff) <= 1e-12) return "flat";
  return diff > 0 ? "up" : "down";
};

export const isPriorityTrendImproved = (
  trend: PriorityTrend,
  higherIsBetter: boolean,
): boolean | null => {
  if (trend === "flat") return null;
  return higherIsBetter ? trend === "up" : trend === "down";
};

export const formatPriorityPillLabel = (
  score: number,
  prevScore?: number | null,
): string => {
  const formatted = formatPriorityScore(score);
  const trend = getPriorityTrend(score, prevScore);
  if (trend === "up") return `${formatted} ↑`;
  if (trend === "down") return `${formatted} ↓`;
  return formatted;
};
