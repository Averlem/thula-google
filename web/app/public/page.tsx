"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { DistrictMap } from "@/components/DistrictMap";
import { IconPublic } from "@/components/lanka";
import { PageHero } from "@/components/PageHero";
import { ErrorBox, Loading, Section, StatusChip, useLoad } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { PublicResults } from "@/lib/types";
import { schoolsFromRows } from "@/lib/util";

export default function PublicPage() {
  const { t } = useI18n();
  const api = useApi();
  const [zone, setZone] = useState("");
  const res = useLoad(() => api<PublicResults>(`/public/results${zone ? `?zone=${encodeURIComponent(zone)}` : ""}`), [zone === "" ? "all" : zone]);
  const rows = { ...res, data: res.data?.schools ?? null };
  // Zones come from the unfiltered list, so the filter keeps its options after a zone is picked.
  const [allZones, setAllZones] = useState<string[]>([]);
  const seen = useMemo(() => Array.from(new Set((rows.data || []).map((r) => r.zone))).sort(), [rows.data]);
  if (!zone && seen.length > 0 && seen.join() !== allZones.join()) setAllZones(seen);
  const zones = allZones.length ? allZones : seen;
  const totals = useMemo(() => {
    const r = rows.data || [];
    return {
      before: r.reduce((a, b) => a + b.vacancies_before, 0),
      after: r.reduce((a, b) => a + b.vacancies_after, 0),
      placed: r.reduce((a, b) => a + b.placed_in, 0),
    };
  }, [rows.data]);
  const vac = useMemo(() => Object.fromEntries((rows.data || []).map((r) => [r.school_id, r.vacancies_after])), [rows.data]);
  const schools = useMemo(() => schoolsFromRows(rows.data || []), [rows.data]);

  return (
    <div className="space-y-4">
      <PageHero Icon={IconPublic} title={t("view_public")} line={t("view_public_d")} />
      <Section
        title={t("metrics")}
        actions={
          <select className="rounded-full border border-ola-300 bg-white px-3 py-1.5 text-sm" value={zone} onChange={(e) => setZone(e.target.value)} aria-label={t("zone")}>
            <option value="">{t("zone")}: *</option>
            {zones.map((z) => (
              <option key={z} value={z}>{z}</option>
            ))}
          </select>
        }
      >
        <p className="mb-3 text-sm text-slate-600">
          {t("public_intro")} {res.data?.plan_status && <StatusChip status={res.data.plan_status} />}
        </p>
        {rows.loading && <Loading rows={3} />}
        <ErrorBox error={rows.error} onRetry={rows.reload} />
        {rows.data && (
          <div className="stagger mb-4 grid grid-cols-3 gap-3 text-center">
            <Stat label={t("vacancies_before")} value={totals.before} tone="kumkum" />
            <Stat label={t("vacancies_after")} value={totals.after} tone="lotus" />
            <Stat label={t("placed_in")} value={totals.placed} tone="leaf" />
          </div>
        )}
        {schools.length > 0 && <DistrictMap schools={schools} vacancies={vac} />}
      </Section>
      {rows.data && (
        <Section title={t("school")}>
          <div className="max-h-[60vh] overflow-auto">
            <table className="tbl">
              <thead>
                <tr>
                  <th>{t("school")}</th>
                  <th>{t("zone")}</th>
                  <th className="text-right">{t("vacancies_before")}</th>
                  <th className="text-right">{t("vacancies_after")}</th>
                  <th className="text-right">{t("placed_in")}</th>
                  <th className="text-right">{t("moved_out")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.data.map((r) => (
                  <tr key={r.school_id}>
                    <td>{r.name}</td>
                    <td>{r.zone}</td>
                    <td className="text-right tabular-nums">{r.vacancies_before}</td>
                    <td className={`text-right tabular-nums ${r.vacancies_after > 0 ? "text-red-700" : "text-green-700"}`}>{r.vacancies_after}</td>
                    <td className="text-right tabular-nums">{r.placed_in}</td>
                    <td className="text-right tabular-nums">{r.moved_out}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      )}
    </div>
  );
}

const TONES = {
  kumkum: "from-kumkum-50 border-kumkum-300 text-kumkum-800",
  lotus: "from-lotus-100 border-lotus-300 text-lotus-700",
  leaf: "from-leaf-100 border-leaf-500/40 text-leaf-700",
};

/** Animated count-up, eased; jumps straight to the value when the user prefers reduced motion. */
function useCountUp(target: number, ms = 1100) {
  const [v, setV] = useState(0);
  const from = useRef(0);
  useEffect(() => {
    const start = from.current;
    const dur = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 1 : ms;
    let raf = 0;
    const t0 = performance.now();
    const step = (now: number) => {
      const p = Math.min(1, (now - t0) / dur);
      const e = 1 - Math.pow(1 - p, 3);
      setV(Math.round(start + (target - start) * e));
      if (p < 1) raf = requestAnimationFrame(step);
      else from.current = target;
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);
  return v;
}

function Stat({ label, value, tone }: { label: string; value: number; tone: keyof typeof TONES }) {
  const shown = useCountUp(value);
  return (
    <div className={`rounded-2xl border-t-4 bg-gradient-to-b to-white p-4 shadow-sm ${TONES[tone]}`}>
      <div className="font-display text-4xl font-extrabold tabular-nums">{shown.toLocaleString()}</div>
      <div className="mt-1 text-xs font-medium text-slate-600">{label}</div>
    </div>
  );
}
