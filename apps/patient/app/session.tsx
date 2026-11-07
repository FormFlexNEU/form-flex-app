import * as Crypto from "expo-crypto";
import * as Haptics from "expo-haptics";
import { useKeepAwake } from "expo-keep-awake";
import { router } from "expo-router";
import { useEffect, useMemo, useRef, useState } from "react";
import { View } from "react-native";

import { useAuth } from "../src/auth/AuthContext";
import { BigButton, Card, Screen, StatusPill, T } from "../src/components/ui";
import { faultLabel } from "../src/copy";
import { isDevMode } from "../src/devMode";
import { DeviceStatus, getDeviceLink, initialStatus } from "../src/device";
import type { SensorsLink } from "../src/device/sensors";
import { Recorder } from "../src/sensors/recordings";
import { ruleTip, scoreRep, scoreSession } from "../src/scoring/score";
import { saveSession } from "../src/storage/sessions";
import { syncNow } from "../src/sync/sync";
import { useTheme } from "../src/theme";
import type { RepEvent } from "../src/types";

/** Live set: rep count (FR-P-05), per-rep feedback (FR-P-06), screen awake (FR-P-18),
 * connection loss handling (FR-P-11). */
export default function Session() {
  useKeepAwake();
  const t = useTheme();
  const { me } = useAuth();
  const link = getDeviceLink();
  const target = me?.prescription?.target_rom_deg ?? 130;
  const prescribed = me?.prescription?.reps_per_set ?? 10;

  const [events, setEvents] = useState<RepEvent[]>([]);
  const [status, setStatus] = useState<DeviceStatus>(initialStatus);
  const [finishing, setFinishing] = useState(false);
  const startedAt = useRef(new Date().toISOString());
  const sessionId = useRef(Crypto.randomUUID());
  // Dev mode with the sensors: also save the set's raw data as a recording (CSV)
  const recorder = useRef<Recorder | null>(null);

  useEffect(() => {
    const offStatus = link.onStatus(setStatus);
    const offRep = link.onRep((e) => {
      setEvents((prev) => (prev.some((p) => p.rep_index === e.rep_index) ? prev : [...prev, e]));
      const faults = scoreRep(e, target).faults;
      void Haptics.notificationAsync(
        faults.length ? Haptics.NotificationFeedbackType.Warning : Haptics.NotificationFeedbackType.Success,
      );
    });
    if (isDevMode() && link.mode === "sensors") {
      const noop = () => undefined;
      recorder.current = new Recorder("session", noop, noop, (link as SensorsLink).calibration());
    }
    void link.startSet();
    return () => {
      offStatus();
      offRep();
      void link.stopSet();
      void recorder.current?.stop(); // left without finishing: keep what was recorded
      recorder.current = null;
    };
  }, [link, target]);

  const last = useMemo(() => (events.length ? scoreRep(events[events.length - 1], target) : null), [events, target]);

  useEffect(() => {
    if (events.length >= prescribed && !finishing) void finish();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events.length]);

  async function finish() {
    setFinishing(true);
    await link.stopSet();
    const recording = recorder.current ? await recorder.current.stop() : null;
    recorder.current = null;
    if (events.length === 0) {
      router.replace(recording ? `/recording/${recording.id}` : "/");
      return;
    }
    const result = scoreSession(events, target);
    await saveSession({
      id: sessionId.current,
      startedAt: startedAt.current,
      deviceId: link.deviceId(),
      source: link.mode === "simulator" ? "mock" : "live",
      repsPrescribed: prescribed,
      events,
      result,
      tip: { text: ruleTip(result.mostCommonFault), source: "rule" },
      syncState: "pending",
      attempts: 0,
    });
    void syncNow();
    router.replace(`/results/${sessionId.current}${recording ? `?recording=${recording.id}` : ""}`);
  }

  const disconnected = status.hub !== "connected";

  return (
    <Screen scroll={false}>
      {disconnected && (
        <Card style={{ backgroundColor: t.colors.warnSurface }}>
          <T weight="700" color={t.colors.warn}>! Sensors disconnected</T>
          <T>Your reps so far are saved. Keep the hub close; we are reconnecting.</T>
        </Card>
      )}

      <View style={{ alignItems: "center", gap: t.space.sm, paddingVertical: t.space.xl }}>
        <T variant="label" muted>Reps</T>
        <T
          variant="metric"
          style={{ fontSize: 96, lineHeight: 104 }}
          accessibilityLabel={`${events.length} of ${prescribed} reps`}
          accessibilityLiveRegion="polite"
        >
          {events.length}
        </T>
        <T variant="bodyLarge" muted>of {prescribed}</T>
      </View>

      <View style={{ alignItems: "center", minHeight: 56 }}>
        {last &&
          (last.faults.length === 0 ? (
            <StatusPill tone="good" label="Good rep" />
          ) : (
            <StatusPill tone="bad" label={faultLabel(last.faults[0])} />
          ))}
      </View>

      <View style={{ flex: 1 }} />
      <BigButton label="Finish" variant="secondary" onPress={finish} busy={finishing} />
    </Screen>
  );
}
