/**
 * Decoder for the hub's 38-byte rep-event notification (little-endian).
 * Layout: FIRMWARE_REP_FEATURES.md and backend/app/datasource/rep_wire.py (source of truth).
 *
 * offset 0 u16 seq | 2 u16 rep_index | 4 u32 t_start_ms | 8 u32 t_end_ms |
 * 12 f32 peak_elbow_deg | 16 f32 min_elbow_deg | 20 f32 upper_arm_tilt_dev_deg |
 * 24 f32 waist_tilt_dev_deg (NaN = no waist sensor) | 28 f32 forearm_peak_gyro_dps |
 * 32 f32 upper_arm_peak_gyro_dps | 36 u16 packets_dropped
 */
import type { RepEvent } from "../types";

export const REP_EVENT_SIZE = 38;

function base64ToView(b64: string): DataView {
  const bin = globalThis.atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new DataView(bytes.buffer);
}

const round2 = (x: number) => Math.round(x * 100) / 100; // float32 -> readable value

/** `b64` is the characteristic value as react-native-ble-plx delivers it. */
export function decodeRepEvent(b64: string): RepEvent {
  const v = base64ToView(b64);
  if (v.byteLength !== REP_EVENT_SIZE) {
    throw new Error(`rep event must be ${REP_EVENT_SIZE} bytes, got ${v.byteLength}`);
  }
  const waist = v.getFloat32(24, true);
  return {
    seq: v.getUint16(0, true),
    rep_index: v.getUint16(2, true),
    t_start_ms: v.getUint32(4, true),
    t_end_ms: v.getUint32(8, true),
    peak_elbow_deg: round2(v.getFloat32(12, true)),
    min_elbow_deg: round2(v.getFloat32(16, true)),
    upper_arm_tilt_dev_deg: round2(v.getFloat32(20, true)),
    waist_tilt_dev_deg: Number.isNaN(waist) ? null : round2(waist),
    forearm_peak_gyro_dps: round2(v.getFloat32(28, true)),
    upper_arm_peak_gyro_dps: round2(v.getFloat32(32, true)),
    packets_dropped: v.getUint16(36, true),
  };
}
