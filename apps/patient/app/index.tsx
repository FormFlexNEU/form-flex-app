import { router, useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable } from "react-native";

import { useAuth } from "../src/auth/AuthContext";
import { BigButton, Card, Screen, StatusPill, T } from "../src/components/ui";
import { syncLabel } from "../src/copy";
import { isSetupDone } from "../src/device/pairing";
import { listSessions } from "../src/storage/sessions";
import { useTheme } from "../src/theme";
import type { LocalSession } from "../src/types";

/** Home (FR-P-02): name, plan, one prominent Start button (UX-05). */
export default function Home() {
  const t = useTheme();
  const { me } = useAuth();
  const [last, setLast] = useState<LocalSession | null>(null);

  useFocusEffect(
    useCallback(() => {
      listSessions(1).then((s) => setLast(s[0] ?? null));
    }, []),
  );

  const rx = me?.prescription;
  const start = async () => router.push((await isSetupDone()) ? "/calibrate" : "/setup");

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
    </Screen>
  );
}
