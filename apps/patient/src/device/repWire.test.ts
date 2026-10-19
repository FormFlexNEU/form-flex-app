import { decodeRepEvent } from "./repWire";

// Test vectors from backend/app/datasource/rep_wire.py (P01 good-form rep 1), also listed in
// FIRMWARE_REP_FEATURES.md. backend/tests/test_rep_wire.py checks the same bytes.
const REP1 = "AQABABQjAADnOgAAAAAFQ2Zm1kCamYlBMzMbQZqZz0LNzMJCAAA=";
const REP1_NO_WAIST = "AQABABQjAADnOgAAAAAFQ2Zm1kCamYlBAADAf5qZz0LNzMJCAAA=";

test("decodes the reference vector", () => {
  expect(decodeRepEvent(REP1)).toEqual({
    seq: 1,
    rep_index: 1,
    t_start_ms: 8980,
    t_end_ms: 15079,
    peak_elbow_deg: 133,
    min_elbow_deg: 6.7,
    upper_arm_tilt_dev_deg: 17.2,
    waist_tilt_dev_deg: 9.7,
    forearm_peak_gyro_dps: 103.8,
    upper_arm_peak_gyro_dps: 97.4,
    packets_dropped: 0,
  });
});

test("NaN waist means no waist sensor", () => {
  expect(decodeRepEvent(REP1_NO_WAIST).waist_tilt_dev_deg).toBeNull();
});

test("rejects wrong length", () => {
  expect(() => decodeRepEvent("AQAB")).toThrow(/38 bytes/);
});
