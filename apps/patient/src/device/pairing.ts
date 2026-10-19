import * as SecureStore from "expo-secure-store";

const KEY = "formflex.setupDone";

/** Setup and pairing happen once (UX-15). */
export async function isSetupDone(): Promise<boolean> {
  return (await SecureStore.getItemAsync(KEY)) === "1";
}

export async function markSetupDone(): Promise<void> {
  await SecureStore.setItemAsync(KEY, "1");
}
