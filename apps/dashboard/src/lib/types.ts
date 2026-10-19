// Hand-written for the skeleton. Replace with `npm run gen:types` output (OpenAPI) once the
// API settles (SRS 4.5).

export type Trend = "improving" | "steady" | "declining";

export type RosterRow = {
  patient_id: string;
  name: string;
  adherence_7d: number;
  form_score: number | null;
  most_common_fault: string | null;
  last_session_at: string | null;
  trend: Trend;
  attention_reasons: string[];
  attention_labels: string[];
};

export type Roster = {
  pt_name: string | null;
  caseload_size: number;
  avg_adherence: number;
  most_common_fault: string | null;
  needs_attention_count: number;
  rows: RosterRow[];
};

export type PatientSummary = {
  patient_id: string;
  sessions_total: number;
  adherence_7d: number;
  adherence_28d: number;
  trend: Trend;
  trend_pct: number;
  avg_score_recent: number | null;
  avg_rom_pct_recent: number | null;
  most_common_fault: string | null;
  last_session_at: string | null;
  attention_reasons: string[];
};

export type SessionSummary = {
  id: string;
  started_at: string;
  reps_completed: number;
  reps_prescribed: number;
  form_score: number;
  avg_rom_pct: number;
  source: "mock" | "replay" | "live";
};

export type Rep = {
  index: number;
  duration_ms: number;
  peak_elbow_deg: number;
  min_elbow_deg: number;
  rom_pct: number;
  upper_arm_tilt_dev_deg: number;
  waist_tilt_dev_deg: number | null;
  faults: string[];
  score: number;
};

export type SessionDetail = SessionSummary & {
  duration_s: number;
  packets_dropped: number;
  reps: Rep[];
  tip: { text: string; source: "rule" | "ai" } | null;
};

export type Prescription = {
  exercise: "bicep_curl";
  limb: "left" | "right";
  sessions_per_week: number;
  reps_per_set: number;
  target_rom_deg: number;
};

export type Note = { id: number; note: string; created_at: string };

export type WeeklySummary = { patient_id: string; text: string; source: "rule" | "ai" };
