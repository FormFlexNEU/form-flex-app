/** Tiny dependency-free line chart. Replace with a charting library if views grow. */
export function Sparkline({
  values,
  min = 0,
  max = 100,
  label,
  width = 480,
  height = 120,
}: {
  values: number[];
  min?: number;
  max?: number;
  label: string;
  width?: number;
  height?: number;
}) {
  if (values.length < 2) return <p className="muted small">Not enough sessions yet.</p>;
  const pad = 8;
  const x = (i: number) => pad + (i / (values.length - 1)) * (width - 2 * pad);
  const y = (v: number) => height - pad - ((v - min) / (max - min)) * (height - 2 * pad);
  const d = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" role="img" aria-label={label}>
      <line x1={pad} x2={width - pad} y1={y(min)} y2={y(min)} stroke="var(--c-border)" />
      <path d={d} fill="none" stroke="var(--c-primary)" strokeWidth={2.5} strokeLinejoin="round" />
      {values.map((v, i) => (
        <circle key={i} cx={x(i)} cy={y(v)} r={3} fill="var(--c-primary)" />
      ))}
    </svg>
  );
}
