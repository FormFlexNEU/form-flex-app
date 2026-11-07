/**
 * Raw IMU rows -> calibration -> rep events, on the phone.
 *
 * A port of backend/app/datasource/imu_csv.py (the reference implementation) and the bridge's
 * calibration check (backend/app/live/bridge.py). Keep the three in step: imu.test.ts replays
 * the same recordings and checks the reps match the Python output.
 *
 *   tilt  = angle between the sensor's y-axis and gravity = acos(-ay / |a|)  (0 = hanging down)
 *   elbow = |forearm tilt - upper-arm tilt| - rest offset
 */
import type { RepEvent } from "../types";

export type Vec3 = [number, number, number];

/** One aligned instant from the three boards (accel in g, gyro in deg/s). */
export type ImuSample = {
  t: number; // seconds
  foreAcc: Vec3;
  upperAcc: Vec3;
  waistAcc: Vec3 | null;
  foreGyro: Vec3;
  upperGyro: Vec3;
  waistGyro: Vec3 | null;
};

export type Calibration = {
  elbowOffsetDeg: number;
  upperArmRestTiltDeg: number;
  waistRestTiltDeg: number | null;
};

export const CALIBRATION_SAMPLES = 300; // 3 s at 100 Hz

/**
 * Used when calibration is skipped (dev mode): P01's full-baseline medians, the same constants
 * FIRMWARE_REP_FEATURES.md 6.1 gives the firmware. Close enough to count reps if the straps sit
 * about like P01's; angles will be off by however much this wearer's rest pose differs.
 */
export const DEFAULT_CALIBRATION: Calibration = {
  elbowOffsetDeg: 13.556158551574216,
  upperArmRestTiltDeg: 8.839737430152317,
  waistRestTiltDeg: 8.611636241574653,
};

// Calibration check (FIRMWARE_REP_FEATURES.md 4.1). Judged on 95% of the samples, not the single
// worst one: someone standing still still twitches and breathes.
const STILL_GYRO_P95_DPS = 30;
const STILL_MAX_TILT_SPREAD = 6;
const MAX_UPPER_REST_TILT = 30;
const MAX_ELBOW_REST = 35;

// Rep detection (imu_csv.py)
const REP_START_DEG = 55; // smoothed elbow must rise above this for a rep to begin
const REP_END_DEG = 25; // ...and fall below this before the rep can end
const SMOOTH_SAMPLES = 9; // causal moving average, 90 ms at 100 Hz
const START_SLACK_DEG = 2; // rep starts at the last sample within this of the lowest point

export function tiltDeg([ax, ay, az]: Vec3): number {
  const norm = Math.sqrt(ax * ax + ay * ay + az * az);
  return (Math.acos(Math.max(-1, Math.min(1, -ay / norm))) * 180) / Math.PI;
}

const norm3 = ([x, y, z]: Vec3) => Math.sqrt(x * x + y * y + z * z);

const median = (xs: number[]) => percentile(xs, 50);

/** numpy.percentile (linear interpolation). */
function percentile(xs: number[], p: number): number {
  const s = [...xs].sort((a, b) => a - b);
  const pos = ((s.length - 1) * p) / 100;
  const lo = Math.floor(pos);
  const hi = Math.min(lo + 1, s.length - 1);
  return s[lo] + (s[hi] - s[lo]) * (pos - lo);
}

/** Rest pose from a still window: medians, so a brief twitch doesn't move them. */
export function calibrate(window: ImuSample[]): Calibration {
  const hasWaist = window.every((s) => s.waistAcc);
  return {
    elbowOffsetDeg: median(window.map((s) => Math.abs(tiltDeg(s.foreAcc) - tiltDeg(s.upperAcc)))),
    upperArmRestTiltDeg: median(window.map((s) => tiltDeg(s.upperAcc))),
    waistRestTiltDeg: hasWaist ? median(window.map((s) => tiltDeg(s.waistAcc!))) : null,
  };
}

