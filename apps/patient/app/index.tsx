import { router, useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable, Switch, View } from "react-native";

import { useAuth } from "../src/auth/AuthContext";
import { BigButton, Card, Screen, StatusPill, T } from "../src/components/ui";
import { config } from "../src/config";
import { syncLabel } from "../src/copy";
import { setDevMode, useDevMode } from "../src/devMode";
import { isSetupDone } from "../src/device/pairing";
import { getBoards, isConnected } from "../src/sensors/boards";
import { listSessions } from "../src/storage/sessions";
import { useTheme } from "../src/theme";
import type { LocalSession } from "../src/types";

/** Home (FR-P-02): name, plan, one prominent Start button (UX-05). */
export default function Home() {
  const t = useTheme();
  const { me } = useAuth();
  const [last, setLast] = useState<LocalSession | null>(null);
  const devMode = useDevMode();

  useFocusEffect(
    useCallback(() => {
      listSessions(1).then((s) => setLast(s[0] ?? null));
    }, []),
  );

  const rx = me?.prescription;
  const start = async () => {
    if (!(await isSetupDone())) return router.push("/setup");
    // Sensors mode: go through the connection step (each sensor with a check or an X) unless all
    // three are already connected
    if (config.deviceMode === "sensors" && !isConnected(getBoards().getStatus())) return router.push("/setup?step=pair");
    router.push("/calibrate");
  };

  return (
    <Screen>
      <T variant="headline">Hi{me?.display_name ? `, ${me.display_name}` : ""}</T>
      <Card>
        <T variant="label" muted>Today's exercise</T>
        <T variant="title">Bicep curls</T>
        <T>
          {rx ? `${rx.limb === "left" ? "Left" : "Right"} arm · ${rx.reps_per_set} reps` : "10 reps"}
          {me?.program_week ? ` · Week ${me.program_week}` : ""}
        </T>
      </Card>

      <BigButton label="Start session" onPress={start} hint="Connects your sensors and starts a set" />

      {last && (
        <Pressable accessibilityRole="button" onPress={() => router.push(`/results/${last.id}`)}>
          <Card>
            <T variant="label" muted>Last session</T>
            <T variant="bodyLarge" weight="600">
              {new Date(last.startedAt).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" })}
            </T>
            <StatusPill tone={last.syncState === "synced" ? "good" : "neutral"} label={syncLabel[last.syncState]} />
          </Card>
        </Pressable>
      )}

      <BigButton label="See your progress" variant="secondary" onPress={() => router.push("/history")} />

      {config.deviceMode === "sensors" && (
        <BigButton
          label="Record data"
          variant="secondary"
          onPress={() => router.push("/record")}
          hint="Records the sensors' raw data to a CSV and counts reps"
        />
      )}

      <Card>
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: t.space.md }}>
          <View style={{ flex: 1 }}>
            <T weight="700">Developer mode</T>
            <T variant="label" muted>
              Skip calibration, save each session's raw data as a CSV, rename recordings
            </T>
          </View>
          <Switch value={devMode} onValueChange={(on) => void setDevMode(on)} accessibilityLabel="Developer mode" />
        </View>
      </Card>
    </Screen>
  );
}
