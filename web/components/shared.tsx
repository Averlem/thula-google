"use client";
import { useEffect, useState } from "react";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { DictKey } from "@/lib/i18n/en";
import type { District, Metrics, StaffingConfirmation, StageResult, WhyNot } from "@/lib/types";
import { fmt } from "./ui";

// School names from /district (school list only, no personal data), loaded once per page and shared.
let namesCache: Promise<Record<string, string>> | null = null;

export function useSchoolNames(): Record<string, string> {
  const api = useApi();
  const [names, setNames] = useState<Record<string, string>>({});
  useEffect(() => {
    let alive = true;
    namesCache ||= api<District>("/district")
      .then((d) => Object.fromEntries(d.schools.map((s) => [s.id, s.name])))
      .catch((e) => {
        namesCache = null;
        throw e;
      });
    namesCache.then((m) => alive && setNames(m)).catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [api]);
  return names;
}

/** "School name (S5039)", or the bare id while names load or if the id is unknown. */
export function SchoolName({ id, names }: { id: string | null | undefined; names: Record<string, string> }) {
  if (!id) return null;
  const n = names[id];
  return n ? <span title={id}>{n} <span className="text-slate-500">({id})</span></span> : <span>{id}</span>;
}

export function WhyNotView({ w }: { w: WhyNot }) {
  const names = useSchoolNames();
  const box = "rounded-lg border p-3 text-sm";
  switch (w.answer) {
    case "granted":
      return <p className={`${box} border-green-200 bg-green-50`}>✓ <SchoolName id={w.school_id} names={names} /> (#{w.rank})</p>;
    case "ruled_out":
    case "blocked_capacity":
      return (
        <div className={`${box} border-amber-200 bg-amber-50`}>
          <p className="font-semibold"><SchoolName id={w.school_id} names={names} />{w.rank ? ` (#${w.rank})` : ""}</p>
          <p>{w.reason}</p>
          {w.rule_id && <p className="mt-1 text-xs text-slate-600">Rule: <code>{w.rule_id}</code></p>}
        </div>
      );
    case "cost":
      return (
        <div className={`${box} border-slate-200 bg-white`}>
          <p className="font-semibold"><SchoolName id={w.school_id} names={names} />{w.rank ? ` (#${w.rank})` : ""}</p>
          {w.first_worse_stage && <p className="text-xs text-slate-600">Stage: {w.first_worse_stage}</p>}
          {w.newly_empty_posts && w.newly_empty_posts.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {w.newly_empty_posts.map((p) => (
                <li key={p.post_id}>
                  <SchoolName id={p.school} names={names} />: {p.subject} ({p.medium}, {p.level}) – {p.places}
                </li>
              ))}
            </ul>
          )}
          {w.teachers_losing_transfer && w.teachers_losing_transfer.length > 0 && (
            <p className="mt-1">−{w.teachers_losing_transfer.length}: {w.teachers_losing_transfer.slice(0, 12).join(", ")}</p>
          )}
          {w.others_moved && w.others_moved.length > 0 && <p className="text-xs text-slate-500">±{w.others_moved.length}</p>}
        </div>
      );
    default:
      return <p className={`${box} border-slate-200`}>{w.answer}</p>;
  }
}

const METRIC_ORDER = [
  "vacancies",
  "critical_vacancies",
  "critical_fill_rate",
  "fill_rate",
  "weighted_shortfall",
  "applicants",
  "granted",
  "released_10plus",
  "waiting_10plus",
  "first_choice",
  "top3_rate",
  "mean_commute_km_movers",
  "recruits_placed",
  "surplus_teachers",
  "fill_rate_by_medium",
  "medium_gap_si_ta",
];

export function MetricsTable({ cols }: { cols: Array<{ label: string; m: Metrics | undefined | null }> }) {
  const { tc } = useI18n();
  const keys = Array.from(new Set([...METRIC_ORDER, ...cols.flatMap((c) => Object.keys(c.m || {}))])).filter((k) => cols.some((c) => c.m && k in c.m));
  return (
    <div className="overflow-x-auto">
      <table className="tbl">
        <thead>
          <tr>
            <th />
            {cols.map((c) => (
              <th key={c.label} className="text-right">{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {keys.map((k) => (
            <tr key={k}>
              <td className="text-slate-600">{tc("m_", k)}</td>
              {cols.map((c) => (
                <td key={c.label} className="text-right tabular-nums">{fmt(c.m?.[k])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function StagesView({ stages }: { stages: StageResult[] }) {
  const { t } = useI18n();
  return (
    <ol className="space-y-1 text-sm">
      {stages.map((s) => (
        <li key={s.name} className="flex flex-wrap items-baseline gap-2">
          <span className="font-medium">{t(`stage_${s.name}` as DictKey) || s.name}</span>
          <span className="tabular-nums text-slate-600">
            {s.sense} = {s.value.toLocaleString()}
          </span>
          <span className={`chip ${s.optimal ? "border-green-300 text-green-800" : "border-amber-300 text-amber-800"}`}>
            {s.optimal ? t("optimal") : t("not_optimal")}
          </span>
          <span className="text-xs text-slate-500">{s.wall_s.toFixed(1)} s</span>
        </li>
      ))}
    </ol>
  );
}

export function KeyValues({ data }: { data: unknown }) {
  if (data === null || data === undefined) return null;
  if (Array.isArray(data)) return <DataTable rows={data as Array<Record<string, unknown>>} />;
  if (typeof data !== "object") return <p className="text-sm">{String(data)}</p>;
  return (
    <dl className="grid grid-cols-[minmax(0,40%)_minmax(0,1fr)] gap-x-4 gap-y-1 break-words sm:grid-cols-[max-content_1fr] text-sm">
      {Object.entries(data as Record<string, unknown>).map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-slate-500">{k.replace(/_/g, " ")}</dt>
          <dd className="tabular-nums">{Array.isArray(v) && v.length && typeof v[0] === "object" ? <DataTable rows={v as Array<Record<string, unknown>>} /> : fmt(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

const SCHOOL_COLS = new Set(["school_id", "from_school", "to_school", "school"]);

export function DataTable({ rows, columns }: { rows: Array<Record<string, unknown> | unknown[]>; columns?: string[] }) {
  const names = useSchoolNames();
  if (!rows.length) return <p className="text-sm text-slate-500">–</p>;
  const cols = columns || (Array.isArray(rows[0]) ? (rows[0] as unknown[]).map((_, i) => String(i)) : Object.keys(rows[0] as Record<string, unknown>));
  return (
    <div className="max-h-96 overflow-auto">
      <table className="tbl">
        <thead>
          <tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr>
        </thead>
        <tbody>
          {rows.slice(0, 500).map((r, i) => (
            <tr key={i}>
              {cols.map((c, j) => {
                const v = Array.isArray(r) ? r[j] : (r as Record<string, unknown>)[c];
                return (
                  <td key={c} className="tabular-nums">
                    {SCHOOL_COLS.has(c) && typeof v === "string" ? <SchoolName id={v} names={names} /> : fmt(v)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function useT() {
  return useI18n().t;
}

/** "Confirmed by principal on <date>" / flagged with note / not yet confirmed (principal and board views). */
export function StaffingStatus({ c }: { c: StaffingConfirmation | null }) {
  const { t } = useI18n();
  if (!c) return null;
  if (c.status === "confirmed")
    return <p className="text-xs text-green-800">✓ {t("staffing_confirmed_on")} {c.at?.slice(0, 10)}{c.note ? ` · ${c.note}` : ""}</p>;
  if (c.status === "flagged")
    return <p className="text-xs text-amber-800">⚑ {t("staffing_flagged_on")} {c.at?.slice(0, 10)}: {c.note}</p>;
  return <p className="text-xs text-slate-500">{t("staffing_not_confirmed")}</p>;
}
