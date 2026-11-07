/**
 * In-app simulator (SRS 5.1): emits mock rep events through the same DeviceLink interface the
 * BLE adapter uses, so every screen works on the iOS Simulator and without hardware.
 * Persona parameters mirror backend/app/datasource/mock.py. The "p01" persona instead replays
 * P01's real good-form set (extracted by backend/app/datasource/imu_csv.py) at recorded timing.
 */
import type { RepEvent } from "../types";
import p01 from "./recordings/p01_good_form.json";
import { DeviceLink, DeviceStatus, initialStatus, Unsubscribe } from "./types";

type Persona = { pSwing: number; pIncomplete: number; pFast: number; pDisconnect: number };

const RECORDINGS: Record<string, RepEvent[]> = {
  p01: p01.events as RepEvent[],
};

const PERSONAS: Record<string, Persona> = {
  good: { pSwing: 0.05, pIncomplete: 0.05, pFast: 0.03, pDisconnect: 0 },
  elbow_flare: { pSwing: 0.4, pIncomplete: 0.05, pFast: 0.03, pDisconnect: 0 },
  flaky_ble: { pSwing: 0.1, pIncomplete: 0.1, pFast: 0.05, pDisconnect: 0.1 },
};

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const uniform = (a: number, b: number) => a + Math.random() * (b - a);

export class SimulatorLink implements DeviceLink {
  readonly mode = "simulator" as const;
  private status: DeviceStatus = { ...initialStatus };
  private statusSubs = new Set<(s: DeviceStatus) => void>();
  private repSubs = new Set<(e: RepEvent) => void>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private replayTimers: ReturnType<typeof setTimeout>[] = [];
  private repIndex = 0;
  private t = 0;

  constructor(
    private persona: Persona = PERSONAS.good,
    private targetAngle = 130,
    /** When set, replay these recorded reps instead of generating random ones. */
    private recording: RepEvent[] | null = null,
    /** Replay speed-up: 2 = twice as fast as recorded. */
    private speed = 1,
  ) {}

  deviceId() {
    return "sim-hub-0001";
  }

  async requestPermission() {
    return true;
  }

  private set(patch: Partial<DeviceStatus>) {
    this.status = { ...this.status, ...patch };
    this.statusSubs.forEach((cb) => cb(this.status));
  }

  async connect() {
    this.set({ hub: "connecting", error: null });
    await wait(700);
    this.set({ hub: "connected", forearm: "connecting", bicep: "connecting" });
    await wait(500);
    this.set({ forearm: "connected", bicep: "connected", battery: 0.82 });
  }

  async disconnect() {
    await this.stopSet();
    this.set({ ...initialStatus });
  }

  async calibrate() {
    await wait(2000);
    this.set({ calibrated: true });
    return true;
  }

  async startSet() {
    this.repIndex = 0;
    this.t = 0;
    if (this.recording) {
      // Each rep arrives when it finished in the recording, like the hub would send it.
      this.replayTimers = this.recording.map((e) =>
        setTimeout(() => this.repSubs.forEach((cb) => cb(e)), e.t_end_ms / this.speed),
      );
      return;
    }
    const next = () => {
      const duration = this.emitRep();
      this.timer = setTimeout(next, duration + uniform(100, 400));
    };
    this.timer = setTimeout(next, 2200);
  }

  async stopSet() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.replayTimers.forEach(clearTimeout);
    this.replayTimers = [];
  }

  private emitRep(): number {
    const p = this.persona;
    if (Math.random() < p.pDisconnect) {
      this.set({ hub: "disconnected", error: "Lost connection" });
      setTimeout(() => this.set({ hub: "connected", error: null }), 2500);
    }
    const swing = Math.random() < p.pSwing;
    const incomplete = Math.random() < p.pIncomplete;
    const fast = Math.random() < p.pFast;
    const duration = Math.round(fast ? uniform(900, 1150) : uniform(3300, 4800));
    const event: RepEvent = {
      rep_index: this.repIndex,
      t_start_ms: this.t,
      t_end_ms: this.t + duration,
      // Good-form ranges from P01's recording (backend/fixtures/real/README.md).
      peak_elbow_deg: this.targetAngle * (incomplete ? uniform(0.55, 0.75) : uniform(0.97, 1.08)),
      min_elbow_deg: uniform(0, 13),
      upper_arm_tilt_dev_deg: swing ? uniform(22, 38) : uniform(5, 15),
      waist_tilt_dev_deg: uniform(1.5, 9),
      forearm_peak_gyro_dps: fast ? uniform(280, 380) : uniform(100, 165),
      upper_arm_peak_gyro_dps: swing ? uniform(90, 160) : uniform(35, 75),
      packets_dropped: 0,
      seq: this.repIndex,
    };
    this.repIndex += 1;
    this.t = event.t_end_ms + 200;
    this.repSubs.forEach((cb) => cb(event));
    return duration;
  }

  onStatus(cb: (s: DeviceStatus) => void): Unsubscribe {
    this.statusSubs.add(cb);
    cb(this.status);
    return () => this.statusSubs.delete(cb);
  }

  onRep(cb: (e: RepEvent) => void): Unsubscribe {
    this.repSubs.add(cb);
    return () => this.repSubs.delete(cb);
  }
}

export function simulatorPersona(name: string): Persona {
  return PERSONAS[name] ?? PERSONAS.good;
}

export function simulatorRecording(name: string): RepEvent[] | null {
  return RECORDINGS[name] ?? null;
}
