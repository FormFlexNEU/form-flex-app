/**
 * Durable on-device session store and upload queue (FR-P-16, REL-04).
 *
 * SQLite lives in the app sandbox, covered by iOS Data Protection (SEC-10). Rows hold only the
 * pseudonymous session data the backend also stores: no name, email, or account ID.
 */
import * as SQLite from "expo-sqlite";

import type { LocalSession, SyncState } from "../types";

let dbPromise: Promise<SQLite.SQLiteDatabase> | null = null;

function db() {
  if (!dbPromise) {
    dbPromise = (async () => {
      const d = await SQLite.openDatabaseAsync("formflex.db");
      await d.execAsync(`
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS sessions (
          id TEXT PRIMARY KEY NOT NULL,
          started_at TEXT NOT NULL,
          body TEXT NOT NULL,
          sync_state TEXT NOT NULL,
          attempts INTEGER NOT NULL DEFAULT 0,
          next_attempt_at INTEGER NOT NULL DEFAULT 0
        );
      `);
      return d;
    })();
  }
  return dbPromise;
}

type Row = { body: string; sync_state: SyncState; attempts: number };

const fromRow = (r: Row): LocalSession => ({
  ...(JSON.parse(r.body) as LocalSession),
  syncState: r.sync_state,
  attempts: r.attempts,
});

export async function saveSession(s: LocalSession): Promise<void> {
  const d = await db();
  await d.runAsync(
    "INSERT OR REPLACE INTO sessions (id, started_at, body, sync_state, attempts) VALUES (?, ?, ?, ?, ?)",
    s.id,
    s.startedAt,
    JSON.stringify(s),
    s.syncState,
    s.attempts,
  );
}

export async function getSession(id: string): Promise<LocalSession | null> {
  const row = await (await db()).getFirstAsync<Row>(
    "SELECT body, sync_state, attempts FROM sessions WHERE id = ?",
    id,
  );
  return row ? fromRow(row) : null;
}

export async function listSessions(limit = 30): Promise<LocalSession[]> {
  const rows = await (await db()).getAllAsync<Row>(
    "SELECT body, sync_state, attempts FROM sessions ORDER BY started_at DESC LIMIT ?",
    limit,
  );
  return rows.map(fromRow);
}

export async function dueForUpload(now = Date.now()): Promise<LocalSession[]> {
  const rows = await (await db()).getAllAsync<Row>(
    "SELECT body, sync_state, attempts FROM sessions WHERE sync_state != 'synced' AND next_attempt_at <= ? ORDER BY started_at",
    now,
  );
  return rows.map(fromRow);
}

export async function markSynced(id: string, tip?: LocalSession["tip"]): Promise<void> {
  const s = await getSession(id);
  if (!s) return;
  await saveSession({ ...s, syncState: "synced", tip: tip ?? s.tip });
}

export async function markAttemptFailed(id: string): Promise<void> {
  const d = await db();
  const row = await d.getFirstAsync<{ attempts: number }>(
    "SELECT attempts FROM sessions WHERE id = ?",
    id,
  );
  const attempts = (row?.attempts ?? 0) + 1;
  const backoffMs = Math.min(30_000 * 2 ** attempts, 6 * 60 * 60 * 1000);
  await d.runAsync(
    "UPDATE sessions SET sync_state = 'failed', attempts = ?, next_attempt_at = ? WHERE id = ?",
    attempts,
    Date.now() + backoffMs,
    id,
  );
}

export async function updateTip(id: string, tip: LocalSession["tip"]): Promise<void> {
  const s = await getSession(id);
  if (s) await saveSession({ ...s, tip });
}
