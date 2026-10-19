"""Binary rep-event layout sent by the hub over BLE (38 bytes, little-endian).

Source of truth for the layout in FIRMWARE_REP_FEATURES.md. The patient app's decoder
(apps/patient/src/device/ble.ts) is tested against vectors produced here.

offset  type  field
0       u16   seq                      notification counter, for duplicate detection
2       u16   rep_index                0-based within the set
4       u32   t_start_ms               from set start
8       u32   t_end_ms
12      f32   peak_elbow_deg
16      f32   min_elbow_deg
20      f32   upper_arm_tilt_dev_deg
24      f32   waist_tilt_dev_deg       NaN when there is no waist sensor
28      f32   forearm_peak_gyro_dps
32      f32   upper_arm_peak_gyro_dps
36      u16   packets_dropped          missing samples during the rep
"""

import math
import struct

from app.schemas import RepEvent

FORMAT = "<HHIIffffffH"
SIZE = struct.calcsize(FORMAT)
assert SIZE == 38


def pack(event: RepEvent) -> bytes:
    return struct.pack(
        FORMAT,
        (event.seq or 0) & 0xFFFF,
        event.rep_index,
        event.t_start_ms,
        event.t_end_ms,
        event.peak_elbow_deg,
        event.min_elbow_deg,
        event.upper_arm_tilt_dev_deg,
        math.nan if event.waist_tilt_dev_deg is None else event.waist_tilt_dev_deg,
        event.forearm_peak_gyro_dps,
        event.upper_arm_peak_gyro_dps,
        min(event.packets_dropped, 0xFFFF),
    )


def unpack(data: bytes) -> RepEvent:
    if len(data) != SIZE:
        raise ValueError(f"rep event must be {SIZE} bytes, got {len(data)}")
    (seq, idx, t0, t1, peak, low, upper, waist, fore_g, upper_g, dropped) = struct.unpack(
        FORMAT, data
    )

    def r(x: float) -> float:
        return round(x, 2)  # float32 -> readable value

    return RepEvent(
        seq=seq,
        rep_index=idx,
        t_start_ms=t0,
        t_end_ms=t1,
        peak_elbow_deg=r(peak),
        min_elbow_deg=r(low),
        upper_arm_tilt_dev_deg=r(upper),
        waist_tilt_dev_deg=None if math.isnan(waist) else r(waist),
        forearm_peak_gyro_dps=r(fore_g),
        upper_arm_peak_gyro_dps=r(upper_g),
        packets_dropped=dropped,
    )