/** Why the window wasn't a still, arm-hanging pose, or null if it was. */
export function checkCalibration(window: ImuSample[], cal: Calibration): string | null {
  const sensors: [string, (s: ImuSample) => Vec3 | null, (s: ImuSample) => Vec3 | null][] = [
    ["forearm", (s) => s.foreAcc, (s) => s.foreGyro],
    ["upper arm", (s) => s.upperAcc, (s) => s.upperGyro],
    ["waist", (s) => s.waistAcc, (s) => s.waistGyro],
  ];
  for (const [name, acc, gyro] of sensors) {
    if (!window.every((s) => acc(s) && gyro(s))) continue;
    const g95 = percentile(window.map((s) => norm3(gyro(s)!)), 95);
    if (g95 > STILL_GYRO_P95_DPS) return `${name} moved (turning at ${g95.toFixed(0)}°/s)`;
    const tilts = window.map((s) => tiltDeg(acc(s)!));
    const spread = percentile(tilts, 95) - percentile(tilts, 5);
    if (spread > STILL_MAX_TILT_SPREAD) return `${name} moved (tilted ${spread.toFixed(0)}°)`;
  }
  if (cal.upperArmRestTiltDeg > MAX_UPPER_REST_TILT) {
    return `upper arm isn't hanging straight (${cal.upperArmRestTiltDeg.toFixed(0)}° from vertical)`;
  }
  if (cal.elbowOffsetDeg > MAX_ELBOW_REST) {
    return `elbow reads ${cal.elbowOffsetDeg.toFixed(0)}° at rest; check the forearm strap`;
  }
  return null;
}

type Features = [elbow: number, upper: number, waist: number | null, fg: number, ug: number];

/** Running per-rep features. Reset at each new candidate start. */
class RepAccumulator {
  tStart = 0;
  peakElbow = 0;
  minElbow = 0;
  upperDev = 0;
  waistDev: number | null = null;
  foreGyro = 0;
  upperGyro = 0;
  dropped = 0;

  reset(t: number, [elbow, upper, waist, fg, ug]: Features) {
    this.tStart = t;
    this.peakElbow = this.minElbow = elbow;
    this.upperDev = upper;
    this.waistDev = waist;
    this.foreGyro = fg;
    this.upperGyro = ug;
    this.dropped = 0;
  }

  add([elbow, upper, waist, fg, ug]: Features, dropped: number) {
    this.peakElbow = Math.max(this.peakElbow, elbow);
    this.minElbow = Math.min(this.minElbow, elbow);
    this.upperDev = Math.max(this.upperDev, upper);
    if (waist !== null) this.waistDev = this.waistDev === null ? waist : Math.max(this.waistDev, waist);
    this.foreGyro = Math.max(this.foreGyro, fg);
    this.upperGyro = Math.max(this.upperGyro, ug);
    this.dropped += dropped;
  }
}

const round1 = (x: number) => Math.round(x * 10) / 10;

/**
 * Feed one sample at a time; returns a RepEvent when a rep completes. Uses only past samples,
 * so running it live gives the same reps as running it over the saved recording.
 *
 *   IDLE    track the lowest smoothed angle since the last rep; every sample within
 *           START_SLACK_DEG of it is the new candidate start. Above REP_START_DEG -> RISING.
 *   RISING  accumulate. Below REP_END_DEG -> FALLING.
 *   FALLING accumulate while the angle keeps falling. The first sample that isn't lower ends the
 *           rep at the previous one (the bottom of the curl).
 */
export class RepExtractor {
  private window: number[] = [];
  private state: "IDLE" | "RISING" | "FALLING" = "IDLE";
  private acc = new RepAccumulator();
  private idleMin = Infinity;
  private prevSmoothed: number | null = null;
  private prevT: number | null = null;
  private prevFeatures: Features | null = null;
  private repIndex = 0;

  constructor(
    private cal: Calibration,
    private period = 0.01,
    private setStart = 0,
  ) {}

