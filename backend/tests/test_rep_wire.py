import base64

import pytest

from app.datasource import rep_wire
from app.schemas import RepEvent

# P01 good-form rep 1. Same vector as apps/patient/src/device/repWire.test.ts and
# FIRMWARE_REP_FEATURES.md: a firmware implementation must produce exactly these bytes.
REP1 = RepEvent(
    seq=1,
    rep_index=1,
    t_start_ms=8980,
    t_end_ms=15079,
    peak_elbow_deg=133.0,
    min_elbow_deg=6.7,
    upper_arm_tilt_dev_deg=17.2,
    waist_tilt_dev_deg=9.7,
    forearm_peak_gyro_dps=103.8,
    upper_arm_peak_gyro_dps=97.4,
    packets_dropped=0,
)
REP1_HEX = "0100010014230000e73a0000000005436666d6409a99894133331b419a99cf42cdccc2420000"


def test_layout_is_38_bytes():
    assert rep_wire.SIZE == 38
    assert len(rep_wire.pack(REP1)) == 38


def test_reference_vector():
    assert rep_wire.pack(REP1).hex() == REP1_HEX
    assert base64.b64encode(rep_wire.pack(REP1)).decode() == (
        "AQABABQjAADnOgAAAAAFQ2Zm1kCamYlBMzMbQZqZz0LNzMJCAAA="
    )


def test_round_trip_and_missing_waist():
    assert rep_wire.unpack(rep_wire.pack(REP1)) == REP1
    no_waist = REP1.model_copy(update={"waist_tilt_dev_deg": None})
    assert rep_wire.unpack(rep_wire.pack(no_waist)).waist_tilt_dev_deg is None


def test_rejects_wrong_length():
    with pytest.raises(ValueError):
        rep_wire.unpack(b"\x00" * 37)
