"""Live bridge: the boards (over Bluetooth, or the USB logger's CSV) -> rep events in real time.

Stands in for the hub firmware until it exists. It reads the three boards directly over
Bluetooth (--ble), or follows the CSV that imu_logger_timesync.py is writing, calibrates from
the first ~3 s (participant standing still, arm hanging straight), runs the same streaming
RepExtractor the firmware will implement, and:

  * prints every rep and its faults in the terminal as it happens
  * serves the reps over HTTP so the patient app (DEVICE_MODE=bridge) shows them live
  * with --upload, also sends each finished set to the backend so the PT dashboard updates
    without the app (useful on a Windows-only setup)

Run from backend/:
    uv run python -m app.live.bridge --ble --upload             # boards over Bluetooth
    uv run python -m app.live.bridge --ble --save recordings/P02_swing.csv
    uv run python -m app.live.bridge path/to/recording.csv
    uv run python -m app.live.bridge recordings/            # follow the newest .csv in a folder
    uv run python -m app.live.bridge recordings/ --upload   # no app: upload sets directly

See TESTING_LIVE.md at the repo root.
"""

import argparse
import csv
import io
import json
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

from app.datasource.imu_csv import (
    SENSORS,
    Calibration,
    ImuRecording,
    RepExtractor,
    calibrate,
    load_imu_csv,
    tilt_deg,
)
from app.schemas import RepEvent
from app.scoring.config import default_config
from app.scoring.engine import score_rep

CALIBRATION_SAMPLES = 300  # 3 s at 100 Hz
# Stillness (FIRMWARE_REP_FEATURES.md 4.1). Judged on 95% of the samples, not the single worst
# one: someone standing still still twitches, breathes and has a pulse, and one 27 deg/s sample
# out of 900 used to fail the whole window. The stored rest angles are medians, so a brief
# twitch doesn't change them; what matters is that the pose itself didn't change.
STILL_GYRO_P95_DPS = 30.0  # per board: 95% of gyro readings below this
STILL_MAX_TILT_SPREAD = 6.0  # per board: tilt varies by at most this much (95th - 5th pct)
MAX_UPPER_REST_TILT = 30.0
MAX_ELBOW_REST = 35.0
RECEIVING_TIMEOUT_S = 1.0


# ---- Reading the logger's CSV as it grows ---------------------------------------------------


def _newest_csv(folder: Path, newer_than: float) -> Path | None:
    files = [p for p in folder.glob("*.csv") if p.stat().st_mtime >= newer_than]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def follow_rows(target: Path, from_start: bool = True):
    """Yield CSV rows (dicts) as the logger appends them. Waits for the file to appear.

    If `target` is a folder, follows the newest .csv created after the bridge started.
    """
    started = time.time()
    path = target
    if target.is_dir():
        print(f"Waiting for a new .csv in {target} ...")
        while (path := _newest_csv(target, started - 1)) is None:
            time.sleep(0.2)
    while not path.exists():
        time.sleep(0.2)
    print(f"Following {path}")

    with open(path, newline="") as f:
        header_line = ""
        while not header_line.endswith("\n"):
            header_line += f.readline()
            if not header_line.endswith("\n"):
                time.sleep(0.05)
        header = next(csv.reader(io.StringIO(header_line)))
        if not from_start:
            f.seek(0, io.SEEK_END)
        partial = ""
        while True:
            line = f.readline()
            if not line:
                time.sleep(0.02)
                continue
            partial += line
            if not partial.endswith("\n"):
                continue  # the logger is mid-write; wait for the rest of the row
            values = next(csv.reader(io.StringIO(partial)))
            partial = ""
            if len(values) == len(header):
                yield dict(zip(header, values, strict=True))


def _vec(row: dict, prefix: str, kind: str) -> tuple[float, float, float] | None:
    key = f"{prefix}_{kind}x"
    if key not in row or row[key] == "":
        return None
    return tuple(float(row[f"{prefix}_{kind}{a}"]) for a in "xyz")


