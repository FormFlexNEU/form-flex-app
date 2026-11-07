/**
 * The patient session flow on the three sensor boards directly (EXPO_PUBLIC_DEVICE_MODE=sensors):
 * the phone connects to the boards, syncs and lines up their data, calibrates and counts reps
 * itself (src/sensors), doing the job the hub firmware will eventually do. Needs a build on a
 * physical iPhone.
 */
import type { RepEvent } from "../types";
import { getBoards } from "../sensors/boards";
import { Part, PARTS, rowToSample } from "../sensors/align";
import { DEFAULT_CALIBRATION, LiveReps } from "../sensors/imu";
import { DeviceLink, DeviceStatus, initialStatus, NodeState, Unsubscribe } from "./types";

const CALIBRATION_TIMEOUT_MS = 15000;

export class SensorsLink implements DeviceLink {
  readonly mode = "sensors" as const;
  private boards = getBoards();
  private live = new LiveReps();
  private counting = false;
  private status: DeviceStatus = { ...initialStatus };
  private statusSubs = new Set<(s: DeviceStatus) => void>();
  private repSubs = new Set<(e: RepEvent) => void>();

  constructor() {
    this.boards.onStatus((b) => {
      const node = (part: Part): NodeState => {
        const phase = b.boards[part].phase;
        return phase === "connected" ? "connected" : ["idle", "not_found", "failed"].includes(phase) ? "disconnected" : "connecting";
      };
      const all = PARTS.every((part) => node(part) === "connected");
      const any = PARTS.some((part) => node(part) !== "disconnected");
      this.set({
        // The session screens' "hub" is all three boards connected with their clocks synced
        hub: all && b.synced ? "connected" : any ? "connecting" : "disconnected",
        forearm: node("fore"),
        bicep: node("bicep"),
        error: b.error,
      });
    });
    this.boards.onRow((row) => {
      const sample = rowToSample(row); // null when the forearm or bicep was blank this tick
      const e = sample ? this.live.push(sample) : null;
      if (this.live.calibrated !== this.status.calibrated) this.set({ calibrated: this.live.calibrated });
      if (e && this.counting) this.repSubs.forEach((cb) => cb(e));
    });
  }

  private set(patch: Partial<DeviceStatus>) {
    this.status = { ...this.status, ...patch };
    this.statusSubs.forEach((cb) => cb(this.status));
  }

  deviceId() {
    return null;
  }

  requestPermission() {
    return this.boards.requestPermission();
  }

  connect() {
    return this.boards.connect();
  }

  async disconnect() {
    this.counting = false;
    await this.boards.disconnect();
  }

  /** Calibrates from the next still 3 s (the patient is standing still now). */
  async calibrate() {
    this.live.recalibrate();
    this.set({ calibrated: false });
    const deadline = Date.now() + CALIBRATION_TIMEOUT_MS;
    while (Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 250));
      if (this.live.calibrated) return true;
    }
    return false;
  }

  /** The calibration reps are being counted with (measured, or the default if skipped). */
  calibration() {
    return this.live.calibration;
  }

  /** Why the last calibration attempt didn't pass, if it didn't. */
  calibrationError() {
    return this.live.calibrationError;
  }

  /** Dev mode: count reps with the default calibration instead of measuring one. */
  skipCalibration() {
    this.live.useCalibration(DEFAULT_CALIBRATION);
    this.set({ calibrated: true });
  }

  async startSet() {
    this.live.startSet();
    this.counting = true;
  }

  async stopSet() {
    this.counting = false;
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
