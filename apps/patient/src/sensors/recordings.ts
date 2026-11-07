/**
 * Data collection on the phone: records the boards' raw rows to a CSV (same columns as
 * imu_logger_timesync.py) and turns them into reps as they come in. The CSV is written as it
 * goes, so a crash or a dead battery loses at most the last second.
 */
import AsyncStorage from "@react-native-async-storage/async-storage";
import { Directory, File, FileHandle, Paths } from "expo-file-system";

import type { RepEvent } from "../types";
import { CSV_HEADER, csvLine, Row, rowToSample } from "./align";
import { getBoards } from "./boards";
import { Calibration, DEFAULT_CALIBRATION, LiveReps } from "./imu";

const INDEX_KEY = "formflex.recordings";
const FLUSH_ROWS = 100; // write to the file about once a second

export type Recording = {
  id: string;
  label: string;
  fileName: string;
  startedAt: string;
  durationS: number;
  rows: number;
  calibration: Calibration | null;
  calibrationError: string | null;
  calibrationSkipped?: boolean; // dev mode: reps were counted with DEFAULT_CALIBRATION
  reps: RepEvent[];
};

const folder = () => {
  const dir = new Directory(Paths.document, "recordings");
  if (!dir.exists) dir.create({ intermediates: true });
  return dir;
};

export const recordingFile = (r: Recording) => new File(folder(), r.fileName);

export async function listRecordings(): Promise<Recording[]> {
  const raw = await AsyncStorage.getItem(INDEX_KEY);
  return raw ? (JSON.parse(raw) as Recording[]) : [];
}

export async function getRecording(id: string) {
  return (await listRecordings()).find((r) => r.id === id) ?? null;
}

async function saveIndex(all: Recording[]) {
  await AsyncStorage.setItem(INDEX_KEY, JSON.stringify(all));
}

export async function deleteRecording(id: string) {
  const all = await listRecordings();
  const r = all.find((x) => x.id === id);
  if (r) {
    const f = recordingFile(r);
    if (f.exists) f.delete();
  }
  await saveIndex(all.filter((x) => x.id !== id));
}

/**
 * New name for a recording: renames the CSV (keeping its date and time) and rewrites its label
 * column, so the file and its contents agree.
 */
export async function renameRecording(id: string, newLabel: string): Promise<Recording | null> {
  const all = await listRecordings();
  const r = all.find((x) => x.id === id);
  if (!r) return null;
  const label = cleanLabel(newLabel);
  if (label === r.label) return r;
  const file = recordingFile(r);
  const fileName = `${label}${r.fileName.slice(r.label.length)}`; // keeps "_YYYYMMDD_HHMMSS.csv"
  if (new File(folder(), fileName).exists) throw new Error(`There's already a recording named ${fileName}`);
  const [header, ...rows] = file.textSync().split("\n");
  file.write([header, ...rows.map((line) => (line ? label + line.slice(line.indexOf(",")) : line))].join("\n"));
  file.rename(fileName);
  const updated = { ...r, label, fileName };
  await saveIndex(all.map((x) => (x.id === id ? updated : x)));
  return updated;
}

/** Letters, digits, - and _ only, like the logger's file names. */
export const cleanLabel = (label: string) => label.trim().replace(/[^A-Za-z0-9_-]+/g, "_") || "recording";

const stamp = (d: Date) => {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
};

export type RecorderState = {
  rows: number;
  durationS: number;
  calibrated: boolean;
  calibrationError: string | null;
  reps: RepEvent[];
};

/**
 * One recording in progress. The first still 3 s calibrate it (retrying until it passes); reps
 * are counted from then on. Raw rows are saved from the first row regardless. Given a
 * calibration (a session that already calibrated), it counts reps from the first row.
 */
export class Recorder {
  readonly label: string;
  private file: File;
  private handle: FileHandle;
  private pending: string[] = [];
  private live = new LiveReps();
  private state: RecorderState = { rows: 0, durationS: 0, calibrated: false, calibrationError: null, reps: [] };
  private stopRows: () => void;
  private startedAt = new Date();
  private encoder = new TextEncoder();
  private skipped = false;
  private t0: number | null = null; // the recording's time starts at 0 at its first row

  constructor(
    label: string,
    private onUpdate: (s: RecorderState) => void,
    private onRep: (e: RepEvent) => void,
    calibration: Calibration | null = null,
  ) {
    this.label = cleanLabel(label);
    if (calibration) {
      this.live = new LiveReps(calibration);
      this.live.startSet();
      this.state = { ...this.state, calibrated: true };
    }
    this.file = new File(folder(), `${this.label}_${stamp(this.startedAt)}.csv`);
    this.file.create();
    this.handle = this.file.open();
    this.write(CSV_HEADER.join(",") + "\n");
    this.stopRows = getBoards().onRow((r) => this.add(r));
  }

  private write(text: string) {
    this.handle.writeBytes(this.encoder.encode(text)); // the handle's offset moves past each write
  }

  private add(shared: Row) {
    if (this.t0 === null) this.t0 = shared.t;
    const row = { ...shared, t: shared.t - this.t0 };
    this.pending.push(csvLine(this.label, row));
    if (this.pending.length >= FLUSH_ROWS) this.flush();
    const wasCalibrated = this.live.calibrated;
    const sample = rowToSample(row); // null when the forearm or bicep was blank this tick
    const rep = sample ? this.live.push(sample) : null;
    this.state = {
      rows: this.state.rows + 1,
      durationS: row.t,
      calibrated: this.live.calibrated,
      calibrationError: this.live.calibrationError,
      reps: rep ? [...this.state.reps, rep] : this.state.reps,
    };
    if (rep) this.onRep(rep);
    // Every row would be 100 screen updates a second; a few is plenty
    if (rep || wasCalibrated !== this.live.calibrated || this.state.rows % 20 === 0) this.onUpdate(this.state);
  }

  private flush() {
    if (!this.pending.length) return;
    this.write(this.pending.join("\n") + "\n");
    this.pending = [];
  }

  /** Dev mode: count reps from now with the default calibration instead of measuring one. */
  skipCalibration() {
    this.skipped = true;
    this.live.useCalibration(DEFAULT_CALIBRATION);
    this.state = { ...this.state, calibrated: true, calibrationError: null, reps: [] };
    this.onUpdate(this.state);
  }

  /** Recalibrate from the next still 3 s (reps restart from 1). */
  recalibrate() {
    this.skipped = false;
    this.live.recalibrate();
    this.state = { ...this.state, calibrated: false, calibrationError: null, reps: [] };
    this.onUpdate(this.state);
  }

  async stop(): Promise<Recording> {
    this.stopRows();
    this.flush();
    this.handle.close();
    const rec: Recording = {
      id: this.file.name.replace(/\.csv$/, ""),
      label: this.label,
      fileName: this.file.name,
      startedAt: this.startedAt.toISOString(),
      durationS: this.state.durationS,
      rows: this.state.rows,
      calibration: this.live.calibration,
      calibrationError: this.live.calibrationError,
      calibrationSkipped: this.skipped,
      reps: this.state.reps,
    };
    await saveIndex([rec, ...(await listRecordings())]);
    return rec;
  }
}
