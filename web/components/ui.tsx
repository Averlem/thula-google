"use client";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { errorText } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export function Section({ title, children, actions }: { title: ReactNode; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="card">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-teal-900">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function Loading() {
  const { t } = useI18n();
  return (
    <p className="text-sm text-slate-500" role="status">
      {t("loading")}
    </p>
  );
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  if (!error) return null;
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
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
  return (
    <div role="tablist" className="flex flex-wrap gap-1 border-b border-slate-200">
      {tabs.map((tb) => (
        <button
          key={tb.id}
          role="tab"
          aria-selected={value === tb.id}
          onClick={() => onChange(tb.id)}
          className={`-mb-px rounded-t-lg border-b-2 px-3 py-2 text-sm ${
            value === tb.id ? "border-teal-700 font-semibold text-teal-800" : "border-transparent text-slate-600 hover:text-slate-900"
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
