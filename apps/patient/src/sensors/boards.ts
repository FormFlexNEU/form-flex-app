/**
 * The three sensor boards over Bluetooth, straight to the phone (no laptop, no hub).
 *
 * Each board runs imu_usb_timesync.ino (form-flex-firmware) and advertises as FormFlex-fore,
 * FormFlex-bicep or FormFlex-waist. It streams "D,<part>,<board us>,ax,ay,az,gx,gy,gz" lines as
 * notifications on the DATA characteristic, several lines per packet and sometimes split across
 * packets. The UUIDs must match the sketch.
 *
 * One board takes one connection at a time: the laptop bridge or logger must not be connected.
 */
import { BleManager, Device, State, Subscription } from "react-native-ble-plx";

import { Aligner, Part, PARTS, parseDataLine, Row } from "./align";

const SERVICE_UUID = "7a5b1001-4f6f-4d6f-9e7a-464f4c455800";
const DATA_UUID = "7a5b1002-4f6f-4d6f-9e7a-464f4c455800";
const NAME_PREFIX = "FormFlex-";
const SCAN_TIMEOUT_MS = 20000;
const RECONNECT_DELAY_MS = 1000;

export type BoardPhase =
  | "idle"
  | "searching" // scanning, not seen yet
  | "found" // seen advertising, not connected yet
  | "connecting"
  | "connected"
  | "reconnecting" // was connected, dropped, trying to get it back
  | "not_found" // the scan ended without seeing it
  | "failed"; // seen, but connecting didn't work
export type BoardInfo = {
  phase: BoardPhase;
  rssi: number | null; // signal strength (dBm) when last seen advertising
  synced: boolean; // its clock offset is known
  rateHz: number | null; // samples per second over the last second, while connected
};
/** A FormFlex device that isn't one of the three we're using (a second set, a duplicate name). */
export type OtherDevice = { name: string; id: string; rssi: number | null };
export type BoardsStatus = {
  boards: Record<Part, BoardInfo>;
  others: OtherDevice[];
  scanning: boolean;
  synced: boolean; // all three clocks known, rows are flowing
  error: string | null;
};

export const partName: Record<Part, string> = { fore: "Forearm", bicep: "Bicep", waist: "Waist" };
export const boardName = (p: Part) => NAME_PREFIX + p;
export const isConnected = (s: BoardsStatus) => PARTS.every((p) => s.boards[p].phase === "connected");

const idle = (): BoardInfo => ({ phase: "idle", rssi: null, synced: false, rateHz: null });
const initial = (): BoardsStatus => ({
  boards: { fore: idle(), bicep: idle(), waist: idle() },
  others: [],
  scanning: false,
  synced: false,
  error: null,
});

const nowUs = () => performance.now() * 1000;

class Boards {
  private manager: BleManager | null = null;
  private devices: Partial<Record<Part, Device>> = {};
  private subs: Record<Part, Subscription[]> = { fore: [], bicep: [], waist: [] };
  private partial: Record<Part, string> = { fore: "", bicep: "", waist: "" };
  private aligner = new Aligner();
  private closing = false;
  private status: BoardsStatus = initial();
  private counts: Record<Part, number> = { fore: 0, bicep: 0, waist: 0 };
  private rateTimer: ReturnType<typeof setInterval> | null = null;
  private statusSubs = new Set<(s: BoardsStatus) => void>();
  private rowSubs = new Set<(r: Row) => void>();
  private connecting: Promise<void> | null = null;

  private ble() {
    // Created on first use so the iOS Bluetooth prompt appears when it's needed, not at launch
    if (!this.manager) this.manager = new BleManager();
    return this.manager;
  }

  private set(patch: Partial<BoardsStatus>) {
    const next = { ...this.status, ...patch };
    if (JSON.stringify(next) === JSON.stringify(this.status)) return;
    this.status = next;
    this.statusSubs.forEach((cb) => cb(next));
  }

  private setBoard(part: Part, patch: Partial<BoardInfo>) {
    this.set({ boards: { ...this.status.boards, [part]: { ...this.status.boards[part], ...patch } } });
  }

  getStatus() {
    return this.status;
  }

  onStatus(cb: (s: BoardsStatus) => void) {
    this.statusSubs.add(cb);
    cb(this.status);
    return () => void this.statusSubs.delete(cb);
  }

  onRow(cb: (r: Row) => void) {
    this.rowSubs.add(cb);
    return () => void this.rowSubs.delete(cb);
  }

  /** Waits for Bluetooth to be on. False if the user turned Bluetooth off for the app. */
  async requestPermission(): Promise<boolean> {
    const ble = this.ble();
    const state = await new Promise<State>((resolve) => {
      const sub = ble.onStateChange((s) => {
        if (s !== State.Unknown && s !== State.Resetting) {
          sub.remove();
          resolve(s);
        }
      }, true);
    });
    if (state === State.PoweredOff) this.set({ error: "Bluetooth is off. Turn it on in Control Center." });
    return state === State.PoweredOn;
  }

  /** Connect to whichever boards aren't connected. Resolves when all three are. */
  connect(): Promise<void> {
    if (isConnected(this.status)) return Promise.resolve();
    if (!this.connecting) {
      this.connecting = this.connectMissing().finally(() => {
        this.connecting = null;
      });
    }
    return this.connecting;
  }

