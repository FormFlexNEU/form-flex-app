/**
 * On-device port of backend/app/scoring/engine.py so results show instantly, even offline
 * (SRS 3.6). The backend re-scores on upload and is the source of truth.
 * scoringDefaults.json must stay identical to the backend copy (a backend test checks this).
 */
import defaults from "./scoringDefaults.json";
import type { Fault, RepEvent, ScoredRep, SessionResult } from "../types";

export type ScoringConfig = typeof defaults;

const WEIGHTS = (cfg: ScoringConfig): Record<Fault, number> => ({
  upper_arm_swing: cfg.weight_upper_arm_swing,
  incomplete_rom: cfg.weight_incomplete_rom,
  incomplete_extension: cfg.weight_incomplete_extension,
  too_fast: cfg.weight_too_fast,
  body_lean: cfg.weight_body_lean,
});

export function detectFaults(e: RepEvent, targetRomDeg: number, cfg: ScoringConfig): Fault[] {
  const faults: Fault[] = [];
  if (e.upper_arm_tilt_dev_deg > cfg.swing_tilt_max_deg) faults.push("upper_arm_swing");
  if (e.peak_elbow_deg < cfg.rom_min_pct * targetRomDeg) faults.push("incomplete_rom");
  if (e.min_elbow_deg > cfg.extension_max_deg) faults.push("incomplete_extension");
  const duration = e.t_end_ms - e.t_start_ms;
  if (duration < cfg.min_rep_duration_ms || e.forearm_peak_gyro_dps > cfg.max_forearm_gyro_dps) {
    faults.push("too_fast");
  }
  if (e.waist_tilt_dev_deg != null && e.waist_tilt_dev_deg > cfg.lean_tilt_max_deg) {
    faults.push("body_lean");
  }
  return faults;
}

export function scoreRep(e: RepEvent, targetRomDeg: number, cfg: ScoringConfig = defaults): ScoredRep {
  const faults = detectFaults(e, targetRomDeg, cfg);
  const w = WEIGHTS(cfg);
  const score = Math.max(0, 100 - faults.reduce((sum, f) => sum + w[f], 0));
  return { index: e.rep_index, faults, score, romPct: e.peak_elbow_deg / targetRomDeg };
}

export function scoreSession(
  events: RepEvent[],
  targetRomDeg: number,
  cfg: ScoringConfig = defaults,
): SessionResult {
  const reps = [...events]
    .sort((a, b) => a.rep_index - b.rep_index)
    .map((e) => scoreRep(e, targetRomDeg, cfg));
  if (reps.length === 0) return { reps, formScore: 0, avgRomPct: 0, mostCommonFault: null };

  const counts = new Map<Fault, number>();
  reps.forEach((r) => r.faults.forEach((f) => counts.set(f, (counts.get(f) ?? 0) + 1)));
  let mostCommonFault: Fault | null = null;
  counts.forEach((n, f) => {
    if (mostCommonFault === null || n > (counts.get(mostCommonFault) ?? 0)) mostCommonFault = f;
  });

  return {
    reps,
    formScore: reps.reduce((s, r) => s + r.score, 0) / reps.length,
    avgRomPct: reps.reduce((s, r) => s + r.romPct, 0) / reps.length,
    mostCommonFault,
  };
}

/** Rule-based tips, same text as backend/app/ai/tips.py RULE_TIPS (FR-A-02, FR-P-09). */
export const RULE_TIPS: Record<Fault | "none", string> = {
  upper_arm_swing: "Keep your elbow tucked by your side. Only your forearm should move.",
  incomplete_rom: "Try to bring the weight all the way up toward your shoulder each time.",
  incomplete_extension: "Let your arm straighten all the way at the bottom of each curl.",
  too_fast: "Slow down. Count to two on the way up and two on the way down.",
  body_lean: "Stand tall and keep your body still. Let your arm do the work.",
  none: "Great form. Keep moving slowly and steadily like you did today.",
};

export function ruleTip(fault: Fault | null): string {
  return RULE_TIPS[fault ?? "none"];
}

/** Headline that leads the results screen so no numbers are needed (UX-13). */
export function headline(result: SessionResult): { text: string; tone: "good" | "warn" } {
  if (result.formScore >= 85) return { text: "Great session!", tone: "good" };
  const cue: Record<Fault, string> = {
    upper_arm_swing: "watch your elbow",
    incomplete_rom: "lift a little higher",
    incomplete_extension: "straighten all the way down",
    too_fast: "slow it down",
    body_lean: "stand tall",
  };
  return {
    text: `Almost there, ${result.mostCommonFault ? cue[result.mostCommonFault] : "keep going"}`,
    tone: "warn",
  };
}
