/** Calibrated per-rep features from the hub. Mirrors backend `RepEvent` (app/schemas.py). */
export type RepEvent = {
  rep_index: number;
  t_start_ms: number;
  t_end_ms: number;
  peak_elbow_deg: number;
  min_elbow_deg: number;
  upper_arm_tilt_dev_deg: number;
  waist_tilt_dev_deg: number | null; // null when there is no waist sensor
  forearm_peak_gyro_dps: number;
  upper_arm_peak_gyro_dps: number;
  packets_dropped: number;
  seq?: number;
};

export type Fault =
  | "upper_arm_swing"
  | "incomplete_rom"
  | "incomplete_extension"
  | "too_fast"
  | "body_lean";

export type ScoredRep = {
  index: number;
  faults: Fault[];
  score: number;
  romPct: number;
};

export type SessionResult = {
  reps: ScoredRep[];
  formScore: number;
  avgRomPct: number;
  mostCommonFault: Fault | null;
};

export type SyncState = "pending" | "synced" | "failed";

/** A session as stored on the phone. Contains no direct identifiers (SEC-10). */
export type LocalSession = {
  id: string; // client-generated UUID (FR-B-12)
  startedAt: string;
  deviceId: string | null;
  source: "mock" | "live";
  repsPrescribed: number;
  events: RepEvent[];
  result: SessionResult;
  tip: { text: string; source: "rule" | "ai" };
  syncState: SyncState;
  attempts: number;
};

export type Prescription = {
  exercise: "bicep_curl";
  limb: "left" | "right";
  sessions_per_week: number;
  reps_per_set: number;
  target_rom_deg: number;
};

export type Me = {
  user_id: string;
  role: "patient" | "pt" | "admin";
  display_name: string | null;
  patient_id: string | null;
  prescription: Prescription | null;
  program_week: number | null;
};
