/**
 * Live link to the laptop bridge (backend/app/live/bridge.py), for testing with the team's
 * USB logger before the hub firmware exists. The bridge turns the logger's CSV into rep events;
 * this polls it over HTTP. Set EXPO_PUBLIC_DEVICE_MODE=bridge and EXPO_PUBLIC_BRIDGE_URL.
 * See TESTING_LIVE.md.
 */
import type { RepEvent } from "../types";
import { DeviceLink, DeviceStatus, initialStatus, Unsubscribe } from "./types";

type BridgeStatus = {
  receiving: boolean;
  calibrated: boolean;
  calibrating: boolean;
  calibration_error: string | null;
};

const REP_POLL_MS = 300; // keeps rep-to-screen latency well under 1 s (SRS 3.6)
const STATUS_POLL_MS = 1000;
const CALIBRATION_TIMEOUT_MS = 15000;

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

export class BridgeLink implements DeviceLink {
  readonly mode = "bridge" as const;
  private status: DeviceStatus = { ...initialStatus };
  private statusSubs = new Set<(s: DeviceStatus) => void>();
  private repSubs = new Set<(e: RepEvent) => void>();
  private statusTimer: ReturnType<typeof setInterval> | null = null;
  private repTimer: ReturnType<typeof setInterval> | null = null;
  private setId = 0;
  private lastSeq = -1;

  constructor(private baseUrl: string) {}

  deviceId() {
    return null;
  }

  async requestPermission() {
    return true; // no Bluetooth involved
  }

  private set(patch: Partial<DeviceStatus>) {
    this.status = { ...this.status, ...patch };
    this.statusSubs.forEach((cb) => cb(this.status));
  }

  private async fetchStatus(): Promise<BridgeStatus | null> {
    try {
      const res = await fetch(`${this.baseUrl}/status`);
      return res.ok ? ((await res.json()) as BridgeStatus) : null;
    } catch {
      return null;
    }
  }

  private async refreshStatus(): Promise<BridgeStatus | null> {
    const s = await this.fetchStatus();
    const sensors = s?.receiving ? "connected" : "disconnected";
    this.set({
      hub: s ? "connected" : "disconnected",
      forearm: sensors,
      bicep: sensors,
      calibrated: !!s?.calibrated && !s.calibrating,
      error: !s
        ? `Can't reach the bridge at ${this.baseUrl}`
        : !s.receiving
          ? "No sensor data. Is the logger running?"
          : null,
    });
    return s;
  }

  async connect() {
    this.set({ hub: "connecting", forearm: "connecting", bicep: "connecting", error: null });
    const s = await this.refreshStatus();
    if (!s) throw new Error(`Can't reach the bridge at ${this.baseUrl}`);
    if (!this.statusTimer) {
      this.statusTimer = setInterval(() => void this.refreshStatus(), STATUS_POLL_MS);
    }
  }

  async disconnect() {
    await this.stopSet();
    if (this.statusTimer) clearInterval(this.statusTimer);
    this.statusTimer = null;
    this.set({ ...initialStatus });
  }

  /** Asks the bridge to recalibrate from the next 3 s (the patient is standing still now). */
  async calibrate() {
    try {
      await fetch(`${this.baseUrl}/calibrate`, { method: "POST" });
    } catch {
      return false;
    }
    const deadline = Date.now() + CALIBRATION_TIMEOUT_MS;
    while (Date.now() < deadline) {
      await wait(500);
      const s = await this.refreshStatus();
      if (s && s.calibrated && !s.calibrating) return true;
    }
    return false;
  }

  async startSet() {
    const res = await fetch(`${this.baseUrl}/start`, { method: "POST" });
    if (!res.ok) throw new Error("Bridge is not calibrated yet");
    this.setId = ((await res.json()) as { set_id: number }).set_id;
    this.lastSeq = -1;
    this.repTimer = setInterval(() => void this.pollReps(), REP_POLL_MS);
  }

  private async pollReps() {
    try {
      const res = await fetch(`${this.baseUrl}/reps?set=${this.setId}&after=${this.lastSeq}`);
      if (!res.ok) return;
      const body = (await res.json()) as { reps: RepEvent[] };
      for (const e of body.reps) {
        if ((e.seq ?? -1) <= this.lastSeq) continue;
        this.lastSeq = e.seq ?? this.lastSeq + 1;
        this.repSubs.forEach((cb) => cb(e));
      }
    } catch {
      /* transient network error; next poll retries */
    }
  }

  async stopSet() {
    if (this.repTimer) clearInterval(this.repTimer);
    this.repTimer = null;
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