def _sample(row: dict):
    """Row -> (t, fore_acc, upper_acc, waist_acc, fore_gyro, upper_gyro)."""
    p = SENSORS
    return (
        float(row["t_s"]),
        _vec(row, p["forearm"], "a"),
        _vec(row, p["upper_arm"], "a"),
        _vec(row, p["waist"], "a"),
        _vec(row, p["forearm"], "g"),
        _vec(row, p["upper_arm"], "g"),
    )


def _recording(rows: list[dict]) -> ImuRecording:
    acc, gyro = {}, {}
    for sensor, prefix in SENSORS.items():
        if _vec(rows[0], prefix, "a") is None:
            continue
        acc[sensor] = np.array([_vec(r, prefix, "a") for r in rows])
        gyro[sensor] = np.array([_vec(r, prefix, "g") for r in rows])
    return ImuRecording(t_s=np.array([float(r["t_s"]) for r in rows]), acc=acc, gyro=gyro)


def check_calibration(rec: ImuRecording, cal: Calibration) -> str | None:
    """Returns a reason if the calibration window wasn't a still, arm-hanging pose."""
    for sensor, gyro in rec.gyro.items():
        name = SENSORS[sensor]
        g95 = float(np.percentile(np.linalg.norm(gyro, axis=1), 95))
        if g95 > STILL_GYRO_P95_DPS:
            return f"moved during calibration ({name} turning at {g95:.0f} deg/s)"
        lo, hi = np.percentile(tilt_deg(rec.acc[sensor]), [5, 95])
        if hi - lo > STILL_MAX_TILT_SPREAD:
            return f"moved during calibration ({name} tilted {hi - lo:.0f} deg)"
    if cal.upper_arm_rest_tilt_deg > MAX_UPPER_REST_TILT:
        return (
            f"upper arm not hanging straight ({cal.upper_arm_rest_tilt_deg:.0f} deg from vertical)"
        )
    if cal.elbow_offset_deg > MAX_ELBOW_REST:
        return f"elbow reads {cal.elbow_offset_deg:.0f} deg at rest; check strap rotation"
    return None


# ---- Shared state between the reader and the HTTP server ------------------------------------


class LiveState:
    def __init__(self):
        self.lock = threading.Lock()
        self.calibration: Calibration | None = None
        self.calibration_error: str | None = None
        self.rows = 0
        self.last_row_wall = 0.0
        self.last_t = 0.0
        self.period = 0.01
        self.set_id = 0
        self.set_started_wall: datetime | None = None
        self.extractor: RepExtractor | None = None
        self.reps: list[RepEvent] = []
        self.recalibrate_requested = False

    def start_set(self) -> int:
        with self.lock:
            self.set_id += 1
            self.reps = []
            self.set_started_wall = datetime.now(UTC)
            self.extractor = (
                RepExtractor(self.calibration, self.period, set_start_s=self.last_t)
                if self.calibration
                else None
            )
            return self.set_id

    def status(self) -> dict:
        with self.lock:
            receiving = time.time() - self.last_row_wall < RECEIVING_TIMEOUT_S
            return {
                "receiving": receiving,
                "calibrated": self.calibration is not None,
                "calibrating": self.calibration is None or self.recalibrate_requested,
                "calibration_error": self.calibration_error,
                "rows": self.rows,
                "set_id": self.set_id,
                "reps": len(self.reps),
            }


def _print_rep(e: RepEvent, target_rom: float):
    s = score_rep(e, target_rom, default_config())
    verdict = "clean" if not s.faults else ", ".join(str(f) for f in s.faults)
    waist = "-" if e.waist_tilt_dev_deg is None else f"{e.waist_tilt_dev_deg:4.1f}"
    print(
        f"  rep {e.rep_index + 1:2d}  {(e.t_end_ms - e.t_start_ms) / 1000:4.1f}s  "
        f"elbow {e.min_elbow_deg:4.1f}-{e.peak_elbow_deg:5.1f}  "
        f"upper {e.upper_arm_tilt_dev_deg:4.1f}  "
        f"waist {waist}  score {s.score:3.0f}  {verdict}",
        flush=True,
    )


