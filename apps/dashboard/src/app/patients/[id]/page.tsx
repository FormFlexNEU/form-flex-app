"use client";

import { use, useState } from "react";

import { TrendBadge } from "@/components/Badges";
import { Sparkline } from "@/components/Sparkline";
import { useApi, useFetch } from "@/lib/api";
import { fault, pct, relativeDay, score, shortDate } from "@/lib/format";
import type {
  Note,
  PatientSummary,
  SessionDetail,
  SessionSummary,
  WeeklySummary,
} from "@/lib/types";

/** Patient detail (FR-T-07, FR-T-10, FR-T-11). */
export default function PatientPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ session?: string }>;
}) {
  const { id } = use(params);
  const { session: linkedSession } = use(searchParams); // ?session=<id> opens that session
  const api = useApi();
  const summary = useFetch<PatientSummary>(`/patients/${id}/summary`, 5000);
  const sessions = useFetch<SessionSummary[]>(`/patients/${id}/sessions?limit=60`, 5000);
  const notes = useFetch<Note[]>(`/pt/patients/${id}/notes`);
  const [selected, setSelected] = useState<string | null>(linkedSession ?? null);
  const detail = useFetch<SessionDetail>(selected ? `/sessions/${selected}` : null, 5000);
  const [weekly, setWeekly] = useState<WeeklySummary | null>(null);
  const [note, setNote] = useState("");

  if (summary.error) return <p className="error">Patient not found or not on your roster.</p>;
  const s = summary.data;
  const chron = [...(sessions.data ?? [])].reverse();

  return (
    <>
      <h1>Patient detail</h1>
      {s && (
        <section className="cards">
          <div className="card"><span className="muted small">Adherence 7d / 28d</span>
            <span className="metric">{pct(s.adherence_7d)}</span>
            <span className="muted small">{pct(s.adherence_28d)} over 28 days</span></div>
          <div className="card"><span className="muted small">Recent form score</span>
            <span className="metric">{score(s.avg_score_recent)}</span><TrendBadge trend={s.trend} /></div>
          <div className="card"><span className="muted small">Range of motion</span>
            <span className="metric">{pct(s.avg_rom_pct_recent)}</span></div>
          <div className="card"><span className="muted small">Most common fault</span>
            <span className="metric" style={{ fontSize: 22 }}>{fault(s.most_common_fault)}</span>
            <span className="muted small">Last session: {relativeDay(s.last_session_at)}</span></div>
        </section>
      )}

      <div className="grid-2">
        <div className="card">
          <h2>Form score over time</h2>
          <Sparkline values={chron.map((x) => x.form_score)} label="Form score per session" />
        </div>
        <div className="card">
          <h2>Range of motion over time</h2>
          <Sparkline values={chron.map((x) => x.avg_rom_pct * 100)} max={110} label="Average range of motion per session" />
        </div>
      </div>

      <div className="card">
        <div className="toolbar" style={{ justifyContent: "space-between" }}>
          <h2>Weekly summary</h2>
          <button
            onClick={async () => setWeekly(await api<WeeklySummary>(`/patients/${id}/weekly-summary`))}
          >
            Generate
          </button>
        </div>
        {weekly ? (
          <>
            <p>{weekly.text}</p>
            <span className="muted small">
              {weekly.source === "ai" ? "AI-generated from de-identified metrics. Review before acting." : "Rule-based summary."}
            </span>
          </>
        ) : (
          <p className="muted small">Summarizes the last 7 days of sessions.</p>
        )}
      </div>

      <div className="split">
        <div className="table-wrap scroll-y">
          <table className="compact">
            <thead><tr><th>Date</th><th>Reps</th><th>Score</th><th>ROM</th></tr></thead>
            <tbody>
              {(sessions.data ?? []).map((x) => (
                <tr key={x.id} onClick={() => setSelected(x.id)} style={{ cursor: "pointer" }}
                    aria-selected={selected === x.id}>
                  <td><button className="small" onClick={() => setSelected(x.id)}>{shortDate(x.started_at)}</button></td>
                  <td>{x.reps_completed}/{x.reps_prescribed}</td>
                  <td>{score(x.form_score)}</td>
                  <td>{pct(x.avg_rom_pct)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <h2>Rep breakdown</h2>
          {!selected && <p className="muted">Select a session to see each rep.</p>}
          {detail.data && (
            <>
              <p className="muted small">
                {shortDate(detail.data.started_at)} · {detail.data.duration_s.toFixed(0)}s
                {detail.data.packets_dropped > 0 && ` · ${detail.data.packets_dropped} packets dropped`}
              </p>
              <div className="table-scroll">
              <table className="compact">
                <thead><tr><th>Rep</th><th>Result</th><th title="Lowest to highest elbow angle">Elbow</th><th title="Largest upper-arm movement from rest">Upper arm</th><th title="Largest waist movement from rest">Body</th><th>Time</th></tr></thead>
                <tbody>
                  {detail.data.reps.map((r) => (
                    <tr key={r.index}>
                      <td>{r.index + 1}</td>
                      <td>
                        {r.faults.length === 0
                          ? <span className="badge good">✓ Clean</span>
                          : <span className="badges">{r.faults.map((f) => <span key={f} className="badge bad">{fault(f)}</span>)}</span>}
                      </td>
                      <td>{r.min_elbow_deg.toFixed(0)}–{r.peak_elbow_deg.toFixed(0)}°</td>
                      <td>{r.upper_arm_tilt_dev_deg.toFixed(0)}°</td>
                      <td>{r.waist_tilt_dev_deg == null ? "—" : `${r.waist_tilt_dev_deg.toFixed(0)}°`}</td>
                      <td>{(r.duration_ms / 1000).toFixed(1)}s</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
              {detail.data.tip && <p><strong>Tip shown to patient:</strong> {detail.data.tip.text}</p>}
            </>
          )}
        </div>
      </div>

      <div className="card">
        <h2>Notes</h2>
        <form
          className="form"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!note.trim()) return;
            await api(`/pt/patients/${id}/notes`, { method: "POST", body: JSON.stringify({ note }) });
            setNote("");
            void notes.reload();
          }}
        >
          <label>
            Add a note (not shared with AI)
            <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <button className="primary" type="submit">Save note</button>
        </form>
        {(notes.data ?? []).map((n) => (
          <p key={n.id}><span className="muted small">{shortDate(n.created_at)}</span> {n.note}</p>
        ))}
      </div>
    </>
  );
}
