import * as Haptics from "expo-haptics";
import { useKeepAwake } from "expo-keep-awake";
import { router, useFocusEffect } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { Pressable, TextInput, View } from "react-native";

import { useAuth } from "../src/auth/AuthContext";
import { BigButton, Card, Screen, StatusPill, T } from "../src/components/ui";
import { faultLabel } from "../src/copy";
import { useDevMode } from "../src/devMode";
import { scoreRep } from "../src/scoring/score";
import { BoardsStatus, getBoards, isConnected } from "../src/sensors/boards";
import { listRecordings, Recorder, RecorderState, Recording } from "../src/sensors/recordings";
import { SensorList } from "../src/sensors/SensorList";
import { useTheme } from "../src/theme";
import type { RepEvent } from "../src/types";

const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/** Data collection: record the three boards' raw data to a CSV, with reps counted live. */
export default function Record() {
  useKeepAwake();
  const t = useTheme();
  const { me } = useAuth();
  const target = me?.prescription?.target_rom_deg ?? 130;
  const devMode = useDevMode();
  const boards = getBoards();
  const [status, setStatus] = useState<BoardsStatus>(boards.getStatus());
  const [label, setLabel] = useState("good_form");
  const [rec, setRec] = useState<RecorderState | null>(null);
  const [lastRep, setLastRep] = useState<RepEvent | null>(null);
  const [saved, setSaved] = useState<Recording[]>([]);
  const [busy, setBusy] = useState(false);
  const recorder = useRef<Recorder | null>(null);

  useEffect(() => boards.onStatus(setStatus), [boards]);
  useEffect(() => {
    boards.connect().catch(() => undefined); // errors show up in status.error
    return () => void recorder.current?.stop();
  }, [boards]);
  useFocusEffect(
    useCallback(() => {
      void listRecordings().then(setSaved);
    }, []),
  );

  const ready = isConnected(status) && status.synced;

  function start() {
    setLastRep(null);
    recorder.current = new Recorder(label, setRec, (e) => {
      setLastRep(e);
      const faults = scoreRep(e, target).faults;
      void Haptics.notificationAsync(
        faults.length ? Haptics.NotificationFeedbackType.Warning : Haptics.NotificationFeedbackType.Success,
      );
    });
    setRec({ rows: 0, durationS: 0, calibrated: false, calibrationError: null, reps: [] });
  }

  async function stop() {
    setBusy(true);
    const done = await recorder.current!.stop();
    recorder.current = null;
    setRec(null);
    setBusy(false);
    router.push(`/recording/${done.id}`);
  }

  const last = lastRep ? scoreRep(lastRep, target) : null;

  return (
    <Screen>
      <SensorList status={status} onRetry={() => boards.connect().catch(() => undefined)} />

      {!rec ? (
        <>
          <View style={{ gap: t.space.xs }}>
            <T variant="label" muted>Label (e.g. P02_swing, baseline)</T>
            <TextInput
              value={label}
              onChangeText={setLabel}
              autoCapitalize="none"
              autoCorrect={false}
              accessibilityLabel="Recording label"
              style={{
                minHeight: t.minTouch,
                borderWidth: 2,
                borderColor: t.colors.border,
                borderRadius: t.radius.md,
                paddingHorizontal: t.space.md,
                fontSize: t.type.bodyLarge,
                color: t.colors.text,
                backgroundColor: t.colors.surface,
              }}
            />
          </View>
          <BigButton label="Start recording" onPress={start} disabled={!ready} hint="Stand still for the first 3 seconds" />

          {saved.length > 0 && <T variant="title">Recordings</T>}
          {saved.map((r) => (
            <Pressable key={r.id} accessibilityRole="button" onPress={() => router.push(`/recording/${r.id}`)}>
              <Card>
                <T variant="bodyLarge" weight="600">{r.label}</T>
                <T muted>
                  {new Date(r.startedAt).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
                  {` · ${clock(r.durationS)} · ${r.reps.length} reps`}
                </T>
              </Card>
            </Pressable>
          ))}
        </>
      ) : (
        <>
          <Card>
            <T variant="label" muted>Recording "{label}"</T>
            <T variant="title">{clock(rec.durationS)}</T>
            <T muted>{rec.rows.toLocaleString()} rows saved</T>
          </Card>

          {!rec.calibrated ? (
            <Card style={{ backgroundColor: t.colors.warnSurface }}>
              <T weight="700">Stand still, arm hanging straight, palm forward</T>
              <T>Hold for 3 seconds. Reps are counted once this passes.</T>
              {rec.calibrationError && <T color={t.colors.warn}>Not yet: {rec.calibrationError}. Trying again…</T>}
              {devMode && (
                <BigButton
                  label="Skip calibration (dev)"
                  variant="secondary"
                  onPress={() => recorder.current?.skipCalibration()}
                  hint="Counts reps with default rest angles"
                />
              )}
            </Card>
          ) : (
            <View style={{ alignItems: "center", gap: t.space.sm }}>
              <T variant="label" muted>Reps</T>
              <T variant="metric" style={{ fontSize: 96, lineHeight: 104 }} accessibilityLiveRegion="polite">
                {rec.reps.length}
              </T>
              <View style={{ minHeight: 56 }}>
                {last &&
                  (last.faults.length === 0 ? (
                    <StatusPill tone="good" label={`Good rep · ${lastRep!.peak_elbow_deg.toFixed(0)}°`} />
                  ) : (
                    <StatusPill tone="bad" label={faultLabel(last.faults[0])} />
                  ))}
              </View>
            </View>
          )}

          <BigButton label="Stop and save" onPress={stop} busy={busy} />
          <BigButton label="Recalibrate" variant="secondary" onPress={() => recorder.current?.recalibrate()} />
        </>
      )}
    </Screen>
  );
}
