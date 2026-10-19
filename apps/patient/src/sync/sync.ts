/**
 * Store-and-forward upload (FR-P-16, R-22). Safe to call any time and repeatedly: the backend
 * ingests idempotently on the client session UUID (FR-B-12).
 */
import NetInfo from "@react-native-community/netinfo";
import { useEffect } from "react";
import { AppState } from "react-native";

import { api, ApiError } from "../api/client";
import { dueForUpload, markAttemptFailed, markSynced, updateTip } from "../storage/sessions";

let running: Promise<void> | null = null;
const listeners = new Set<() => void>();

export function onSyncChange(cb: () => void): () => void {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
}

async function syncOnce() {
  for (const s of await dueForUpload()) {
    try {
      const res = await api.uploadSession(s);
      await markSynced(s.id, res.session.tip ?? undefined);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) break; // signed out; retry after sign-in
      await markAttemptFailed(s.id);
      continue;
    }
    // Upgrade the rule tip to an AI tip when available (3.6). Failure is fine: keep rule tip.
    try {
      const tip = await api.requestTip(s.id);
      if (tip.source === "ai") await updateTip(s.id, tip);
    } catch {
      /* rule tip stays */
    }
  }
  listeners.forEach((cb) => cb());
}

export function syncNow(): Promise<void> {
  if (!running) running = syncOnce().finally(() => (running = null));
  return running;
}

/** Mount once at the root: syncs on launch, on reconnect, and when the app returns. */
export function useBackgroundSync() {
  useEffect(() => {
    void syncNow();
    const unNet = NetInfo.addEventListener((s) => {
      if (s.isConnected && s.isInternetReachable !== false) void syncNow();
    });
    const appSub = AppState.addEventListener("change", (st) => {
      if (st === "active") void syncNow();
    });
    const interval = setInterval(() => void syncNow(), 60_000);
    return () => {
      unNet();
      appSub.remove();
      clearInterval(interval);
    };
  }, []);
}
