import { router } from "expo-router";
import { useEffect, useState } from "react";

import { BigButton, Illustration, Screen, StatusPill, Steps, T } from "../src/components/ui";
import { getDeviceLink } from "../src/device";
import { useTheme } from "../src/theme";

/** Calibration (FR-P-04): hold arm straight at side, confirm or retry. */
export default function Calibrate() {
  const t = useTheme();
  const link = getDeviceLink();
  const [phase, setPhase] = useState<"connecting" | "ready" | "holding" | "failed">("connecting");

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

      {phase === "connecting" && <StatusPill tone="neutral" label="Connecting to your sensors…" />}
      {phase === "holding" && <StatusPill tone="neutral" label="Hold still…" />}
      {phase === "failed" && (
        <T color={t.colors.bad}>
          We couldn't read your sensors. Check that both bands are on and the hub light is blue, then try again.
        </T>
      )}

      <BigButton
        label={phase === "failed" ? "Try again" : "I'm ready"}
        onPress={phase === "failed" ? () => { setPhase("connecting"); link.connect().then(() => setPhase("ready"), () => setPhase("failed")); } : hold}
        busy={phase === "connecting" || phase === "holding"}
      />
    </Screen>
  );
}
