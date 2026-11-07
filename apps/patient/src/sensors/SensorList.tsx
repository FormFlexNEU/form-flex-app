import { ActivityIndicator, View } from "react-native";

import { BigButton, Card, T } from "../components/ui";
import { useTheme } from "../theme";
import { PARTS } from "./align";
import { BoardInfo, BoardPhase, BoardsStatus, partName } from "./boards";

type Mark = "check" | "x" | "busy" | "none";
const phaseCopy: Record<BoardPhase, [Mark, string]> = {
  idle: ["none", "Not connected"],
  searching: ["busy", "Searching…"],
  found: ["busy", "Found, connecting…"],
  connecting: ["busy", "Connecting…"],
  connected: ["check", "Connected"],
  reconnecting: ["busy", "Lost, reconnecting…"],
  not_found: ["x", "Not found"],
  failed: ["x", "Couldn't connect"],
};

/** ✓ connected, ✗ couldn't connect, spinner while trying. */
function StatusMark({ mark }: { mark: Mark }) {
  const t = useTheme();
  const box = { width: 40, height: 40, borderRadius: 20, alignItems: "center" as const, justifyContent: "center" as const };
  if (mark === "busy") {
    return (
      <View style={[box, { backgroundColor: t.colors.surfaceMuted }]}>
        <ActivityIndicator color={t.colors.primary} />
      </View>
    );
  }
  const [glyph, fg, bg] =
    mark === "check"
      ? ["✓", t.colors.good, t.colors.goodSurface]
      : mark === "x"
        ? ["✗", t.colors.bad, t.colors.badSurface]
        : ["–", t.colors.textMuted, t.colors.surfaceMuted];
  return (
    <View style={[box, { backgroundColor: bg }]}>
      <T variant="title" color={fg} style={{ lineHeight: 28 }}>
        {glyph}
      </T>
    </View>
  );
}

/** Signal strength in words; -50 dBm is right next to the phone, -90 is about to drop. */
const signal = (rssi: number) => (rssi > -60 ? "strong" : rssi > -75 ? "good" : rssi > -85 ? "weak" : "very weak");

function details(b: BoardInfo): string {
  const parts = [];
  if (b.rssi !== null && b.phase !== "connected") parts.push(`signal ${signal(b.rssi)} (${b.rssi} dBm)`);
  if (b.phase === "connected") {
    parts.push(b.rateHz === null ? "waiting for data" : `${b.rateHz} samples/s`);
    parts.push(b.synced ? "clock synced" : "syncing clock…");
  }
  if (b.phase === "not_found") parts.push("is it on, and not connected to a laptop?");
  return parts.join(" · ");
}

/** Each sensor, what's happening with it, and any other FormFlex devices nearby. */
export function SensorList({ status, onRetry }: { status: BoardsStatus; onRetry: () => void }) {
  const t = useTheme();
  const canRetry = !status.scanning && PARTS.some((p) => ["not_found", "failed", "idle"].includes(status.boards[p].phase));
  return (
    <Card>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
        <T variant="label" muted>Sensors</T>
        {status.scanning && <T variant="label" muted>Searching nearby…</T>}
      </View>
      {PARTS.map((p) => {
        const b = status.boards[p];
        const [mark, word] = phaseCopy[b.phase];
        return (
          <View
            key={p}
            accessible
            accessibilityLabel={`${partName[p]} sensor: ${word}`}
            style={{ flexDirection: "row", alignItems: "center", gap: t.space.md, paddingVertical: t.space.xs }}
          >
            <StatusMark mark={mark} />
            <View style={{ flex: 1 }}>
              <T variant="bodyLarge" weight="700">
                {partName[p]}
              </T>
              <T color={mark === "x" ? t.colors.bad : mark === "check" ? t.colors.good : t.colors.textMuted} weight="600">
                {word}
              </T>
              {details(b) !== "" && <T variant="label" muted>{details(b)}</T>}
            </View>
          </View>
        );
      })}
      {status.others.length > 0 && (
        <View style={{ gap: t.space.xs }}>
          <T variant="label" muted>Also nearby (not used)</T>
          {status.others.map((o) => (
            <T key={o.id} variant="label">
              {o.name}
              {o.rssi !== null ? ` · ${o.rssi} dBm` : ""}
            </T>
          ))}
        </View>
      )}
      {status.error && <T color={t.colors.bad}>{status.error}</T>}
      {canRetry && <BigButton label="Search again" variant="secondary" onPress={onRetry} />}
    </Card>
  );
}
