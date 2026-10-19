/**
 * v1 sign-in (SEC-09): Firebase email/password with email verification. `dev` mode sends
 * `dev:<uid>` tokens to a backend running AUTH_MODE=dev.
 * Post-v1 (AUTH-02): move token persistence to the Keychain and add Face ID re-entry.
 */
import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";

import { api, setTokenProvider } from "../api/client";
import { config } from "../config";
import type { Me } from "../types";

type AuthState = {
  status: "loading" | "signedOut" | "signedIn";
  me: Me | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  refreshMe: () => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const [me, setMe] = useState<Me | null>(null);

  const refreshMe = useCallback(async () => {
    try {
      setMe(await api.me());
    } catch {
      // Offline: keep whatever we had; the home screen works from cached prescription.
    }
  }, []);

  useEffect(() => {
    if (config.authMode === "dev") {
      setTokenProvider(async () => `dev:${config.devUid}`);
      setStatus("signedIn");
      void refreshMe();
      return;
    }
    const { auth, onAuthStateChanged } = require("./firebase") as typeof import("./firebase");
    setTokenProvider(async () => (auth.currentUser ? auth.currentUser.getIdToken() : null));
    return onAuthStateChanged(auth, (user) => {
      setStatus(user ? "signedIn" : "signedOut");
      if (user) void refreshMe();
    });
  }, [refreshMe]);

  const signIn = useCallback(async (email: string, password: string) => {
    if (config.authMode === "dev") return;
    const { auth, signInWithEmailAndPassword } = require("./firebase") as typeof import("./firebase");
    const cred = await signInWithEmailAndPassword(auth, email.trim(), password);
    if (!cred.user.emailVerified) {
      throw new Error("Please open the link we emailed you, then sign in again.");
    }
  }, []);

  const signOut = useCallback(async () => {
    if (config.authMode === "firebase") {
      const { auth } = require("./firebase") as typeof import("./firebase");
      await auth.signOut();
    }
    setMe(null);
  }, []);

  return (
    <AuthContext.Provider value={{ status, me, signIn, signOut, refreshMe }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
