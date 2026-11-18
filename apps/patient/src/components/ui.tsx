/**
 * Patient UI primitives. Large text (UX-01), 48pt+ targets (UX-03), status always shown with
 * icon + word + color (UX-04), screen-reader labels (UX-10).
 */
import { ReactNode } from "react";
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextProps,
  View,
  ViewStyle,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { useTheme } from "../theme";

export function Screen({ children, scroll = true }: { children: ReactNode; scroll?: boolean }) {
  const t = useTheme();
  const body = <View style={{ padding: t.space.lg, gap: t.space.lg, flexGrow: 1 }}>{children}</View>;
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: t.colors.background }} edges={["bottom", "left", "right"]}>
      {scroll ? <ScrollView contentContainerStyle={{ flexGrow: 1 }}>{body}</ScrollView> : body}
    </SafeAreaView>
  );
}

type Variant = "body" | "bodyLarge" | "label" | "title" | "headline" | "metric";

export function T({
  variant = "body",
  muted,
  color,
  weight,
  style,
  ...rest
}: TextProps & { variant?: Variant; muted?: boolean; color?: string; weight?: "400" | "600" | "700" }) {
  const t = useTheme();
  const defaultWeight = variant === "body" || variant === "bodyLarge" || variant === "label" ? "400" : "700";
  return (
    <Text
      {...rest}
      style={[
        {
          fontSize: t.type[variant],
          lineHeight: Math.round(t.type[variant] * 1.35),
          color: color ?? (muted ? t.colors.textMuted : t.colors.text),
          fontWeight: weight ?? defaultWeight,
        },
        style,
      ]}
    />
  );
}

export function BigButton({
  label,
  onPress,
  variant = "primary",
  busy,
  disabled,
  hint,
}: {
  label: string;
  onPress: () => void;
  variant?: "primary" | "secondary";
  busy?: boolean;
  disabled?: boolean;
  hint?: string;
}) {
  const t = useTheme();
  const primary = variant === "primary";
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={hint}
      accessibilityState={{ disabled: disabled || busy, busy }}
      disabled={disabled || busy}
      onPress={onPress}
      style={({ pressed }) => [
        {
          minHeight: Math.max(t.minTouch, 64),
          borderRadius: t.radius.md,
          paddingHorizontal: t.space.lg,
          alignItems: "center",
          justifyContent: "center",
          backgroundColor: primary ? t.colors.primary : t.colors.surface,
          borderWidth: primary ? 0 : 2,
          borderColor: t.colors.border,
          opacity: disabled ? 0.5 : pressed ? 0.85 : 1,
        },
      ]}
    >
      {busy ? (
        <ActivityIndicator color={primary ? t.colors.onPrimary : t.colors.primary} />
      ) : (
        <T variant="bodyLarge" weight="700" color={primary ? t.colors.onPrimary : t.colors.primary}>
          {label}
        </T>
      )}
    </Pressable>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: ViewStyle }) {
  const t = useTheme();
  return (
    <View
      style={[
        {
          backgroundColor: t.colors.surface,
          borderRadius: t.radius.lg,
          padding: t.space.lg,
          gap: t.space.sm,
          borderWidth: StyleSheet.hairlineWidth,
          borderColor: t.colors.border,
        },
        style,
      ]}
    >
      {children}
    </View>
  );
}

export type Tone = "good" | "bad" | "warn" | "neutral";

// Problems carry no icon: the word itself ("Too fast") is the second cue next to color (UX-04).
const ICONS: Record<Tone, string> = { good: "✓", bad: "", warn: "", neutral: "•" };

/** Word + color (+ icon for good/neutral). Never color alone (UX-04). */
export function StatusPill({ tone, label }: { tone: Tone; label: string }) {
  const t = useTheme();
  const fg = tone === "neutral" ? t.colors.textMuted : t.colors[tone];
  const bg = tone === "neutral" ? t.colors.surfaceMuted : t.colors[`${tone}Surface`];
  return (
    <View
      accessible
      accessibilityLabel={label}
      style={{
        flexDirection: "row",
        alignItems: "center",
        alignSelf: "flex-start",
        gap: t.space.xs,
        backgroundColor: bg,
        borderRadius: t.radius.pill,
        paddingVertical: t.space.xs,
        paddingHorizontal: t.space.md,
      }}
    >
      {ICONS[tone] ? (
        <T variant="label" weight="700" color={fg}>
          {ICONS[tone]}
        </T>
      ) : null}
      <T variant="label" weight="600" color={fg}>
        {label}
      </T>
    </View>
  );
}

/** Every fault on a rep as its own pill (wrapping onto more lines if needed), or one good pill. */
export function FaultPills({
  labels,
  goodLabel = "Good",
  justify = "flex-start",
}: {
  labels: string[];
  goodLabel?: string;
  justify?: "flex-start" | "center" | "flex-end";
}) {
  const t = useTheme();
  return (
    <View
      style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: justify, gap: t.space.xs, flexShrink: 1 }}
    >
      {labels.length === 0 ? (
        <StatusPill tone="good" label={goodLabel} />
      ) : (
        labels.map((l) => <StatusPill key={l} tone="bad" label={l} />)
      )}
    </View>
  );
}

/** Step progress for setup and calibration (UX-08). */
export function Steps({ current, total }: { current: number; total: number }) {
  const t = useTheme();
  return (
    <View accessible accessibilityLabel={`Step ${current + 1} of ${total}`} style={{ gap: t.space.sm }}>
      <T variant="label" muted>
        Step {current + 1} of {total}
      </T>
      <View style={{ flexDirection: "row", gap: t.space.xs }}>
        {Array.from({ length: total }, (_, i) => (
          <View
            key={i}
            style={{
              flex: 1,
              height: 6,
              borderRadius: 3,
              backgroundColor: i <= current ? t.colors.primary : t.colors.surfaceMuted,
            }}
          />
        ))}
      </View>
    </View>
  );
}

/** Placeholder for step illustrations until design assets exist. */
export function Illustration({ label }: { label: string }) {
  const t = useTheme();
  return (
    <View
      accessibilityLabel={label}
      style={{
        height: 180,
        borderRadius: t.radius.lg,
        backgroundColor: t.colors.surfaceMuted,
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      <T muted>{label}</T>
    </View>
  );
}
