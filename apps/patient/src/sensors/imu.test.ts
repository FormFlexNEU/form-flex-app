import * as fs from "fs";
import * as path from "path";

import reference from "./__fixtures__/p01_reference.json";
import { calibrate, CALIBRATION_SAMPLES, checkCalibration, DEFAULT_CALIBRATION, ImuSample, LiveReps, RepExtractor, Vec3 } from "./imu";

// Real recordings stay in the backend (fixtures/real/README.md: personal data); read them in place.
const REAL = path.join(__dirname, "../../../../backend/fixtures/real");

function loadCsv(file: string): ImuSample[] {
  const [header, ...lines] = fs.readFileSync(path.join(REAL, file), "utf8").trim().split("\n");
  const cols = header.split(",");
  return lines.map((line) => {
    const v = line.split(",");
    const n = (name: string) => Number(v[cols.indexOf(name)]);
    const v3 = (p: string, k: string): Vec3 => [n(`${p}_${k}x`), n(`${p}_${k}y`), n(`${p}_${k}z`)];
    return {
      t: n("t_s"),
      foreAcc: v3("fore", "a"),
      upperAcc: v3("bicep", "a"),
      waistAcc: v3("waist", "a"),
      foreGyro: v3("fore", "g"),
      upperGyro: v3("bicep", "g"),
      waistGyro: v3("waist", "g"),
    };
  });
}

const baseline = loadCsv("P01_baseline.csv");
const session = loadCsv("P01_good_form.csv");

test("calibration matches the Python reference", () => {
  const cal = calibrate(baseline);
  expect(cal.elbowOffsetDeg).toBeCloseTo(reference.calibration.elbowOffsetDeg, 6);
  expect(cal.upperArmRestTiltDeg).toBeCloseTo(reference.calibration.upperArmRestTiltDeg, 6);
  expect(cal.waistRestTiltDeg!).toBeCloseTo(reference.calibration.waistRestTiltDeg, 6);
});

test("rep extraction matches the Python reference rep for rep", () => {
  const ex = new RepExtractor(calibrate(baseline), 0.01, session[0].t);
  const events = session.map((s) => ex.push(s)).filter((e) => e !== null);
  expect(events).toHaveLength(reference.events.length);
  events.forEach((e, i) => {
    const want = reference.events[i];
    expect(e!.rep_index).toBe(want.rep_index);
    expect(Math.abs(e!.t_start_ms - want.t_start_ms)).toBeLessThanOrEqual(1);
    expect(Math.abs(e!.t_end_ms - want.t_end_ms)).toBeLessThanOrEqual(1);
    for (const k of [
      "peak_elbow_deg",
      "min_elbow_deg",
      "upper_arm_tilt_dev_deg",
      "waist_tilt_dev_deg",
      "forearm_peak_gyro_dps",
      "upper_arm_peak_gyro_dps",
    ] as const) {
      expect(Math.abs((e![k] as number) - (want[k] as number))).toBeLessThanOrEqual(0.11);
    }
    expect(e!.packets_dropped).toBe(want.packets_dropped);
  });
});

test("live: calibrates from 3 s of standing still, then counts all 10 reps", () => {
  const live = new LiveReps();
  const still = baseline.slice(1000, 1000 + CALIBRATION_SAMPLES);
  const t0 = still[still.length - 1].t + 0.01 - session[0].t;
  const reps = [...still, ...session.map((s) => ({ ...s, t: s.t + t0 }))]
    .map((s) => live.push(s))
    .filter((e) => e !== null);
  expect(live.calibrationError).toBeNull();
  expect(reps).toHaveLength(10);
  reps.forEach((e, i) => expect(Math.abs(e!.peak_elbow_deg - reference.events[i].peak_elbow_deg)).toBeLessThan(2));
});

describe("calibration check", () => {
  const window = (s: ImuSample[], start: number) => s.slice(start, start + CALIBRATION_SAMPLES);

  test("standing still passes", () => {
    for (let start = 100; start + CALIBRATION_SAMPLES < baseline.length; start += 1000) {
      const w = window(baseline, start);
      expect(checkCalibration(w, calibrate(w))).toBeNull();
    }
  });

  test("a brief twitch still passes", () => {
    const w = window(baseline, 1000).map((s) => ({ ...s }));
    w[150] = { ...w[150], upperGyro: [0, 0, 60] };
    expect(checkCalibration(w, calibrate(w))).toBeNull();
  });

  test("curling fails", () => {
    const starts = [];
    for (let start = 0; start + CALIBRATION_SAMPLES < session.length; start += 100) {
      const ay = window(session, start).map((s) => s.foreAcc[1]);
      if (Math.max(...ay) - Math.min(...ay) > 0.5) starts.push(start);
    }
    expect(starts.length).toBeGreaterThan(0);
    for (const start of starts) {
      const w = window(session, start);
      expect(checkCalibration(w, calibrate(w))).toMatch(/moved/);
    }
  });

  test("a board lying flat fails", () => {
    const w = window(baseline, 1000).map((s) => ({ ...s, upperAcc: [0, 0, 1] as Vec3 }));
    expect(checkCalibration(w, calibrate(w))).toMatch(/upper arm isn't hanging/);
  });
});

test("skipping calibration counts reps with the default rest angles", () => {
  const live = new LiveReps();
  live.useCalibration(DEFAULT_CALIBRATION);
  const reps = session.map((s) => live.push(s)).filter((e) => e !== null);
  expect(live.calibrated).toBe(true);
  expect(reps).toHaveLength(reference.events.length);
});
