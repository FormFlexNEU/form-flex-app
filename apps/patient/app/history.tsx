import { router, useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable, View } from "react-native";

import { Card, Screen, StatusPill, T, Tone } from "../src/components/ui";
import { listSessions } from "../src/storage/sessions";
import { useTheme } from "../src/theme";
import type { LocalSession } from "../src/types";

type Trend = { label: string; tone: Tone };

/** Mirrors backend trend: recent sessions vs the ones before, 5% steady band. */
function trendOf(sessions: LocalSession[]): Trend | null {
  if (sessions.length < 4) return null;
  const mean = (xs: LocalSession[]) => xs.reduce((a, s) => a + s.result.formScore, 0) / xs.length;
  const recent = mean(sessions.slice(0, 3));
  const prior = mean(sessions.slice(3, 6));
  const pct = ((recent - prior) / prior) * 100;
  if (pct > 5) return { label: "Improving", tone: "good" };
  if (pct < -5) return { label: "Slipping a little", tone: "warn" };
  return { label: "Steady", tone: "neutral" };
}

/** Recent sessions + simple trend (FR-P-10); tap for detail (FR-P-12). */
export default function History() {
  const t = useTheme();
  const [sessions, setSessions] = useState<LocalSession[]>([]);

  useFocusEffect(
    useCallback(() => {
      listSessions(30).then(setSessions);
    }, []),
  );

  const trend = trendOf(sessions);

  return (
    <Screen>
      {trend && (
        <Card>
          <T variant="label" muted>Your form lately</T>
          <StatusPill tone={trend.tone} label={trend.label} />
        </Card>
      )}
      {sessions.length === 0 && <T muted>No sessions yet. Your results will show up here.</T>}
      {sessions.map((s) => (
        <Pressable key={s.id} accessibilityRole="button" onPress={() => router.push(`/results/${s.id}`)}>
          <Card style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
            <View style={{ gap: t.space.xs }}>
              <T weight="600">
                {new Date(s.startedAt).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}
              </T>
              <T muted>{s.result.reps.length} reps</T>
            </View>
            <View style={{ alignItems: "flex-end" }}>
              <T variant="label" muted>Form</T>
              <T variant="title">{Math.round(s.result.formScore)}</T>
            </View>
          </Card>
        </Pressable>
      ))}
    </Screen>
  );
}
