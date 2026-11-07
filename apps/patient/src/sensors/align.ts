/**
 * Three boards' sample streams -> one row every 10 ms on a common clock.
 *
 * Clock sync (as in backend/app/live/ble.py): each board stamps its samples with its own clock;
 * arrival time - board time = clock offset + Bluetooth delay, and the delay is never negative,
 * so the smallest value over the last SYNC_WINDOW_S is the offset.
 *
 * Rows come from the clock, not from any one board: one row per 10 ms tick, and each board's
 * value at that tick is interpolated from its own samples. Each board sends 100 samples/s but
 * some get lost on the way, so:
 *   - a gap of up to MAX_BRIDGE_US (about 4 missing samples) is bridged with a straight line;
 *     a curl takes seconds, so 50 ms of straight line is accurate
 *   - anything longer leaves that board blank (null) in those rows, and only that board: one
 *     struggling board doesn't drag the others' data down with it
 *   - a board that has stopped sending is waited for at most MAX_WAIT_US, then left blank
 */
import type { ImuSample, Vec3 } from "./imu";

export const PARTS = ["fore", "bicep", "waist"] as const;
export type Part = (typeof PARTS)[number];
type Vals = number[]; // ax, ay, az (g), gx, gy, gz (deg/s)

export const TICK_US = 10_000; // 100 rows per second
const SYNC_WINDOW_S = 40; // a board's quickest-sample delay cycles every ~20 s
const WARMUP_S = 3;
const MAX_BRIDGE_US = 50_000; // bridge gaps up to this between two samples (4 missing)
const MAX_WAIT_US = 500_000; // how long a row waits for a lagging board before leaving it blank
const START_WAIT_US = 5_000_000; // rows start when all boards are synced, or this long after the first

export const FIELDS = ["ax", "ay", "az", "gx", "gy", "gz"];
/** Same columns as imu_logger_timesync.py and the bridge's --save. Blank cells = no data. */
export const CSV_HEADER = [
  "label",
  "t_s",
  ...PARTS.flatMap((p) => FIELDS.map((f) => `${p}_${f}`)),
  "fore_tilt",
  "bicep_tilt",
  "waist_tilt",
  "elbow_deg",
];

/** One 10 ms tick. A board is null when it had no data for that moment. */
export type Row = { t: number; fore: Vals | null; bicep: Vals | null; waist: Vals | null };

type Value = ["ok", Vals] | ["wait" | "blank", null];

class BoardClock {
  offset: number | null = null; // phone_us = board_us + offset
  jitterMs: number | null = null; // typical delay of each second's quickest sample over the floor
  samples: [number, Vals][] = [];
  private floor: [number, number][] = []; // (board second, smallest arrival - board us that second)
  private lastUs = -1;

  /** Returns true if the board rebooted (its clock jumped back), which restarts its sync. */
  add(boardUs: number, vals: Vals, tRecvUs: number): boolean {
    let rebooted = false;
    if (boardUs < this.lastUs - 1e6) {
      this.floor = [];
      this.samples = [];
      this.offset = null;
      rebooted = true;
    }
    this.lastUs = boardUs;
    this.samples.push([boardUs, vals]);
    this.track(boardUs, tRecvUs - boardUs);
    return rebooted;
  }

  private track(boardUs: number, d: number) {
    const sec = Math.floor(boardUs / 1e6);
    const last = this.floor[this.floor.length - 1];
    if (last && last[0] === sec) {
      if (d < last[1]) last[1] = d;
      return;
    }
    // A new second: the previous one is complete, so update the offset
    if (this.floor.length >= WARMUP_S) {
      const offset = Math.min(...this.floor.map(([, v]) => v));
      const excess = this.floor.map(([, v]) => v - offset).sort((a, b) => a - b);
      this.offset = offset;
      this.jitterMs = excess[Math.floor(excess.length / 2)] / 1000;
    }
    this.floor.push([sec, d]);
    while (sec - this.floor[0][0] > SYNC_WINDOW_S) this.floor.shift();
  }

  toPhone(boardUs: number) {
    return boardUs + this.offset!;
  }

  /** Phone time of the oldest sample still held, once synced. */
  firstTime() {
    return this.offset !== null && this.samples.length ? this.toPhone(this.samples[0][0]) : null;
  }

