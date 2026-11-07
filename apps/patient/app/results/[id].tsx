import { router, useLocalSearchParams } from "expo-router";
import { useEffect, useState } from "react";
import { View } from "react-native";

import { BigButton, Card, Screen, StatusPill, T } from "../../src/components/ui";
import { faultLabel, syncLabel } from "../../src/copy";
import { RecordingFileCard } from "../../src/sensors/RecordingFileCard";
import { getRecording, Recording } from "../../src/sensors/recordings";
import { headline } from "../../src/scoring/score";
import { getSession } from "../../src/storage/sessions";
import { onSyncChange } from "../../src/sync/sync";
import { useTheme } from "../../src/theme";
import type { LocalSession } from "../../src/types";

/** Results (FR-P-07..09, UX-13): headline first, then numbers, rep-by-rep, one tip. */
export default function Results() {
  const t = useTheme();
  const { id, recording } = useLocalSearchParams<{ id: string; recording?: string }>();
  const [s, setS] = useState<LocalSession | null>(null);
  const [rec, setRec] = useState<Recording | null>(null); // dev mode: the set's raw data

  useEffect(() => {
    if (recording) void getRecording(recording).then(setRec);
  }, [recording]);

  useEffect(() => {
    const load = () => getSession(id).then(setS);
    void load();
    return onSyncChange(load); // picks up "sent" state and the AI tip upgrade
  }, [id]);

  if (!s) return null;
  const h = headline(s.result);

  return (
    <Screen>
      <T variant="headline" color={h.tone === "good" ? t.colors.good : t.colors.text}>
        {h.tone === "good" ? "✓ " : ""}
        {h.text}
      </T>

      <View style={{ flexDirection: "row", gap: t.space.md }}>
        {[
          ["Reps", `${s.result.reps.length}/${s.repsPrescribed}`],
          ["Form", `${Math.round(s.result.formScore)}`],
          ["Range", `${Math.round(s.result.avgRomPct * 100)}%`],
        ].map(([label, value]) => (
          <Card key={label} style={{ flex: 1, alignItems: "center", padding: t.space.md }}>
            <T variant="label" muted>{label}</T>
            <T variant="metric" style={{ fontSize: 34, lineHeight: 42 }}>{value}</T>
          </Card>
        ))}
      </View>

      {rec && <RecordingFileCard rec={rec} onChange={setRec} />}

      <Card>
        <T variant="label" muted>Tip for next time</T>
        <T variant="bodyLarge">{s.tip.text}</T>
      </Card>

      <View style={{ gap: t.space.sm }}>
        <T variant="title">Each rep</T>
        {s.result.reps.map((r) => (
          <View
            key={r.index}
            style={{ flexDirection: "row", alignItems: "center", gap: t.space.md, minHeight: t.minTouch }}
          >
            <T weight="600" style={{ width: 64 }}>Rep {r.index + 1}</T>
            {r.faults.length === 0 ? (
              <StatusPill tone="good" label="Good" />
            ) : (
              <StatusPill tone="bad" label={r.faults.map(faultLabel).join(", ")} />
            )}
          </View>
        ))}
      </View>

      <StatusPill tone={s.syncState === "synced" ? "good" : "neutral"} label={syncLabel[s.syncState]} />
      <BigButton label="Done" onPress={() => router.replace("/")} />
    </Screen>
  );
}
