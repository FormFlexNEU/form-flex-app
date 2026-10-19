import { faultCopy } from "@formflex/design-tokens";

export const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);
export const score = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x)}`);
export const fault = (f: string | null | undefined) => (f ? (faultCopy[f]?.short ?? f) : "None");

export function relativeDay(iso: string | null): string {
  if (!iso) return "Never";
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  return `${days} days ago`;
}

export const shortDate = (iso: string) =>
  new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
