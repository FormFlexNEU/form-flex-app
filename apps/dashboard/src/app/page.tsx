"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { AttentionBadges, TrendBadge } from "@/components/Badges";
import { useFetch } from "@/lib/api";
import { fault, pct, relativeDay, score } from "@/lib/format";
import type { Roster, RosterRow } from "@/lib/types";

type SortKey = "attention" | "name" | "adherence" | "score" | "last";

const sorters: Record<SortKey, (a: RosterRow, b: RosterRow) => number> = {
  attention: (a, b) =>
    b.attention_reasons.length - a.attention_reasons.length || a.adherence_7d - b.adherence_7d,
  name: (a, b) => a.name.localeCompare(b.name),
  adherence: (a, b) => a.adherence_7d - b.adherence_7d,
  score: (a, b) => (a.form_score ?? -1) - (b.form_score ?? -1),
  last: (a, b) => (a.last_session_at ?? "").localeCompare(b.last_session_at ?? ""),
};

/** Roster: header, summary cards, triage-first table (FR-T-02..06, UX-12). */
export default function RosterPage() {
  const { data, error, loading } = useFetch<Roster>("/pt/roster", 5000);
  const [sort, setSort] = useState<SortKey>("attention");
  const [faultFilter, setFaultFilter] = useState("all");
  const [onlyFlagged, setOnlyFlagged] = useState(false);

  const rows = useMemo(() => {
    if (!data) return [];
    return data.rows
      .filter((r) => !onlyFlagged || r.attention_reasons.length > 0)
      .filter((r) => faultFilter === "all" || r.most_common_fault === faultFilter)
      .sort(sorters[sort]);
  }, [data, sort, faultFilter, onlyFlagged]);

  if (loading && !data) return <p className="muted">Loading patients…</p>;
  if (error) return <p className="error">Couldn&apos;t load your patients. {error.message}</p>;
  if (!data) return null;

  const th = (key: SortKey, label: string) => (
    <th aria-sort={sort === key ? "ascending" : "none"}>
      <button onClick={() => setSort(key)}>{label}{sort === key ? " ▾" : ""}</button>
    </th>
  );

  return (
    <>
      <div>
        <h1>{data.pt_name ?? "Your patients"}</h1>
        <p className="muted">{data.caseload_size} active patients</p>
      </div>

      <section className="cards" aria-label="Caseload summary">
        <div className="card">
          <span className="muted small">Average adherence (7 days)</span>
          <span className="metric">{pct(data.avg_adherence)}</span>
        </div>
        <div className="card">
          <span className="muted small">Most common fault</span>
          <span className="metric" style={{ fontSize: 24 }}>{fault(data.most_common_fault)}</span>
        </div>
        <div className="card">
          <span className="muted small">Need attention</span>
          <span className="metric">{data.needs_attention_count}</span>
        </div>
      </section>

      <div className="toolbar">
        <label>
          <input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} />{" "}
          Only patients needing attention
        </label>
        <label>
          Fault{" "}
          <select value={faultFilter} onChange={(e) => setFaultFilter(e.target.value)}>
            <option value="all">All</option>
            <option value="upper_arm_swing">{fault("upper_arm_swing")}</option>
            <option value="incomplete_rom">{fault("incomplete_rom")}</option>
            <option value="incomplete_extension">{fault("incomplete_extension")}</option>
            <option value="too_fast">{fault("too_fast")}</option>
            <option value="body_lean">{fault("body_lean")}</option>
          </select>
        </label>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {th("name", "Patient")}
              {th("attention", "Status")}
              {th("adherence", "Adherence")}
              {th("score", "Form score")}
              <th>Trend</th>
              <th>Common fault</th>
              {th("last", "Last session")}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.patient_id} className={r.attention_reasons.length ? "flagged" : ""}>
                <td><Link href={`/patients/${r.patient_id}`}>{r.name}</Link></td>
                <td><AttentionBadges labels={r.attention_labels} /></td>
                <td>{pct(r.adherence_7d)}</td>
                <td>{score(r.form_score)}</td>
                <td><TrendBadge trend={r.trend} /></td>
                <td>{fault(r.most_common_fault)}</td>
                <td>{relativeDay(r.last_session_at)}</td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr><td colSpan={7} className="muted">No patients match these filters.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
