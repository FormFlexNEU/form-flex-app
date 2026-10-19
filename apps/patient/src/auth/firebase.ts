import AsyncStorage from "@react-native-async-storage/async-storage";
import { initializeApp } from "firebase/app";
// getReactNativePersistence is exported from the RN build of firebase/auth.
// @ts-expect-error -- missing from the web typings
import { getReactNativePersistence, initializeAuth } from "firebase/auth";

import { config } from "../config";

const app = initializeApp(config.firebase);

export const auth = initializeAuth(app, {
  persistence: getReactNativePersistence(AsyncStorage),
});

export { onAuthStateChanged, signInWithEmailAndPassword } from "firebase/auth";
