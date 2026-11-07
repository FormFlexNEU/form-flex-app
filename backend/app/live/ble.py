"""The three boards over Bluetooth, clock-synced, as rows like the USB logger's CSV.

Used by the bridge's --ble mode, so no logger or CSV is needed in between. Ported from the --ble
path of imu_logger_timesync.py (form-flex-firmware): same BLE service, same lining-up of the
bicep and waist boards onto each forearm sample. The UUIDs must match imu_usb_timesync.ino.

The clock sync is different from the logger's: it uses the arrival times of the data itself
instead of pings (see Board). If a board drops out it reconnects on its own; rows from the gap
are left out (t_s jumps), never filled in.
"""

import asyncio
import csv
import math
import queue
import statistics
import threading
import time
from collections import deque
from collections.abc import Iterator
from pathlib import Path

NAMES = ["fore", "bicep", "waist"]
FIELDS = ["ax", "ay", "az", "gx", "gy", "gz"]
HEADER = (
    ["label", "t_s"]
    + [f"{n}_{f}" for n in NAMES for f in FIELDS]
    + ["fore_tilt", "bicep_tilt", "waist_tilt", "elbow_deg"]
)
SYNC_WINDOW_S = 40  # seconds of arrivals the clock offset is taken from (see Board)
WARMUP_S = 3  # seconds of data needed per board before rows start
MAX_GAP_S = 0.1  # a bigger hole in a board's data is a dropout: don't interpolate across it

BLE_PREFIX = "FormFlex-"  # boards advertise as FormFlex-fore etc.
SERVICE_UUID = "7a5b1001-4f6f-4d6f-9e7a-464f4c455800"
DATA_UUID = "7a5b1002-4f6f-4d6f-9e7a-464f4c455800"  # board -> laptop: D lines


def now_us() -> float:
    return time.perf_counter_ns() / 1000.0


def tilt_from_down(ax: float, ay: float, az: float) -> float:
    """Segment angle from hanging (sensor +y pointing down): 0 = down, 90 = horizontal."""
    return math.degrees(math.atan2(math.hypot(ax, az), -ay))


# ---- Bluetooth connections ------------------------------------------------------------------


