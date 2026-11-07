import { router, useLocalSearchParams } from "expo-router";
import { useEffect, useState } from "react";
import { Alert, View } from "react-native";

import { useAuth } from "../../src/auth/AuthContext";
import { BigButton, Card, Screen, StatusPill, T } from "../../src/components/ui";
import { faultLabel } from "../../src/copy";
import { scoreRep, scoreSession } from "../../src/scoring/score";
import { RecordingFileCard } from "../../src/sensors/RecordingFileCard";
import { deleteRecording, getRecording, Recording, recordingFile } from "../../src/sensors/recordings";
import { useTheme } from "../../src/theme";

/** One saved recording: its reps, and the raw CSV to share. */
export default function RecordingDetail() {
  const t = useTheme();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { me } = useAuth();
  const target = me?.prescription?.target_rom_deg ?? 130;
  const [rec, setRec] = useState<Recording | null>(null);

  useEffect(() => {
    void getRecording(id).then(setRec);
  }, [id]);

  if (!rec) return <Screen>{null}</Screen>;

  const file = recordingFile(rec);
  const summary = rec.reps.length ? scoreSession(rec.reps, target) : null;

  function remove() {
    Alert.alert("Delete this recording?", "The CSV is deleted from this phone.", [
      { text: "Cancel", style: "cancel" },
      {
        text: "Delete",
        style: "destructive",
        onPress: async () => {
          await deleteRecording(rec!.id);
          router.back();
        },
      },
    ]);
  }

  return (
    <Screen>
      <Card>
        <T variant="title">{rec.label}</T>
        <T muted>{new Date(rec.startedAt).toLocaleString()}</T>
        <T>
          {rec.durationS.toFixed(1)} s · {rec.rows.toLocaleString()} rows · {(file.exists ? file.size / 1e6 : 0).toFixed(1)} MB
        </T>
        <T muted>
          {rec.calibrationSkipped
            ? "Calibration skipped (dev): reps counted with default rest angles"
            : rec.calibration
            ? `Calibrated: elbow rest ${rec.calibration.elbowOffsetDeg.toFixed(1)}°, upper arm ${rec.calibration.upperArmRestTiltDeg.toFixed(1)}°`
            : `Never calibrated${rec.calibrationError ? ` (${rec.calibrationError})` : ""}, so no reps were counted`}
        </T>
      </Card>

      <RecordingFileCard rec={rec} onChange={setRec} />

      {summary && (
        <Card>
          <T variant="label" muted>Reps</T>
          <T variant="title">
            {rec.reps.length} reps · form score {summary.formScore.toFixed(0)}
          </T>
          <T muted>Average range of motion {Math.round(summary.avgRomPct * 100)}% of target</T>
        </Card>
      )}

      {rec.reps.map((e) => {
        const s = scoreRep(e, target);
        return (
          <Card key={e.rep_index}>
            <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
              <T variant="bodyLarge" weight="700">Rep {e.rep_index + 1}</T>
              <StatusPill
                tone={s.faults.length ? "bad" : "good"}
                label={s.faults.length ? s.faults.map(faultLabel).join(", ") : "Good"}
              />
            </View>
            <T>
              Elbow {e.min_elbow_deg.toFixed(0)}–{e.peak_elbow_deg.toFixed(0)}° · {((e.t_end_ms - e.t_start_ms) / 1000).toFixed(1)} s · score{" "}
              {s.score.toFixed(0)}
            </T>
            <T muted>
              Upper arm moved {e.upper_arm_tilt_dev_deg.toFixed(0)}°
              {e.waist_tilt_dev_deg !== null ? ` · waist ${e.waist_tilt_dev_deg.toFixed(0)}°` : ""}
              {e.packets_dropped ? ` · ${e.packets_dropped} samples missing` : ""}
            </T>
          </Card>
        );
      })}

      <BigButton label="Delete recording" variant="secondary" onPress={remove} />
    </Screen>
  );
}