def run_reader(state: LiveState, rows, args, on_rep):
    calib_rows: list[dict] = []
    for row in rows:
        sample = _sample(row)
        if state.rows == 0 and state.calibration is None:
            print(
                "\nCalibrating: stand still, arm hanging straight, palm forward (3 s)...",
                flush=True,
            )
        with state.lock:
            state.rows += 1
            state.last_row_wall = time.time()
            if state.rows > 1:
                state.period = 0.9 * state.period + 0.1 * max(0.001, sample[0] - state.last_t)
            state.last_t = sample[0]
            needs_cal = state.calibration is None or state.recalibrate_requested

        if needs_cal:
            calib_rows.append(row)
            if len(calib_rows) < CALIBRATION_SAMPLES:
                continue
            rec = _recording(calib_rows)
            cal = calibrate(rec)
            problem = check_calibration(rec, cal)
            calib_rows = []
            with state.lock:
                state.calibration_error = problem
            if problem:
                print(f"  Calibration failed: {problem}. Trying again, hold still...", flush=True)
                continue
            with state.lock:
                state.calibration = cal
                state.recalibrate_requested = False
            waist = "-" if cal.waist_rest_tilt_deg is None else f"{cal.waist_rest_tilt_deg:.1f} deg"
            print(
                f"  Calibrated: elbow rest {cal.elbow_offset_deg:.1f} deg, upper arm "
                f"{cal.upper_arm_rest_tilt_deg:.1f} deg, waist {waist}",
                flush=True,
            )
            if args.upload:
                state.start_set()
                print(f"\nSet {state.set_id}: go ({args.reps} reps)", flush=True)
            else:
                print("Waiting for the app to start a set (or use --upload).", flush=True)
            continue

        with state.lock:
            ex = state.extractor
        if ex is None:
            continue
        event = ex.push(*sample)
        if event is None:
            continue
        with state.lock:
            event = event.model_copy(update={"seq": len(state.reps)})
            state.reps.append(event)
        _print_rep(event, args.target_rom)
        on_rep(state)


# ---- Uploading finished sets (standalone mode) ----------------------------------------------


