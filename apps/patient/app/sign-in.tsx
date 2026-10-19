import { router } from "expo-router";
import { useState } from "react";
import { Pressable, TextInput, View } from "react-native";

import { useAuth } from "../src/auth/AuthContext";
import { BigButton, Screen, T } from "../src/components/ui";
import { useTheme } from "../src/theme";

/** Large inputs, show/hide password, plain instructions (UX-16). */
export default function SignIn() {
  const t = useTheme();
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const input = {
    minHeight: 56,
    fontSize: t.type.bodyLarge,
    borderWidth: 2,
    borderColor: t.colors.border,
    borderRadius: t.radius.md,
    paddingHorizontal: t.space.md,
    color: t.colors.text,
    backgroundColor: t.colors.surface,
  } as const;

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await signIn(email, password);
      router.replace("/");
    } catch (e) {
      setError(e instanceof Error && e.message.startsWith("Please")
        ? e.message
        : "That email or password didn't work. Check them and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen>
      <T variant="headline">Welcome</T>
      <T muted>Sign in with the email your therapist used to invite you.</T>
      <View style={{ gap: t.space.sm }}>
        <T variant="label" weight="600">Email</T>
        <TextInput
          style={input}
          value={email}
          onChangeText={setEmail}
          autoCapitalize="none"
          autoComplete="email"
          keyboardType="email-address"
          textContentType="username"
          accessibilityLabel="Email"
        />
      </View>
      <View style={{ gap: t.space.sm }}>
        <T variant="label" weight="600">Password</T>
        <TextInput
          style={input}
          value={password}
          onChangeText={setPassword}
          secureTextEntry={!show}
          autoComplete="password"
          textContentType="password"
          accessibilityLabel="Password"
        />
        <Pressable
          accessibilityRole="button"
          onPress={() => setShow((s) => !s)}
          style={{ minHeight: t.minTouch, justifyContent: "center" }}
        >
          <T color={t.colors.primary} weight="600">{show ? "Hide password" : "Show password"}</T>
        </Pressable>
      </View>
      {error && <T color={t.colors.bad} accessibilityLiveRegion="polite">{error}</T>}
      <BigButton label="Sign in" onPress={submit} busy={busy} disabled={!email || !password} />
      <T muted variant="label">
        Forgot your password? Ask your therapist to send you a reset email.
      </T>
    </Screen>
  );
}
