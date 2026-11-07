import { router, useLocalSearchParams } from "expo-router";
import { useEffect, useState } from "react";
import { Linking, View } from "react-native";

import { api } from "../src/api/client";
import { BigButton, Illustration, Screen, StatusPill, Steps, T, Tone } from "../src/components/ui";
import { DeviceStatus, getDeviceLink, initialStatus, NodeState } from "../src/device";
import { markSetupDone } from "../src/device/pairing";
import { BoardsStatus, getBoards, isConnected } from "../src/sensors/boards";
import { SensorList } from "../src/sensors/SensorList";
import { useTheme } from "../src/theme";

/**
 * One-time setup (FR-P-03, FR-P-19, UX-08, UX-15):
 * explain Bluetooth -> system prompt -> pair hub -> put on sensors -> confirm all connected.
 * In sensors mode the pair step connects to the three boards and lists each one with a check or
 * an X; Start session comes back to that step (?step=pair) whenever they aren't all connected.
 */
const STEPS = ["bluetooth", "pair", "wear", "check"] as const;

const nodeTone = (s: NodeState): Tone => (s === "connected" ? "good" : s === "connecting" ? "neutral" : "bad");
const nodeWord = (s: NodeState) => (s === "connected" ? "Connected" : s === "connecting" ? "Connecting…" : "Not connected");

export default function Setup() {
  const t = useTheme();
  const link = getDeviceLink();
  const sensors = link.mode === "sensors";
  const { step: startAt } = useLocalSearchParams<{ step?: string }>();
  const reconnecting = startAt === "pair"; // setup was done before; only the connection is needed
  const [step, setStep] = useState(reconnecting ? STEPS.indexOf("pair") : 0);
  const [status, setStatus] = useState<DeviceStatus>(initialStatus);
  const [busy, setBusy] = useState(false);
  const [denied, setDenied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => link.onStatus(setStatus), [link]);

  // Sensors mode: show each board and what's happening with it, not just hub/forearm/bicep
  const [boards, setBoards] = useState<BoardsStatus | null>(null);
  useEffect(() => (sensors ? getBoards().onStatus(setBoards) : undefined), [sensors]);

  // Sensors mode: start connecting as soon as the connection step shows
  useEffect(() => {
    if (sensors && STEPS[step] === "pair") void pair();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sensors, step]);

  async function allowBluetooth() {
    setBusy(true);
    const ok = await link.requestPermission();
    setBusy(false);
    if (ok) setStep(1);
    else setDenied(true);
  }

  async function pair() {
    setBusy(true);
    setError(null);
    try {
      await link.connect();
      const id = link.deviceId();
      if (id && link.mode === "ble") await api.registerDevice(id).catch(() => undefined);
      if (!sensors) setStep(2); // sensors mode: stay so the checks are visible; Continue moves on
    } catch {
      setError("We couldn't find your hub. Make sure it is on and close to your phone, then try again.");
    } finally {
      setBusy(false);
    }
  }

  async function finish() {
    await markSetupDone();
    router.replace("/calibrate");
  }

  const allConnected = [status.hub, status.forearm, status.bicep].every((s) => s === "connected");

  return (
    <Screen>
      <Steps current={step} total={STEPS.length} />

      {STEPS[step] === "bluetooth" && (
        <>
          <T variant="title">Connect with Bluetooth</T>
          <Illustration label="Phone and sensor hub side by side" />
          <T>
            FormFlex uses Bluetooth to talk to your arm sensors. Next, your phone will ask for
            permission. Please tap "Allow".
          </T>
          {denied ? (
            <>
              <T color={t.colors.bad}>
                Bluetooth is turned off for FormFlex. Open Settings, tap FormFlex, and turn on Bluetooth.
              </T>
              <BigButton label="Open Settings" onPress={() => Linking.openSettings()} />
              <BigButton label="I turned it on" variant="secondary" onPress={allowBluetooth} />
            </>
          ) : (
            <BigButton label="Continue" onPress={allowBluetooth} busy={busy} />
          )}
        </>
      )}

      {STEPS[step] === "pair" && sensors && boards && (
        <>
          <T variant="title">Connect your sensors</T>
          <T>Turn on the forearm, bicep and waist sensors and keep them close to your phone.</T>
          <SensorList status={boards} onRetry={pair} />
          <BigButton
            label="Continue"
            onPress={() => (reconnecting ? router.replace("/calibrate") : setStep(2))}
            disabled={!isConnected(boards)}
          />
        </>
      )}

      {STEPS[step] === "pair" && !sensors && (
        <>
          <T variant="title">Turn on your hub</T>
          <Illustration label="Press the button on the hub until the light blinks blue" />
          <T>Press the button on the hub until the light blinks blue. Keep it close to your phone.</T>
          {error && <T color={t.colors.bad}>{error}</T>}
          <BigButton label={error ? "Try again" : "Connect"} onPress={pair} busy={busy} />
        </>
      )}

      {STEPS[step] === "wear" && (
        <>
          <T variant="title">Put on your sensors</T>
          <Illustration label="One band on your forearm, one band on your upper arm" />
          <T>Put the band marked "1" on your forearm and the band marked "2" on your upper arm. The lights should face up.</T>
          <BigButton label="They're on" onPress={() => setStep(3)} />
        </>
      )}

      {STEPS[step] === "check" && (
        <>
          <T variant="title">Checking your sensors</T>
          {boards ? (
            <SensorList status={boards} onRetry={() => link.connect().catch(() => undefined)} />
          ) : (
            <View style={{ gap: t.space.md }}>
              {([["Hub", status.hub], ["Forearm sensor", status.forearm], ["Upper arm sensor", status.bicep]] as const).map(
                ([label, s]) => (
                  <View key={label} style={{ gap: t.space.xs }}>
                    <T weight="600">{label}</T>
                    <StatusPill tone={nodeTone(s)} label={nodeWord(s)} />
                  </View>
                ),
              )}
            </View>
          )}
          <BigButton label="All set" onPress={finish} disabled={!allConnected} />
        </>
      )}
    </Screen>
  );
}
