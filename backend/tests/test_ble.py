"""The bridge's Bluetooth path (app.live.ble) against simulated boards: each fake board has its
own clock offset and streams 100 Hz samples like imu_usb_timesync.ino, delivered the way BLE
does it: in batches at connection events, sometimes held up behind a backlog."""

import heapq
import math
import random
import threading
import time

import pytest

from app.live import ble

OFFSET_US = {"fore": 5e6, "bicep": 2e6, "waist": 9e6}  # each board booted at a different time
SAMPLE_US = 10_000  # 100 Hz
EVENT_US = 30_000  # connection interval


def constant(part):
    # Hanging (+y down) reads ay = -1 g; the forearm is held horizontal (elbow at 90 deg)
    return {
        "fore": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "bicep": [0.0, -1.0, 0.0, 0.0, 0.0, 0.0],
        "waist": [0.0, -1.0, 0.0, 1.5, 0.0, 0.0],
    }[part]


def wave(true_s):
    """The same motion seen by every board at the same true time: ~1 rad/s."""
    return [math.sin(true_s / 2 * math.pi), 0.0, 0.0, 0.0, 0.0, 0.0]


class FakeLink:
    values = staticmethod(lambda part, true_s: constant(part))
    max_backlog_us = {"fore": 0, "bicep": 0, "waist": 0}

    def __init__(self, _ble, name, _device):
        self.name = name
        self.part = name.removeprefix(ble.BLE_PREFIX)
        self.heap: list = []  # (laptop delivery us, seq, line)
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.phase_us = random.Random(name).uniform(0, EVENT_US)  # events vs. samples

    def connect(self):
        threading.Thread(target=self._stream, daemon=True).start()

    def _stream(self):
        rng = random.Random(self.part)
        seq, last_deliver = 0, 0.0
        next_us = ble.now_us()
        while not self.closed.is_set():
            true_us = next_us
            board_us = int(true_us - OFFSET_US[self.part])
            v = ",".join(str(x) for x in self.values(self.part, true_us / 1e6))
            line = f"D,{self.part},{board_us},{v}".encode()
            # Sent at the next connection event, sometimes held back behind a backlog, in order
            event = math.ceil((true_us - self.phase_us) / EVENT_US) * EVENT_US + self.phase_us
            backlog = self.max_backlog_us[self.part] * (rng.random() if rng.random() < 0.7 else 0)
            deliver = max(last_deliver, event + backlog)
            last_deliver = deliver
            with self.lock:
                heapq.heappush(self.heap, (deliver, seq, line))
            seq += 1
            next_us += SAMPLE_US
            time.sleep(max(0.0, (next_us - ble.now_us()) / 1e6))

    def read_line(self):
        deadline = ble.now_us() + 500_000
        while ble.now_us() < deadline:
            with self.lock:
                if self.heap and self.heap[0][0] <= ble.now_us():
                    return heapq.heappop(self.heap)[2], ble.now_us()
            time.sleep(0.001)
        return b"", ble.now_us()

    def flush_input(self):
        pass

    def close(self):
        self.closed.set()


@pytest.fixture
def fake_boards(monkeypatch):
    names = [ble.BLE_PREFIX + n for n in ble.NAMES]
    monkeypatch.setattr(ble, "find_boards", lambda _ble: [(n, None) for n in names])
    monkeypatch.setattr(ble, "BleLink", FakeLink)
    monkeypatch.setattr(FakeLink, "values", staticmethod(lambda part, true_s: constant(part)))
    monkeypatch.setattr(FakeLink, "max_backlog_us", {"fore": 0, "bicep": 0, "waist": 0})
    return FakeLink


def test_rows_line_up_all_three_boards(fake_boards, tmp_path):
    save = tmp_path / "rec.csv"
    rows = ble.ble_rows(save=save)
    got = [next(rows) for _ in range(50)]
    rows.close()

    assert list(got[0]) == ble.HEADER
    ts = [r["t_s"] for r in got]
    assert ts[0] == 0.0
    assert all(b > a for a, b in zip(ts, ts[1:], strict=False))
    assert 0.4 < ts[-1] < 0.6  # 100 Hz
    for r in got:
        for part in ble.NAMES:
            assert [r[f"{part}_{f}"] for f in ble.FIELDS] == pytest.approx(constant(part), abs=1e-3)
        assert r["elbow_deg"] == pytest.approx(90.0, abs=0.1)

    lines = save.read_text().splitlines()
    assert lines[0] == ",".join(ble.HEADER)
    assert len(lines) >= 50


def test_boards_stay_aligned_when_one_link_is_backlogged(fake_boards):
    """macOS starves some connections: their samples arrive up to ~100 ms late, by a varying
    amount. The boards must still line up to about one sample period: the quickest sample of a
    board reaches the laptop 0-10 ms after it was taken, depending on where the 100 Hz samples
    fall between connection events, and that part can't be measured from the laptop."""
    fake_boards.values = staticmethod(lambda part, true_s: wave(true_s))
    fake_boards.max_backlog_us = {"fore": 0, "bicep": 80_000, "waist": 40_000}

    rows = ble.ble_rows()
    got = [next(rows) for _ in range(300)]
    rows.close()

    # The same wave, changing at up to 1.57/s: 0.02 apart is ~13 ms of misalignment
    for part in ("bicep", "waist"):
        worst = max(abs(r["fore_ax"] - r[f"{part}_ax"]) for r in got)
        assert worst < 0.02, f"{part} is off by up to {worst / 1.57 * 1000:.0f} ms"


def test_bridge_reads_ble_rows(fake_boards):
    """The rows have what the bridge's sampler expects."""
    from app.live.bridge import _sample

    rows = ble.ble_rows()
    t, fore_acc, upper_acc, waist_acc, fore_gyro, upper_gyro = _sample(next(rows))
    rows.close()
    assert fore_acc == pytest.approx((1.0, 0.0, 0.0))
    assert upper_acc == pytest.approx((0.0, -1.0, 0.0))
    assert waist_acc == pytest.approx((0.0, -1.0, 0.0))
