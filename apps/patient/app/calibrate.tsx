import { router } from "expo-router";
import { useEffect, useState } from "react";

import { BigButton, Illustration, Screen, StatusPill, Steps, T } from "../src/components/ui";
import { useDevMode } from "../src/devMode";
import { getDeviceLink } from "../src/device";
import type { SensorsLink } from "../src/device/sensors";
import { BoardsStatus, getBoards, isConnected } from "../src/sensors/boards";
import { SensorList } from "../src/sensors/SensorList";
import { useTheme } from "../src/theme";

/** Calibration (FR-P-04): hold arm straight at side, confirm or retry. */
export default function Calibrate() {
  const t = useTheme();
  const link = getDeviceLink();
  const devMode = useDevMode();
  const [phase, setPhase] = useState<"connecting" | "ready" | "holding" | "failed">("connecting");
  // Sensors mode: show each board and whether it's connected, not just "Connecting…"
  const [boards, setBoards] = useState<BoardsStatus | null>(null);
  useEffect(() => (link.mode === "sensors" ? getBoards().onStatus(setBoards) : undefined), [link]);
  const reconnect = () => {
    setPhase("connecting");
    link.connect().then(() => setPhase("ready"), () => setPhase("failed"));
  };

  useEffect(() => {
    // Auto-reconnect to the paired hub (UX-15).
    link.connect().then(() => setPhase("ready"), () => setPhase("failed"));
  }, [link]);

  async function hold() {
    setPhase("holding");
    const ok = await link.calibrate().catch(() => false);
    if (ok) router.replace("/session");
    else setPhase("failed");
  }

  return (
    <Screen>
      <Steps current={phase === "holding" ? 1 : 0} total={2} />
      <T variant="title">Stand tall, arm straight</T>
      <Illustration label="Arm hanging straight down at your side, palm facing forward" />
      <T>Let your arm hang straight at your side with your palm facing forward. Hold still until we say go.</T>

      {boards && <SensorList status={boards} onRetry={reconnect} />}
      {phase === "connecting" && !boards && <StatusPill tone="neutral" label="Connecting to your sensors…" />}
      {phase === "holding" && <StatusPill tone="neutral" label="Hold still…" />}
      {phase === "failed" && !boards && (
        <T color={t.colors.bad}>
          We couldn't read your sensors. Check that both bands are on and the hub light is blue, then try again.
        </T>
      )}
      {phase === "failed" && boards && isConnected(boards) && (
        <T color={t.colors.bad}>
          Calibration didn't pass{(link as SensorsLink).calibrationError() ? `: ${(link as SensorsLink).calibrationError()}` : ""}. Let your
          arm hang still at your side, then try again.
        </T>
      )}

      <BigButton
        label={phase === "failed" ? "Try again" : "I'm ready"}
        onPress={phase === "failed" ? reconnect : hold}
        busy={phase === "connecting" || phase === "holding"}
      />
      {devMode && link.mode === "sensors" && (phase === "ready" || phase === "failed") && boards && isConnected(boards) && (
        <BigButton
          label="Skip calibration (dev)"
          variant="secondary"
          onPress={() => {
            (link as SensorsLink).skipCalibration();
            router.replace("/session");
          }}
          hint="Counts reps with default rest angles"
        />
      )}
    </Screen>
  );
}
