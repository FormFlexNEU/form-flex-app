import { headline, ruleTip, scoreRep, scoreSession } from "./score";
import type { RepEvent } from "../types";

// Same fixtures as backend/tests/test_scoring.py so the two engines stay in step.
const rep = (i: number, over: Partial<RepEvent> = {}): RepEvent => ({
  rep_index: i,
  t_start_ms: i * 4200,
  t_end_ms: i * 4200 + 4000,
  peak_elbow_deg: 133,
  min_elbow_deg: 2,
  upper_arm_tilt_dev_deg: 9,
  waist_tilt_dev_deg: 4,
  forearm_peak_gyro_dps: 130,
  upper_arm_peak_gyro_dps: 50,
  packets_dropped: 0,
  ...over,
});

test("clean rep scores 100", () => {
  expect(scoreRep(rep(0), 130)).toMatchObject({ faults: [], score: 100 });
});

test.each([
  [{ upper_arm_tilt_dev_deg: 28 }, "upper_arm_swing"],
  [{ peak_elbow_deg: 90 }, "incomplete_rom"],
  [{ min_elbow_deg: 40 }, "incomplete_extension"],
  [{ t_end_ms: 800 }, "too_fast"],
  [{ forearm_peak_gyro_dps: 320 }, "too_fast"],
  [{ waist_tilt_dev_deg: 22 }, "body_lean"],
] as const)("detects %o", (over, fault) => {
  expect(scoreRep(rep(0, over), 130).faults).toEqual([fault]);
});

test("no waist sensor means no lean check", () => {
  expect(scoreRep(rep(0, { waist_tilt_dev_deg: null }), 130).faults).toEqual([]);
});

test("session aggregates and picks most common fault", () => {
  const s = scoreSession([rep(0), rep(1, { upper_arm_tilt_dev_deg: 30 }), rep(2)], 130);
  expect(s.formScore).toBeCloseTo((100 + 70 + 100) / 3);
  expect(s.mostCommonFault).toBe("upper_arm_swing");
  expect(ruleTip(s.mostCommonFault)).toMatch(/elbow/);
  expect(headline(s).tone).toBe("good");
});