  push(s: ImuSample): RepEvent | null {
    const foreTilt = tiltDeg(s.foreAcc);
    const upperTilt = tiltDeg(s.upperAcc);
    const elbow = Math.max(0, Math.abs(foreTilt - upperTilt) - this.cal.elbowOffsetDeg);
    const upper = Math.abs(upperTilt - this.cal.upperArmRestTiltDeg);
    const waist =
      s.waistAcc && this.cal.waistRestTiltDeg !== null
        ? Math.abs(tiltDeg(s.waistAcc) - this.cal.waistRestTiltDeg)
        : null;
    const f: Features = [elbow, upper, waist, norm3(s.foreGyro), norm3(s.upperGyro)];

    let dropped = 0;
    if (this.prevT !== null) {
      const gap = s.t - this.prevT;
      if (gap > 1.5 * this.period) dropped = Math.round(gap / this.period) - 1;
    }

    this.window.push(elbow);
    if (this.window.length > SMOOTH_SAMPLES) this.window.shift();
    const smoothed = this.window.reduce((a, b) => a + b, 0) / this.window.length;

    let event: RepEvent | null = null;
    if (this.state === "IDLE") {
      this.idleMin = Math.min(this.idleMin, smoothed);
      if (smoothed <= this.idleMin + START_SLACK_DEG) this.acc.reset(s.t, f);
      else this.acc.add(f, dropped);
      if (smoothed > REP_START_DEG) this.state = "RISING";
    } else if (this.state === "RISING") {
      this.acc.add(f, dropped);
      if (smoothed < REP_END_DEG) this.state = "FALLING";
    } else if (this.prevSmoothed !== null && smoothed < this.prevSmoothed) {
      this.acc.add(f, dropped);
    } else {
      // Previous sample was the bottom: emit, then start looking for the next rep there.
      event = this.emit(this.prevT!);
      this.state = "IDLE";
      this.idleMin = this.prevSmoothed!;
      this.acc.reset(this.prevT!, this.prevFeatures!);
      this.idleMin = Math.min(this.idleMin, smoothed);
      if (smoothed <= this.idleMin + START_SLACK_DEG) this.acc.reset(s.t, f);
      else this.acc.add(f, dropped);
    }

    this.prevSmoothed = smoothed;
    this.prevT = s.t;
    this.prevFeatures = f;
    return event;
  }

  private emit(tEnd: number): RepEvent {
    const a = this.acc;
    const ev: RepEvent = {
      rep_index: this.repIndex,
      t_start_ms: Math.round((a.tStart - this.setStart) * 1000),
      t_end_ms: Math.round((tEnd - this.setStart) * 1000),
      peak_elbow_deg: round1(a.peakElbow),
      min_elbow_deg: round1(a.minElbow),
      upper_arm_tilt_dev_deg: round1(a.upperDev),
      waist_tilt_dev_deg: a.waistDev === null ? null : round1(a.waistDev),
      forearm_peak_gyro_dps: round1(a.foreGyro),
      upper_arm_peak_gyro_dps: round1(a.upperGyro),
      packets_dropped: a.dropped,
      seq: this.repIndex,
    };
    this.repIndex++;
    return ev;
  }
}

/**
 * Live analysis of a stream of samples: calibrates from the first still 3 s (retrying until it
 * passes), then counts reps. Raw data keeps flowing whether or not calibration has passed.
 */
export class LiveReps {
  calibration: Calibration | null = null;
  calibrationError: string | null = null;
  private calWindow: ImuSample[] = [];
  private extractor: RepExtractor | null = null;
  private lastT = 0;

  constructor(calibration: Calibration | null = null) {
    this.calibration = calibration;
  }

  get calibrated() {
    return this.calibration !== null;
  }

  /** Throw away the calibration and take a new one from the next still 3 s. */
  recalibrate() {
    this.calibration = null;
    this.calibrationError = null;
    this.calWindow = [];
    this.extractor = null;
  }

  /** Use this calibration instead of measuring one (dev mode: skip calibration). */
  useCalibration(cal: Calibration) {
    this.calibration = cal;
    this.calibrationError = null;
    this.calWindow = [];
    this.startSet();
  }

  /** Start counting reps from rep 1 (times relative to now). */
  startSet() {
    this.extractor = this.calibration ? new RepExtractor(this.calibration, 0.01, this.lastT) : null;
  }

  push(s: ImuSample): RepEvent | null {
    this.lastT = s.t;
    if (!this.calibration) {
      this.calWindow.push(s);
      if (this.calWindow.length < CALIBRATION_SAMPLES) return null;
      const cal = calibrate(this.calWindow);
      this.calibrationError = checkCalibration(this.calWindow, cal);
      this.calWindow = [];
      if (this.calibrationError) return null;
      this.calibration = cal;
      this.startSet();
      return null;
    }
    return this.extractor?.push(s) ?? null;
  }
}
