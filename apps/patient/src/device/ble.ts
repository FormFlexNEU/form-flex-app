/**
 * BLE GATT adapter for the real hub (Phase 6). Requires an Expo development build and a
 * physical iPhone (the iOS Simulator has no Bluetooth).
 *
 * UUIDs and the binary rep-event layout are placeholders until agreed with the hardware
 * teammate (SRS Appendix C, open questions in Appendix F).
 */
import { BleManager, Device, State, Subscription } from "react-native-ble-plx";
import * as SecureStore from "expo-secure-store";

import type { RepEvent } from "../types";
import { decodeRepEvent } from "./repWire";
import { DeviceLink, DeviceStatus, initialStatus, Unsubscribe } from "./types";

// TODO(hardware): replace with the agreed 128-bit UUIDs.
export const GATT = {
  service: "0000ff00-0000-1000-8000-00805f9b34fb",
  deviceInfo: "0000ff01-0000-1000-8000-00805f9b34fb",
  control: "0000ff02-0000-1000-8000-00805f9b34fb",
  status: "0000ff03-0000-1000-8000-00805f9b34fb",
  repEvent: "0000ff04-0000-1000-8000-00805f9b34fb",
  sessionSummary: "0000ff05-0000-1000-8000-00805f9b34fb",
} as const;

const CONTROL = { startSet: 0x01, stopSet: 0x02, calibrate: 0x03, reset: 0x04 } as const;
const PAIRED_HUB_KEY = "formflex.pairedHubId";

export class BleLink implements DeviceLink {
  readonly mode = "ble" as const;
  private manager = new BleManager();
  private device: Device | null = null;
  private status: DeviceStatus = { ...initialStatus };
  private statusSubs = new Set<(s: DeviceStatus) => void>();
  private repSubs = new Set<(e: RepEvent) => void>();
  private gattSubs: Subscription[] = [];
  private lastSeq: number | null = null;

  deviceId() {
    return this.device?.id ?? null;
  }

  private set(patch: Partial<DeviceStatus>) {
    this.status = { ...this.status, ...patch };
    this.statusSubs.forEach((cb) => cb(this.status));
  }

  async requestPermission(): Promise<boolean> {
    // On iOS, the system prompt appears on first BleManager use; state tells us the outcome.
    const state = await this.manager.state();
    return state !== State.Unauthorized;
  }

  async connect(): Promise<void> {
    this.set({ hub: "connecting", error: null });
    const remembered = await SecureStore.getItemAsync(PAIRED_HUB_KEY);
    try {
      const device = remembered
        ? await this.manager.connectToDevice(remembered, { autoConnect: true })
        : await this.scanAndConnect();
      await device.discoverAllServicesAndCharacteristics();
      await device.requestMTU(64);
      this.device = device;
      await SecureStore.setItemAsync(PAIRED_HUB_KEY, device.id);
      this.subscribe(device);
      device.onDisconnected(() => {
        this.set({ hub: "disconnected", error: "Lost connection" });
        void this.reconnect(); // FR-P-11
      });
      this.set({ hub: "connected" });
    } catch (e) {
      this.set({ hub: "disconnected", error: "Could not connect" });
      throw e;
    }
  }

  private scanAndConnect(): Promise<Device> {
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        this.manager.stopDeviceScan();
        reject(new Error("Hub not found"));
      }, 15000);
      this.manager.startDeviceScan([GATT.service], null, (err, found) => {
        if (err) {
          clearTimeout(timeout);
          reject(err);
          return;
        }
        if (found) {
          clearTimeout(timeout);
          this.manager.stopDeviceScan();
          found.connect().then(resolve, reject);
        }
      });
    });
  }

  private async reconnect(attempt = 0): Promise<void> {
    if (attempt > 5) return;
    await new Promise((r) => setTimeout(r, Math.min(1000 * 2 ** attempt, 15000)));
    try {
      await this.connect();
    } catch {
      await this.reconnect(attempt + 1);
    }
  }

  private subscribe(device: Device) {
    this.gattSubs.forEach((s) => s.remove());
    this.gattSubs = [
      device.monitorCharacteristicForService(GATT.service, GATT.repEvent, (err, ch) => {
        if (err || !ch?.value) return;
        const event = decodeRepEvent(ch.value);
        if (this.lastSeq !== null && event.seq === this.lastSeq) return; // BLE-SEC-04 duplicate
        this.lastSeq = event.seq ?? null;
        this.repSubs.forEach((cb) => cb(event));
      }),
      device.monitorCharacteristicForService(GATT.service, GATT.status, (err, ch) => {
        if (err || !ch?.value) return;
        // TODO(hardware): decode node states, calibration, battery, error codes.
      }),
    ];
  }

  private async control(op: number) {
    if (!this.device) throw new Error("Not connected");
    const b64 = globalThis.btoa(String.fromCharCode(op));
    await this.device.writeCharacteristicWithResponseForService(GATT.service, GATT.control, b64);
  }

  async disconnect() {
    this.gattSubs.forEach((s) => s.remove());
    await this.device?.cancelConnection();
    this.device = null;
    this.set({ ...initialStatus });
  }

  async calibrate() {
    await this.control(CONTROL.calibrate);
    // TODO(hardware): wait for calibration result on the status characteristic.
    this.set({ calibrated: true });
    return true;
  }

  async startSet() {
    this.lastSeq = null;
    await this.control(CONTROL.startSet);
  }

  async stopSet() {
    await this.control(CONTROL.stopSet);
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
