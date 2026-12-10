"use client";
// Thin fetch wrapper for the Thula API (docs/api.md). Auth headers come from useAuth().headers().
import { useCallback } from "react";
import { useAuth } from "./auth";
import { API_BASE } from "./config";

export class ApiError extends Error {
  constructor(public status: number, public detail: unknown, public retryAfter: number | null = null) {
    super(typeof detail === "string" ? detail : `HTTP ${status}`);
  }
}

export type Fetcher = <T>(path: string, init?: { method?: string; body?: unknown; form?: FormData; raw?: boolean }) => Promise<T>;

export function apiUrl(path: string): string {
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

export async function apiFetch<T>(
  path: string,
  headers: Record<string, string>,
  init: { method?: string; body?: unknown; form?: FormData; raw?: boolean } = {},
): Promise<T> {
  const h: Record<string, string> = { ...headers };
  let body: BodyInit | undefined;
  if (init.form) body = init.form;
  else if (init.body !== undefined) {
    h["Content-Type"] = "application/json";
    body = JSON.stringify(init.body);
  }
  const res = await fetch(apiUrl(path), { method: init.method || (body ? "POST" : "GET"), headers: h, body });
  if (!res.ok) {
    let detail: unknown = res.statusText;
    try {
      const j = await res.json();
      detail = j.detail ?? j;
    } catch {
      /* not JSON */
    }
    const ra = Number(res.headers.get("Retry-After"));
    throw new ApiError(res.status, typeof detail === "string" ? detail : JSON.stringify(detail), Number.isFinite(ra) && ra > 0 ? ra : null);
  }
  if (init.raw) return (await res.blob()) as unknown as T;
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Hook returning an authenticated fetcher. */
export function useApi(): Fetcher {
  const { headers } = useAuth();
  return useCallback(async <T,>(path: string, init?: { method?: string; body?: unknown; form?: FormData; raw?: boolean }) => {
    return apiFetch<T>(path, await headers(), init);
  }, [headers]) as Fetcher;
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) return `${e.status}: ${e.message}`;
  if (e instanceof Error) return e.message;
  return String(e);
}