  private async connectMissing() {
    this.closing = false;
    if (!(await this.requestPermission())) throw new Error(this.status.error ?? "Bluetooth isn't available");
    const missing = PARTS.filter((p) => !this.devices[p]);
    missing.forEach((p) => this.setBoard(p, { phase: "searching", rssi: null }));
    this.set({ error: null, others: [] });
    const found = await this.scan(missing);
    // One at a time: connecting several at once confuses some Bluetooth stacks
    for (const part of missing) {
      if (!found[part]) {
        this.setBoard(part, { phase: "not_found" });
        continue;
      }
      try {
        await this.attach(part, found[part]!.id);
      } catch {
        this.setBoard(part, { phase: "failed" });
      }
    }
    const still = PARTS.filter((p) => this.status.boards[p].phase !== "connected");
    if (still.length) {
      const names = still.map((p) => partName[p].toLowerCase()).join(", ");
      const error = `Couldn't connect to the ${names} sensor. Check it's on and not connected to a laptop.`;
      this.set({ error });
      throw new Error(error);
    }
  }

  private scan(parts: Part[]): Promise<Partial<Record<Part, Device>>> {
    const ble = this.ble();
    const found: Partial<Record<Part, Device>> = {};
    return new Promise((resolve) => {
      const done = () => {
        clearTimeout(timer);
        ble.stopDeviceScan();
        this.set({ scanning: false });
        resolve(found);
      };
      const timer = setTimeout(done, SCAN_TIMEOUT_MS);
      this.set({ scanning: true });
      void ble.startDeviceScan([SERVICE_UUID], null, (err, device) => {
        if (err) return done();
        if (!device) return;
        const name = device.localName ?? device.name ?? "FormFlex (no name)";
        const part = PARTS.find((p) => name === boardName(p));
        if (part && parts.includes(part) && (!found[part] || found[part]!.id === device.id)) {
          found[part] = device;
          this.setBoard(part, { phase: "found", rssi: device.rssi });
        } else if (!part || found[part]?.id !== device.id) {
          // Not one we're looking for: list it so a second set or a duplicate name is visible
          const others = this.status.others.filter((o) => o.id !== device.id);
          this.set({ others: [...others, { name, id: device.id, rssi: device.rssi }] });
        }
        if (parts.every((p) => found[p])) done();
      });
    });
  }

  private async attach(part: Part, id: string, phase: BoardPhase = "connecting") {
    this.setBoard(part, { phase });
    const device = await this.ble().connectToDevice(id, { timeout: 15000 });
    await device.discoverAllServicesAndCharacteristics();
    this.partial[part] = "";
    this.devices[part] = device;
    this.dropSubs(part);
    this.subs[part].push(
      device.monitorCharacteristicForService(SERVICE_UUID, DATA_UUID, (err, ch) => {
        const tRecv = nowUs(); // first: the clock sync is built on arrival times
        if (err || !ch?.value) return;
        this.onBytes(part, globalThis.atob(ch.value), tRecv);
      }),
      device.onDisconnected(() => void this.lost(part, id)),
    );
    this.setBoard(part, { phase: "connected" });
    this.startRates();
  }

  /** Samples per second per board, once a second, so the screen shows data is flowing. */
  private startRates() {
    if (this.rateTimer) return;
    this.rateTimer = setInterval(() => {
      const boards = { ...this.status.boards };
      for (const p of PARTS) {
        const connected = boards[p].phase === "connected";
        boards[p] = { ...boards[p], rateHz: connected ? this.counts[p] : null, synced: connected && this.aligner.synced(p) };
        this.counts[p] = 0;
      }
      this.set({ boards });
    }, 1000);
  }

  private dropSubs(part: Part) {
    this.subs[part].forEach((s) => s.remove());
    this.subs[part] = [];
  }

  private onBytes(part: Part, text: string, tRecv: number) {
    const lines = (this.partial[part] + text).split("\n");
    this.partial[part] = lines.pop()!.slice(-512); // a line is ~60 bytes; never let junk grow
    for (const line of lines) {
      const d = parseDataLine(line);
      if (!d) continue;
      this.aligner.push(d.part, d.us, d.vals, tRecv);
      this.counts[d.part]++;
    }
    const rows = this.aligner.drain();
    if (rows.length) rows.forEach((r) => this.rowSubs.forEach((cb) => cb(r)));
    this.set({ synced: PARTS.every((p) => this.aligner.synced(p)) });
  }

  /** A board dropped (out of range, battery, reboot): keep trying to get it back. */
  private async lost(part: Part, id: string) {
    delete this.devices[part];
    this.dropSubs(part);
    if (this.closing) return;
    this.setBoard(part, { phase: "reconnecting", synced: false, rateHz: null });
    while (!this.closing && !this.devices[part]) {
      try {
        await this.attach(part, id, "reconnecting");
      } catch {
        await new Promise((r) => setTimeout(r, RECONNECT_DELAY_MS));
      }
    }
  }

  async disconnect() {
    this.closing = true;
    PARTS.forEach((p) => this.dropSubs(p));
    await Promise.all(Object.values(this.devices).map((d) => d.cancelConnection().catch(() => undefined)));
    this.devices = {};
    this.aligner = new Aligner();
    if (this.rateTimer) clearInterval(this.rateTimer);
    this.rateTimer = null;
    this.set(initial());
  }
}

let boards: Boards | null = null;

/** The one shared connection to the boards (the Record screen and the session flow share it). */
export function getBoards(): Boards {
  if (!boards) boards = new Boards();
  return boards;
}
