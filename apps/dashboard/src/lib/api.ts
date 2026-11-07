"use client";

import { useCallback, useEffect, useState } from "react";

import { useAuth } from "./auth";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export function useApi() {
  const { getToken } = useAuth();
  return useCallback(
    async <T,>(path: string, init: RequestInit = {}): Promise<T> => {
      const token = await getToken();
      const res = await fetch(`${API}${path}`, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
          ...init.headers,
        },
      });
      if (!res.ok) throw new ApiError(res.status, `${res.status} ${res.statusText}`);
      return (await res.json()) as T;
    },
    [getToken],
  );
}

/**
 * Minimal fetch hook. `refreshMs` re-polls in the background (no loading flicker), so new
 * sessions uploaded from the patient app appear without a manual refresh.
 * Swap for SWR/React Query if caching needs grow.
 */
export function useFetch<T>(path: string | null, refreshMs?: number) {
  const api = useApi();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | Error | null>(null);
  const [loading, setLoading] = useState(!!path);

  const reload = useCallback(async (background = false) => {
    if (!path) return;
    if (!background) setLoading(true);
    try {
      setData(await api<T>(path));
      setError(null);
    } catch (e) {
      setError(e as Error);
    } finally {
      setLoading(false);
    }
  }, [api, path]);

  useEffect(() => {
    void reload();
    if (!refreshMs) return;
    const id = setInterval(() => void reload(true), refreshMs);
    return () => clearInterval(id);
  }, [reload, refreshMs]);

  return { data, error, loading, reload };
}