  /** This board's values at phone time t, given the latest arrival time `now`. */
  valueAt(t: number, now: number): Value {
    const late = now - t > MAX_WAIT_US; // stop waiting for this board
    if (this.offset === null) return [late ? "blank" : "wait", null];
    const s = this.samples;
    while (s.length >= 2 && this.toPhone(s[1][0]) <= t) s.shift(); // keep the last sample at or before t
    if (!s.length) return [late ? "blank" : "wait", null];
    const t0 = this.toPhone(s[0][0]);
    if (t0 > t) {
      // Within a tick: the offset was nudged by its once-a-second update; use the nearest sample
      return t0 - t < TICK_US ? ["ok", s[0][1]] : ["blank", null];
    }
    if (s.length < 2) return t0 === t ? ["ok", s[0][1]] : [late ? "blank" : "wait", null];
    const t1 = this.toPhone(s[1][0]);
    if (t1 - t0 > MAX_BRIDGE_US) return ["blank", null];
    const w = t1 > t0 ? (t - t0) / (t1 - t0) : 0;
    return ["ok", s[0][1].map((a, i) => a + w * (s[1][1][i] - a))];
  }
}

export class Aligner {
  private clocks: Record<Part, BoardClock> = { fore: new BoardClock(), bicep: new BoardClock(), waist: new BoardClock() };
  private now = 0; // latest arrival time (phone clock)
  private firstSynced: number | null = null;
  private next: number | null = null; // phone time of the next row
  private start = 0;

  /** Add one sample; returns true if that board rebooted. */
  push(part: Part, boardUs: number, vals: Vals, tRecvUs: number): boolean {
    this.now = Math.max(this.now, tRecvUs);
    return this.clocks[part].add(boardUs, vals, tRecvUs);
  }

  synced(part: Part) {
    return this.clocks[part].offset !== null;
  }

  jitterMs(part: Part) {
    return this.clocks[part].jitterMs;
  }

  /** Every row that can be built now. */
  drain(): Row[] {
    if (this.next === null && !this.begin()) return [];
    const rows: Row[] = [];
    while (this.next! <= this.now) {
      const t = this.next!;
      const [f, b, w] = PARTS.map((p) => this.clocks[p].valueAt(t, this.now));
      if (f[0] === "wait" || b[0] === "wait" || w[0] === "wait") break; // still in transit
      rows.push({ t: (t - this.start) / 1e6, fore: f[1], bicep: b[1], waist: w[1] });
      this.next = t + TICK_US;
    }
    return rows;
  }

  /** Rows start once every board is synced (or, if one never is, a while after the first). */
  private begin(): boolean {
    const synced = PARTS.filter((p) => this.synced(p));
    if (!synced.length) return false;
    this.firstSynced ??= this.now;
    if (synced.length < PARTS.length && this.now - this.firstSynced < START_WAIT_US) return false;
    // From the latest first sample, so every synced board has data from the first row on
    const firsts = synced.map((p) => this.clocks[p].firstTime()).filter((x): x is number => x !== null);
    if (!firsts.length) return false;
    this.start = this.next = Math.ceil(Math.max(...firsts) / TICK_US) * TICK_US;
    return true;
  }
}

const vec = (v: Vals, i: number): Vec3 => [v[i], v[i + 1], v[i + 2]];

/** For rep counting, which needs the forearm and bicep; null when either is blank. */
export function rowToSample(r: Row): ImuSample | null {
  if (!r.fore || !r.bicep) return null;
  return {
    t: r.t,
    foreAcc: vec(r.fore, 0),
    upperAcc: vec(r.bicep, 0),
    waistAcc: r.waist ? vec(r.waist, 0) : null,
    foreGyro: vec(r.fore, 3),
    upperGyro: vec(r.bicep, 3),
    waistGyro: r.waist ? vec(r.waist, 3) : null,
  };
}

/** 0 = hanging down (sensor +y down), 90 = horizontal: the logger's derived columns. */
const tiltFromDown = (v: Vals) => (Math.atan2(Math.hypot(v[0], v[2]), -v[1]) * 180) / Math.PI;
const r = (x: number, digits: number) => Number(x.toFixed(digits));

export function csvLine(label: string, row: Row): string {
  const vals = PARTS.map((p) => row[p]?.map((x) => r(x, 3)) ?? null);
  const tilts = vals.map((v) => (v ? tiltFromDown(v) : null));
  const cells = [
    label,
    r(row.t, 2),
    ...vals.flatMap((v): (number | string)[] => v ?? FIELDS.map(() => "")),
    ...tilts.map((x) => (x === null ? "" : r(x, 2))),
    tilts[0] === null || tilts[1] === null ? "" : r(tilts[0] - tilts[1], 2),
  ];
  return cells.join(",");
}

/** Parse "D,fore,<board us>,ax,ay,az,gx,gy,gz" from a board. */
export function parseDataLine(line: string): { part: Part; us: number; vals: Vals } | null {
  const p = line.trim().split(",");
  if (p.length !== 9 || p[0] !== "D" || !(PARTS as readonly string[]).includes(p[1])) return null;
  const nums = p.slice(2).map(Number);
  if (nums.some((x) => !Number.isFinite(x))) return null;
  return { part: p[1] as Part, us: nums[0], vals: nums.slice(1) };
}
