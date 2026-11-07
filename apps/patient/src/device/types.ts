import type { RepEvent } from "../types";

export type NodeState = "disconnected" | "connecting" | "connected";

export type DeviceStatus = {
  hub: NodeState;
  forearm: NodeState;
  bicep: NodeState;
  calibrated: boolean;
  battery: number | null; // 0..1 when the hub reports it (R-17)
  error: string | null;
};

export const initialStatus: DeviceStatus = {
  hub: "disconnected",
  forearm: "disconnected",
  bicep: "disconnected",
  calibrated: false,
  battery: null,
  error: null,
};

export type Unsubscribe = () => void;

/**
 * The one interface the UI talks to (SRS 5.1). `SimulatorLink` and `BleLink` both implement it,
 * so screens never know whether hardware is attached.
 */
export interface DeviceLink {
  readonly mode: "simulator" | "ble" | "bridge" | "sensors";
  /** Hub's own ID (BLE-SEC-03: the hub knows no patient identity). */
  deviceId(): string | null;
  /** Ask for Bluetooth permission. Returns false if denied (FR-P-19). */
  requestPermission(): Promise<boolean>;
  /** Pair once (UX-15). Later calls reconnect to the remembered hub. */
  connect(): Promise<void>;
  disconnect(): Promise<void>;
  calibrate(): Promise<boolean>;
  startSet(): Promise<void>;
  stopSet(): Promise<void>;
  onStatus(cb: (s: DeviceStatus) => void): Unsubscribe;
  onRep(cb: (e: RepEvent) => void): Unsubscribe;
}
