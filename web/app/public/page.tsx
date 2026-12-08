"use client";
import { useMemo, useState } from "react";
import { DistrictMap } from "@/components/DistrictMap";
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
      <Section
        title={t("view_public")}
        actions={
          <select className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={zone} onChange={(e) => setZone(e.target.value)} aria-label={t("zone")}>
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
        {rows.loading && <Loading />}
        <ErrorBox error={rows.error} onRetry={rows.reload} />
        {rows.data && (
          <div className="mb-4 grid grid-cols-3 gap-3 text-center">
            <Stat label={t("vacancies_before")} value={totals.before} />
            <Stat label={t("vacancies_after")} value={totals.after} />
            <Stat label={t("placed_in")} value={totals.placed} />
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

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg bg-teal-50 p-3">
      <div className="text-2xl font-semibold tabular-nums text-teal-900">{value.toLocaleString()}</div>
      <div className="text-xs text-slate-600">{label}</div>
    </div>
  );
}
