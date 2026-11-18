import type { Trend } from "@/lib/types";

/** Always text + color, never color alone (UX-04, R-14). */
export function AttentionBadges({ labels }: { labels: string[] }) {
  if (labels.length === 0) return <span className="badge good">✓ On track</span>;
  return (
    <span className="badges">
      {labels.map((l) => (
        <span key={l} className="badge bad">{l}</span>
      ))}
    </span>
  );
}

export function TrendBadge({ trend }: { trend: Trend }) {
  const map = {
    improving: ["good", "↑ Improving"],
    steady: ["neutral", "→ Steady"],
    declining: ["warn", "↓ Declining"],
  } as const;
  const [tone, label] = map[trend];
  return <span className={`badge ${tone}`}>{label}</span>;
}
