import { config } from "../config";
import type { LocalSession, Me } from "../types";

type TokenProvider = () => Promise<string | null>;
let tokenProvider: TokenProvider = async () => null;

export function setTokenProvider(p: TokenProvider) {
  tokenProvider = p;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await tokenProvider();
  const res = await fetch(`${config.apiUrl}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init.headers,
    },
  });
  if (!res.ok) throw new ApiError(res.status, `${init.method ?? "GET"} ${path} -> ${res.status}`);
  return (await res.json()) as T;
}

type TipOut = { text: string; source: "rule" | "ai" };

export const api = {
  me: () => request<Me>("/me"),

  uploadSession: (s: LocalSession) =>
    request<{ created: boolean; session: { tip: TipOut | null } }>("/sessions", {
      method: "POST",
      body: JSON.stringify({
        id: s.id,
        started_at: s.startedAt,
        device_id: s.source === "live" ? s.deviceId : null,
        source: s.source,
        reps_prescribed: s.repsPrescribed,
        events: s.events,
      }),
    }),

  requestTip: (sessionId: string) =>
    request<TipOut>(`/sessions/${sessionId}/tip`, { method: "POST" }),

  registerDevice: (deviceId: string) =>
    request<{ device_id: string }>("/devices/register", {
      method: "POST",
      body: JSON.stringify({ device_id: deviceId }),
    }),
};
