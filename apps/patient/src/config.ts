export const config = {
  apiUrl: process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000",
  deviceMode: (process.env.EXPO_PUBLIC_DEVICE_MODE ?? "simulator") as "simulator" | "ble" | "bridge",
  // DEVICE_MODE=bridge: the laptop bridge (backend/app/live/bridge.py), see TESTING_LIVE.md
  bridgeUrl: process.env.EXPO_PUBLIC_BRIDGE_URL ?? "http://localhost:8765",
  // good | elbow_flare | flaky_ble | p01 (replays P01's real recorded set)
  simulatorPersona: process.env.EXPO_PUBLIC_SIM_PERSONA ?? "elbow_flare",
  simulatorSpeed: Number(process.env.EXPO_PUBLIC_SIM_SPEED ?? "1"),
  authMode: (process.env.EXPO_PUBLIC_AUTH_MODE ?? "dev") as "dev" | "firebase",
  devUid: process.env.EXPO_PUBLIC_DEV_UID ?? "patient-demo",
  firebase: {
    apiKey: process.env.EXPO_PUBLIC_FIREBASE_API_KEY ?? "",
    authDomain: process.env.EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN ?? "",
    projectId: process.env.EXPO_PUBLIC_FIREBASE_PROJECT_ID ?? "",
  },
};