class BleLoop:
    """bleak is asyncio-based; all BLE work runs on one event loop in a background thread."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def run(self, coro, timeout=None):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)


async def _scan(seconds: float):
    from bleak import BleakScanner

    found = await BleakScanner.discover(
        timeout=seconds, return_adv=True, service_uuids=[SERVICE_UUID]
    )
    return [
        (adv.local_name or device.name, device)
        for device, adv in found.values()
        if SERVICE_UUID in [u.lower() for u in adv.service_uuids]
    ]


def find_boards(ble: BleLoop, scan_s: float = 5.0, tries: int = 4):
    """Exactly one FormFlex-fore, -bicep and -waist, as (name, device). Exits if not found."""
    from bleak.exc import BleakError

    wanted = [BLE_PREFIX + n for n in NAMES]
    for _ in range(tries):
        print(f"Scanning for Bluetooth boards ({scan_s:.0f} s)...", flush=True)
        try:
            boards = ble.run(_scan(scan_s))
        except BleakError as e:
            raise SystemExit(
                f"Bluetooth isn't available ({e}). Turn Bluetooth on. On a Mac, also allow your "
                "terminal app under System Settings > Privacy & Security > Bluetooth."
            ) from e
        names = [name for name, _ in boards]
        doubles = sorted({n for n in names if n in wanted and names.count(n) > 1})
        if doubles:
            raise SystemExit(
                f"More than one board is advertising as {doubles}. "
                "Switch off the other set of sensors and try again."
            )
        if all(n in names for n in wanted):
            return [(n, d) for n, d in boards if n in wanted]
        missing = [n for n in wanted if n not in names]
        print(f"  not found yet: {missing}" + (f"  (saw: {names})" if names else ""))
    raise SystemExit(
        "Could not find all three boards. Check that they're powered on, flashed with the BLE "
        "version of imu_usb_timesync.ino, and not connected to another computer."
    )


class BleLink:
    """One board over Bluetooth. Lines arrive as notifications on DATA, possibly split across
    packets, so bytes are collected until a newline. Reconnects in the background if the
    connection drops."""

    def __init__(self, ble: BleLoop, name: str, device):
        self.ble = ble
        self.name = name
        self.device = device
        self.lines: queue.Queue = queue.Queue()  # (line bytes, laptop arrival time)
        self.partial = b""
        self.client = None
        self.connected = False
        self.closing = False
        self.reconnecting = False
        self.reconnect_task = None  # asyncio only weakly references tasks: keep this one

    def connect(self):
        err = None
        for _ in range(3):
            try:
                self.ble.run(asyncio.wait_for(self._connect(), timeout=20))
                return
            except Exception as e:
                err = e
                print(f"  couldn't connect to {self.name} ({e!r}), retrying...")
        raise SystemExit(f"Could not connect to {self.name}: {err!r}")

    async def _connect(self):
        from bleak import BleakClient

        # bleak's own timeout (15 s) is shorter than the wait_for() around this (20 s), so a
        # slow attempt is cleaned up by bleak instead of finishing later unseen
        client = BleakClient(self.device, disconnected_callback=self._on_disconnect, timeout=15)
        await client.connect()
        try:
            self.partial = b""
            await client.start_notify(DATA_UUID, lambda _c, d: self._on_bytes(d))
        except BaseException:
            await client.disconnect()
            raise
        self.client = client
        if not client.is_connected:  # dropped during setup, before we were watching
            raise ConnectionError("disconnected during setup")
        self.connected = True

    def _on_bytes(self, data: bytearray):
        t_recv = now_us()  # first: the clock sync is built on arrival times
        *complete, rest = (self.partial + bytes(data)).split(b"\n")
        for line in complete:
            self.lines.put((line, t_recv))
        self.partial = rest[-512:]  # a line is ~60 bytes; never let junk grow

    def _on_disconnect(self, client):
        if client is not self.client:
            return  # an old or half-made connection, not the live one
        self.connected = False
        if self.closing or self.reconnecting:
            return
        self.reconnecting = True
        print(f"\n# lost Bluetooth connection to {self.name}, reconnecting...", flush=True)
        self.reconnect_task = self.ble.submit(self._reconnect())

    async def _reconnect(self):
        from bleak import BleakScanner

        try:
            while not self.closing:
                try:
                    found = await BleakScanner.find_device_by_address(
                        self.device.address, timeout=5
                    )
                    if found is not None:
                        self.device = found
                    await asyncio.wait_for(self._connect(), timeout=20)
                    print(f"\n# reconnected to {self.name}", flush=True)
                    return
                except Exception:
                    await asyncio.sleep(1)
        finally:
            self.reconnecting = False

    def read_line(self) -> tuple[bytes, float]:
        """One line and its arrival time, or b"" after 0.5 s with nothing."""
        try:
            return self.lines.get(timeout=0.5)
        except queue.Empty:
            return b"", now_us()

    def flush_input(self):
        while not self.lines.empty():
            self.lines.get_nowait()

    def close(self):
        self.closing = True
        if self.client is not None:
            try:
                self.ble.run(self.client.disconnect(), timeout=5)
            except Exception:
                pass


# ---- Clock sync -----------------------------------------------------------------------------


class Board:
    """One board's link, clock offset (board time -> laptop time) and samples not yet used.

    Every sample carries the board's clock and gets the laptop's clock when it arrives, so
    arrival - board time = clock offset + delay over the air. The delay is never negative, and
    some samples (the last one in before a packet goes out) get through with almost none, so
    the smallest arrival - board time over the last SYNC_WINDOW_S is the offset. Each board's
    floor is the same few ms of Bluetooth stack delay, which cancels out when lining boards up.
    How close a board's quickest sample gets to the floor cycles every ~20 s (it depends on where
    its sends fall between connection events), hence the long window. Measured on the real
    boards: the three line up within ~1.5 ms once each has seen a full cycle (~30 s), ~8 ms
    before that.

    Pings (what the USB logger uses) don't work well here: when macOS juggles three connections,
    pings to the board can sit for 100+ ms while replies come straight back, and the midpoint
    guess is then off by tens of ms.
    """

    def __init__(self, link: BleLink):
        self.link = link
        self.name: str | None = None  # learned from the board's messages
        self.lock = threading.RLock()
        self.floor: deque = deque()  # (board second, smallest arrival - board us that second)
        self.fit: tuple[float, float] | None = None  # laptop_us = a + b * board_us
        self.err_ms: float | None = None  # how far a typical second's best sample is off the floor
        self.samples: deque = deque()  # (board us, [ax, ay, az, gx, gy, gz])
        self.last_us = -1

    def _track_offset(self, board_us: int, t_recv: float):
        sec, d = int(board_us // 1_000_000), t_recv - board_us
        if self.floor and self.floor[-1][0] == sec:
            if d < self.floor[-1][1]:
                self.floor[-1] = (sec, d)
            return
        # A new second: the previous one is complete, so update the offset
        if len(self.floor) >= WARMUP_S:
            done = list(self.floor)
            offset = min(v for _, v in done)
            self.fit = (offset, 1.0)  # board crystals are within ~30 ppm: no need to fit a rate
            self.err_ms = statistics.median(v - offset for _, v in done) / 1000
        self.floor.append((sec, d))
        while sec - self.floor[0][0] > SYNC_WINDOW_S:
            self.floor.popleft()

    def to_laptop(self, board_us: float) -> float:
        with self.lock:
            a, b = self.fit
            return a + b * board_us

    def ready(self) -> bool:
        with self.lock:
            return self.fit is not None

    def add_sample(self, board_us: int, vals: list[float], t_recv: float):
        with self.lock:
            # The board clock only counts up; a jump back means it rebooted. Start syncing over.
            if board_us < self.last_us - 1e6:
                print(f"\n# {self.name} rebooted, re-syncing", flush=True)
                self.floor.clear()
                self.samples.clear()
                self.fit = None
            self.last_us = board_us
            self.samples.append((board_us, vals))
            self._track_offset(board_us, t_recv)


def _read_lines(board: Board, stop: threading.Event):
    """One thread per board. Lines: "D,fore,<us>,ax,ay,az,gx,gy,gz" or "#..." for a human."""
    while not stop.is_set():
        raw, t_recv = board.link.read_line()
        line = raw.decode(errors="ignore").strip()
        if not line:
            continue
        if line.startswith("#"):
            print(f"\n[{board.link.name}] {line}", flush=True)
            continue
        parts = line.split(",")
        if parts[0] != "D" or len(parts) != 9:
            continue
        try:
            board.name = parts[1]
            board.add_sample(int(parts[2]), [float(x) for x in parts[3:]], t_recv)
        except ValueError:
            continue  # garbled line


def _interpolate(board: Board, t: float):
    """This board's values at laptop time t: ('ok', vals), ('wait', None) if they haven't
    arrived yet, or ('skip', None) if there's no data for that moment (too early, or a dropout)."""
    with board.lock:
        if board.fit is None:  # just rebooted, not synced again yet
            return "wait", None
        s = board.samples
        while len(s) >= 2 and board.to_laptop(s[1][0]) <= t:
            s.popleft()
        if not s:
            return "wait", None
        t0 = board.to_laptop(s[0][0])
        if t0 > t:
            return "skip", None
        if len(s) < 2:
            return "wait", None
        t1 = board.to_laptop(s[1][0])
        if t1 - t0 > MAX_GAP_S * 1e6:
            return "skip", None
        w = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
        return "ok", [a + w * (b - a) for a, b in zip(s[0][1], s[1][1], strict=True)]


