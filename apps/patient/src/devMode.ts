/**
 * Developer mode: shortcuts for testing with the sensors (skip calibration, save each session's
 * raw data, rename recordings). Turned on and off in the app; EXPO_PUBLIC_DEV_MODE sets the
 * starting value until someone flips the switch.
 */
import AsyncStorage from "@react-native-async-storage/async-storage";
import { useEffect, useState } from "react";

import { config } from "./config";

const KEY = "formflex.devMode";
let value = config.devMode;
let loaded = false;
const subs = new Set<(v: boolean) => void>();

async function load() {
  if (loaded) return value;
  const stored = await AsyncStorage.getItem(KEY);
  if (stored !== null) value = stored === "true";
  loaded = true;
  subs.forEach((cb) => cb(value));
  return value;
}

export function isDevMode() {
  return value;
}

export async function setDevMode(on: boolean) {
  value = on;
  loaded = true;
  subs.forEach((cb) => cb(on));
  await AsyncStorage.setItem(KEY, String(on));
}

export function useDevMode(): boolean {
  const [on, setOn] = useState(value);
  useEffect(() => {
    subs.add(setOn);
    void load().then(setOn);
    return () => void subs.delete(setOn);
  }, []);
  return on;
}
