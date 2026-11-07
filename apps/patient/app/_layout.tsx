import { Redirect, Stack, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { AuthProvider, useAuth } from "../src/auth/AuthContext";
import { useBackgroundSync } from "../src/sync/sync";
import { useTheme } from "../src/theme";

function Gate() {
  const { status } = useAuth();
  const segments = useSegments();
  const t = useTheme();
  useBackgroundSync();

  if (status === "loading") return null;
  if (status === "signedOut" && segments[0] !== "sign-in") return <Redirect href="/sign-in" />;

  return (
    <Stack
      screenOptions={{
        headerStyle: { backgroundColor: t.colors.background },
        headerTintColor: t.colors.primary,
        headerTitleStyle: { color: t.colors.text, fontSize: 20 },
        headerShadowVisible: false,
        contentStyle: { backgroundColor: t.colors.background },
      }}
    >
      <Stack.Screen name="index" options={{ title: "FormFlex" }} />
      <Stack.Screen name="sign-in" options={{ title: "Sign in", headerBackVisible: false }} />
      <Stack.Screen name="setup" options={{ title: "Set up your sensors" }} />
      <Stack.Screen name="calibrate" options={{ title: "Get ready" }} />
      <Stack.Screen name="session" options={{ title: "Exercise", headerBackVisible: false, gestureEnabled: false }} />
      <Stack.Screen name="results/[id]" options={{ title: "Your results" }} />
      <Stack.Screen name="history" options={{ title: "Your progress" }} />
      <Stack.Screen name="record" options={{ title: "Record data" }} />
      <Stack.Screen name="recording/[id]" options={{ title: "Recording" }} />
    </Stack>
  );
}

export default function RootLayout() {
  return (
    <SafeAreaProvider>
      <AuthProvider>
        <StatusBar style="auto" />
        <Gate />
      </AuthProvider>
    </SafeAreaProvider>
  );
}