# ---- Rows -----------------------------------------------------------------------------------


def ble_rows(save: Path | None = None, label: str = "live") -> Iterator[dict]:
    """Connect to all three boards and yield one row per forearm sample (100 Hz), with the same
    columns as the logger's CSV. With `save`, the rows are also written to that CSV."""
    ble = BleLoop()
    boards: list[Board] = []
    stop = threading.Event()
    out = None
    try:
        for name, device in find_boards(ble):
            print(f"Connecting to {name}...", flush=True)
            link = BleLink(ble, name, device)
            link.connect()  # one at a time: some Bluetooth stacks get confused otherwise
            boards.append(Board(link))
        for b in boards:
            b.link.flush_input()
            threading.Thread(target=_read_lines, args=(b, stop), daemon=True).start()

        print("Syncing clocks...", flush=True)
        t_nag = time.time()
        while not all(b.ready() and b.name for b in boards):
            time.sleep(0.1)
            if time.time() - t_nag > 15:
                missing = [b.link.name for b in boards if not (b.ready() and b.name)]
                print(f"Still no sync from {missing}. Is the BLE sketch uploaded?", flush=True)
                t_nag = time.time()
        by_name = {b.name: b for b in boards}
        if sorted(by_name) != sorted(NAMES):
            raise SystemExit(
                f"Expected boards {NAMES}, got {list(by_name)}. Check BODY_PART on each board."
            )
        fore, bicep, waist = (by_name[n] for n in NAMES)
        # Typical delay of each second's quickest sample over the floor: small = a steady link
        print(
            "Synced (link jitter): " + ", ".join(f"{b.name} {b.err_ms:.1f} ms" for b in boards),
            flush=True,
        )

        if save:
            save.parent.mkdir(parents=True, exist_ok=True)
            out = open(save, "w", newline="")  # closed in finally
            writer = csv.writer(out)
            writer.writerow(HEADER)
            print(f"Saving to {save}", flush=True)

        t_first = None
        last_flush = 0.0
        while True:
            # Oldest forearm sample not yet used, in laptop time (inside the lock: a reboot or
            # reconnect can reset the clock fit at any moment)
            with fore.lock:
                item = fore.samples[0] if fore.samples and fore.fit else None
                if item:
                    t = fore.to_laptop(item[0])
            if item is None or bicep.fit is None or waist.fit is None:
                time.sleep(0.002)
                continue

            sb, b_vals = _interpolate(bicep, t)
            sw, w_vals = _interpolate(waist, t)
            if "wait" in (sb, sw) and "skip" not in (sb, sw):
                time.sleep(0.002)  # another board's data is still in transit
                continue
            with fore.lock:
                if fore.samples and fore.samples[0] is item:
                    fore.samples.popleft()
            if "skip" in (sb, sw):
                continue

            if t_first is None:
                t_first = t
            f_vals = item[1]
            b_vals = [round(x, 3) for x in b_vals]
            w_vals = [round(x, 3) for x in w_vals]
            tilts = [tilt_from_down(*v[:3]) for v in (f_vals, b_vals, w_vals)]
            row = (
                [label, round((t - t_first) / 1e6, 4), *f_vals, *b_vals, *w_vals]
                + [round(x, 2) for x in tilts]
                + [round(tilts[0] - tilts[1], 2)]
            )
            if out:
                writer.writerow(row)
                if time.time() - last_flush > 1:
                    last_flush = time.time()
                    out.flush()
            yield dict(zip(HEADER, row, strict=True))
    finally:
        stop.set()
        for b in boards:
            b.link.close()
        if out:
            out.close()
            print(f"Saved {save}")
