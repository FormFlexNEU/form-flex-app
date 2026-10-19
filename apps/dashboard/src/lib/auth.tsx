"use client";

/**
 * PT sign-in (SEC-09). `dev` mode uses a seeded user against a backend with AUTH_MODE=dev.
 * Post-v1: MFA for PTs (AUTH-01) and 15-minute inactivity logoff (AUTH-03).
 */
import { createContext, ReactNode, useContext, useEffect, useState } from "react";

const mode = process.env.NEXT_PUBLIC_AUTH_MODE ?? "dev";
const devUid = process.env.NEXT_PUBLIC_DEV_UID ?? "pt-demo";

type Auth = {
  ready: boolean;
  signedIn: boolean;
  getToken: () => Promise<string | null>;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
};

const Ctx = createContext<Auth | null>(null);

async function firebaseAuth() {
  const { initializeApp, getApps } = await import("firebase/app");
  const fb = await import("firebase/auth");
  const app =
    getApps()[0] ??
    initializeApp({
      apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY,
      authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN,
      projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID,
    });
  return { auth: fb.getAuth(app), fb };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(mode === "dev");
  const [signedIn, setSignedIn] = useState(mode === "dev");

  useEffect(() => {
    if (mode === "dev") return;
    let unsub = () => {};
    firebaseAuth().then(({ auth, fb }) => {
      unsub = fb.onAuthStateChanged(auth, (u) => {
        setSignedIn(!!u);
        setReady(true);
      });
    });
    return () => unsub();
  }, []);

  const value: Auth = {
    ready,
    signedIn,
    getToken: async () => {
      if (mode === "dev") return `dev:${devUid}`;
      const { auth } = await firebaseAuth();
      return auth.currentUser ? auth.currentUser.getIdToken() : null;
    },
    signIn: async (email, password) => {
      if (mode === "dev") return;
      const { auth, fb } = await firebaseAuth();
      await fb.signInWithEmailAndPassword(auth, email, password);
    },
    signOut: async () => {
      if (mode === "dev") return;
      const { auth } = await firebaseAuth();
      await auth.signOut();
    },
  };

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
