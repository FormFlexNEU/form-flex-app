import { useEffect, useState } from "react";
import { Share, TextInput } from "react-native";

import { BigButton, Card, T } from "../components/ui";
import { useTheme } from "../theme";
import { cleanLabel, Recording, recordingFile, renameRecording } from "./recordings";

/** A recording's raw CSV: its name (editable), sharing, and where to find it on the phone. */
export function RecordingFileCard({ rec, onChange }: { rec: Recording; onChange: (r: Recording) => void }) {
  const t = useTheme();
  const [name, setName] = useState(rec.label);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setName(rec.label), [rec.label]);

  const file = recordingFile(rec);
  const changed = cleanLabel(name) !== rec.label;

  async function rename() {
    setBusy(true);
    setError(null);
    try {
      const updated = await renameRecording(rec.id, name);
      if (updated) onChange(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't rename it");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <T variant="label" muted>Raw data (CSV)</T>
      <TextInput
        value={name}
        onChangeText={setName}
        autoCapitalize="none"
        autoCorrect={false}
        accessibilityLabel="Recording name"
        style={{
          minHeight: t.minTouch,
          borderWidth: 2,
          borderColor: t.colors.border,
          borderRadius: t.radius.md,
          paddingHorizontal: t.space.md,
          fontSize: t.type.bodyLarge,
          color: t.colors.text,
          backgroundColor: t.colors.background,
        }}
      />
      {changed && <BigButton label={`Rename to ${cleanLabel(name)}`} variant="secondary" onPress={rename} busy={busy} />}
      {error && <T color={t.colors.bad}>{error}</T>}
      <T muted>
        {rec.fileName} · {(file.exists ? file.size / 1e6 : 0).toFixed(1)} MB
      </T>
      <BigButton
        label="Share CSV"
        onPress={() => void Share.share({ url: file.uri, title: rec.fileName })}
        hint="AirDrop to your Mac, Files, email"
      />
      <T variant="label" muted>
        Also in the Files app under On My iPhone › FormFlex › recordings, and in Finder on your Mac when the
        phone is plugged in (select the iPhone › Files › FormFlex).
      </T>
    </Card>
  );
}
