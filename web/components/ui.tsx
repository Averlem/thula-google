"use client";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, errorText } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { LotusBud, LotusLoader } from "./lanka";

export function Section({ title, children, actions }: { title: ReactNode; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="card page-enter">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-display text-lg font-bold text-kumkum-900">
          <LotusBud size={18} />
          {title}
        </h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

/** Seconds since mount, ticking once a second. */
function useElapsed(): number {
  const [s, setS] = useState(0);
  useEffect(() => {
    const t0 = Date.now();
    const id = window.setInterval(() => setS(Math.floor((Date.now() - t0) / 1000)), 1000);
    return () => window.clearInterval(id);
  }, []);
  return s;
}

/**
 * Lotus loader. For slow calls pass `hint` (how long it usually takes): the loader then also shows the seconds
 * waited, so a 20-second or 2-minute wait never looks frozen.
 */
export function Loading({ rows = 0, hint }: { rows?: number; hint?: string }) {
  const { t } = useI18n();
  const secs = useElapsed();
  return (
    <div className="flex flex-col items-center gap-4 py-6">
      <LotusLoader size={64} label={t("loading")} />
      {hint && (
        <p className="max-w-md text-center text-sm text-slate-600" aria-live="off">
          {hint} <span className="tabular-nums text-slate-500">({secs} s)</span>
        </p>
      )}
      {rows > 0 && (
        <div className="w-full space-y-2" aria-hidden>
          {Array.from({ length: rows }, (_, i) => (
            <div key={i} className="skeleton h-8" style={{ opacity: 1 - i * 0.15 }} />
          ))}
        </div>
      )}
    </div>
  );
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  if (!error) return null;
  const st = error instanceof ApiError ? error.status : 0;
  if (st === 503 || st === 502 || st === 504) {
    const wait = error instanceof ApiError && error.retryAfter ? error.retryAfter : 30;
    return (
      <div role="alert" className="page-enter rounded-xl border-l-4 border-kamatha-200 border-l-kamatha-500 bg-kamatha-50 p-3 text-sm text-kamatha-700">
        {st === 503 ? t("err_busy").replace("{s}", String(wait)) : t("err_upstream")}
        {onRetry && (
          <button className="ml-3 font-semibold underline" onClick={onRetry}>
            {t("retry")}
          </button>
        )}
      </div>
    );
  }
  return (
    <div role="alert" className="page-enter rounded-xl border-l-4 border-red-200 border-l-kumkum-600 bg-red-50 p-3 text-sm text-red-800">
      <span className="font-medium">{t("error")}:</span> {errorText(error)}
      {onRetry && (
        <button className="ml-3 underline" onClick={onRetry}>
          {t("retry")}
        </button>
      )}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: Array<{ id: T; label: string }>; value: T; onChange: (v: T) => void }) {
  const list = useRef<HTMLDivElement>(null);
  // phones: the tab row scrolls sideways, so keep the chosen tab in view
  useEffect(() => {
    const el = list.current?.querySelector<HTMLElement>('[aria-selected="true"]');
    const box = list.current;
    if (el && box && box.scrollWidth > box.clientWidth) box.scrollTo({ left: el.offsetLeft - (box.clientWidth - el.offsetWidth) / 2, behavior: "smooth" });
  }, [value]);
  return (
    <div ref={list} role="tablist" className="tabs-scroll flex gap-1 overflow-x-auto rounded-full border border-ola-300 bg-white/80 p-1 shadow-sm">
      {tabs.map((tb) => (
        <button
          key={tb.id}
          role="tab"
          aria-selected={value === tb.id}
          onClick={() => onChange(tb.id)}
          className={`flex-1 rounded-full px-4 py-2 text-sm whitespace-nowrap transition-all duration-300 ${
            value === tb.id ? "bg-kumkum-700 font-semibold text-ola-50 shadow" : "text-slate-600 hover:bg-kamatha-50 hover:text-kumkum-800"
          }`}
        >
          {tb.label}
        </button>
      ))}
    </div>
  );
}

export function StatusChip({ status }: { status: string }) {
  const c: Record<string, string> = {
    approved: "border-green-300 bg-green-50 text-green-800",
    draft: "border-slate-300 bg-slate-50 text-slate-700",
    needs_interpretation: "border-amber-300 bg-amber-50 text-amber-800",
    rejected: "border-red-300 bg-red-50 text-red-800",
    superseded: "border-slate-200 bg-white text-slate-400",
  };
  return <span className={`chip ${c[status] || "border-slate-300 bg-white text-slate-600"}`}>{status.replace(/_/g, " ")}</span>;
}

/** Load data with loading/error state; `reload` re-runs. Skips while `deps` contain null/undefined/"". */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]): { data: T | null; error: unknown; loading: boolean; reload: () => void; setData: (d: T) => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [n, setN] = useState(0);
  const fnRef = useRef(fn);
  useEffect(() => {
    fnRef.current = fn;
  });
  const ready = deps.every((d) => d !== null && d !== undefined && d !== "");
  useEffect(() => {
    if (!ready) return;
    let alive = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading flag for an async fetch
    setLoading(true);
    setError(null);
    fnRef
      .current()
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(e))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n, ready]);
  const reload = useCallback(() => setN((x) => x + 1), []);
  return { data, error, loading, reload, setData };
}

export function fmt(v: unknown): string {
  if (v === null || v === undefined) return "–";
  if (typeof v === "number") {
    if (Number.isInteger(v)) return v.toLocaleString();
    if (Math.abs(v) <= 1) return `${(v * 100).toFixed(1)}%`;
    return v.toFixed(1);
  }
  if (typeof v === "object") return Object.entries(v as Record<string, unknown>).map(([k, x]) => `${k}: ${fmt(x)}`).join(" · ");
  return String(v);
}