def upload_set(state: LiveState, args) -> None:
    with state.lock:
        reps, started = list(state.reps), state.set_started_wall
    if not reps:
        return
    body = {
        "id": str(uuid.uuid4()),
        "started_at": (started or datetime.now(UTC)).isoformat(),
        "device_id": None,
        "source": "live",
        "reps_prescribed": args.reps,
        "events": [e.model_dump() for e in reps],
    }
    req = urllib.request.Request(
        f"{args.api}/sessions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {args.token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            score = json.loads(r.read())["session"]["form_score"]
        print(f"  Uploaded set ({len(reps)} reps, score {score:.0f}). Dashboard will update.")
    except (urllib.error.URLError, KeyError, ValueError) as e:
        print(f"  Upload failed ({e}). Is the backend running at {args.api}?")


def make_upload_hook(args):
    last_rep_wall = {"t": 0.0}

    def on_rep(state: LiveState):
        last_rep_wall["t"] = time.time()
        if len(state.reps) >= args.reps:
            upload_set(state, args)
            state.start_set()
            print(f"\nSet {state.set_id}: go ({args.reps} reps)", flush=True)

    def idle_watch(state: LiveState):
        # A set with fewer reps than prescribed is uploaded after a pause.
        while True:
            time.sleep(1)
            if state.reps and time.time() - last_rep_wall["t"] > args.idle_upload_s:
                print(f"  No reps for {args.idle_upload_s:.0f} s; ending the set early.")
                upload_set(state, args)
                state.start_set()
                print(f"\nSet {state.set_id}: go ({args.reps} reps)", flush=True)

    return on_rep, idle_watch


# ---- HTTP API for the patient app -----------------------------------------------------------


def make_handler(state: LiveState):
    class Handler(BaseHTTPRequestHandler):
        def _json(self, code: int, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            url = urlparse(self.path)
            if url.path == "/status":
                return self._json(200, state.status())
            if url.path == "/reps":
                q = parse_qs(url.query)
                set_id = int(q.get("set", ["0"])[0])
                after = int(q.get("after", ["-1"])[0])
                with state.lock:
                    if set_id != state.set_id:
                        return self._json(200, {"set_id": state.set_id, "reps": []})
                    reps = [e.model_dump() for e in state.reps if (e.seq or 0) > after]
                return self._json(200, {"set_id": set_id, "reps": reps})
            return self._json(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            path = urlparse(self.path).path
            if path == "/start":
                if not state.status()["calibrated"]:
                    return self._json(409, {"error": "not calibrated yet"})
                set_id = state.start_set()
                print(f"\nSet {set_id} started from the app.", flush=True)
                return self._json(200, {"set_id": set_id})
            if path == "/calibrate":
                with state.lock:
                    state.recalibrate_requested = True
                print("\nRecalibrating: stand still, arm hanging straight (3 s)...", flush=True)
                return self._json(200, {"ok": True})
            return self._json(404, {"error": "not found"})

        def log_message(self, *a):  # keep the terminal for rep output
            pass

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument(
        "target", type=Path, nargs="?", help="CSV the logger is writing, or a folder of them"
    )
    ap.add_argument("--ble", action="store_true", help="read the boards over Bluetooth instead")
    ap.add_argument("--save", type=Path, help="with --ble, also record the rows to this CSV")
    ap.add_argument("--port", type=int, default=8765, help="HTTP port for the app (default 8765)")
    ap.add_argument("--upload", action="store_true", help="upload each set to the backend")
    ap.add_argument("--api", default="http://localhost:8000", help="backend URL for --upload")
    ap.add_argument("--token", default="dev:patient-demo", help="auth token for --upload")
    ap.add_argument("--reps", type=int, default=10, help="reps per set (default 10)")
    ap.add_argument("--target-rom", type=float, default=130.0, help="target elbow angle")
    ap.add_argument("--idle-upload-s", type=float, default=15.0, help="end a short set after this")
    ap.add_argument(
        "--baseline", type=Path, help="calibrate from a baseline CSV instead of the first 3 s"
    )
    args = ap.parse_args()
    if args.ble == (args.target is not None):
        ap.error("give either a CSV/folder to follow, or --ble")
    if args.save and not args.ble:
        ap.error("--save only applies with --ble (the logger already saves its CSV)")

    state = LiveState()
    if args.baseline:
        cal = calibrate(load_imu_csv(args.baseline))
        state.calibration = cal
        print(f"Calibrated from {args.baseline}: elbow rest {cal.elbow_offset_deg:.1f} deg")

    on_rep = lambda s: None  # noqa: E731
    if args.upload:
        on_rep, idle_watch = make_upload_hook(args)
        threading.Thread(target=idle_watch, args=(state,), daemon=True).start()
        if state.calibration:
            state.start_set()

    server = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(
        f"Bridge listening on port {args.port} (app: EXPO_PUBLIC_BRIDGE_URL=http://<this-ip>:{args.port})"
    )

    if args.ble:
        from app.live.ble import ble_rows

        rows = ble_rows(save=args.save)
    else:
        rows = follow_rows(args.target)
    try:
        run_reader(state, rows, args, on_rep)
    except KeyboardInterrupt:
        if args.upload and state.reps:
            upload_set(state, args)
        print("\nStopped.")
    finally:
        rows.close()  # disconnects the boards / closes the files


if __name__ == "__main__":
    main()
