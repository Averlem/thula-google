"use client";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { parsePairs } from "@/lib/util";
import type { AssistantReply, Metrics, PlanSummary, ScenarioResult } from "@/lib/types";
import { usePlans } from "./board";
import { KeyValues, MetricsTable } from "./shared";
import { ErrorBox, Loading, Section, useLoad } from "./ui";
import { Citations, OfflineBadge } from "./VoiceSession";

export function PolicyLab() {
  const { t, lang } = useI18n();
  const api = useApi();
  const plans = usePlans();
  const base = plans.data?.find((p) => p.status === "approved") || plans.data?.[0];
  const [text, setText] = useState("");
  const [reply, setReply] = useState<AssistantReply | null>(null);
  const [km, setKm] = useState("");
  const [zones, setZones] = useState("");
  const [floor, setFloor] = useState("");
  const [label, setLabel] = useState("");
  const [cmp, setCmp] = useState<{ base: Metrics; scenario: Metrics; label: string; raw: ScenarioResult } | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function showComparison(r: ScenarioResult, lbl: string) {
    let sm: Metrics | undefined = r.metrics?.scenario;
    let bm: Metrics | undefined = r.metrics?.base;
    if ((!sm || !bm) && r.plan_id) {
      const sp = await api<PlanSummary>(`/plans/${r.plan_id}`);
      sm = sp.metrics.thula;
    }
    if (!bm && base) bm = base.metrics.thula;
    setCmp({ base: bm || {}, scenario: sm || {}, label: lbl, raw: r });
  }

  async function runForm() {
    if (!base) return;
    setBusy(true);
    setErr(null);
    try {
      const overrides: Record<string, unknown> = {};
      if (km) {
        overrides.distance_max_km = Number(km);
        overrides.distance_from = "home";
      }
      const zo = parsePairs(zones);
      if (Object.keys(zo).length) overrides.distance_zone_overrides = zo;
      const scenario: Record<string, unknown> = {};
      const cf = parsePairs(floor);
      if (Object.keys(cf).length) scenario.coverage_floor = cf;
      const lbl = label || [km && `${km} km`, Object.keys(zo).length && `zones ${zones}`, Object.keys(cf).length && `floor ${floor}`].filter(Boolean).join(" · ") || "scenario";
      const r = await api<ScenarioResult>("/scenarios", { body: { base_plan_id: base.plan_id, label: lbl, overrides, scenario } });
      await showComparison(r, lbl);
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  async function runText() {
    if (!base || !text.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await api<AssistantReply>("/assistant/sandbox/query", { body: { message: text, language: lang, base_plan_id: base.plan_id } });
      setReply(r);
      const sc = r.scenario || undefined;
      if (sc && (sc.metrics || sc.plan_id)) await showComparison(sc, text);
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <Section title={t("policy_lab")}>
        <p className="mb-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">{t("sandbox_note")}</p>
        {!base && !plans.loading && <p className="text-sm text-slate-500">{t("run_plan")}</p>}
        <div className="grid gap-4 lg:grid-cols-2">
          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              void runText();
            }}
          >
            <label className="label" htmlFor="pl-text">{t("policy_lab_hint")}</label>
            <textarea id="pl-text" className="input" rows={3} value={text} onChange={(e) => setText(e.target.value)} />
            <button className="btn" disabled={busy || !base || !text.trim()}>{t("compare")}</button>
            {reply && (
              <div className="rounded-lg bg-slate-50 p-2 text-sm">
                {reply.offline && <div className="mb-1"><OfflineBadge /></div>}
                <p className="whitespace-pre-wrap">{reply.answer}</p>
                {reply.citations?.length > 0 && <Citations items={reply.citations} />}
              </div>
            )}
          </form>
          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              void runForm();
            }}
          >
            <label className="label" htmlFor="pl-km">{t("distance_limit")}</label>
            <input id="pl-km" className="input" type="number" min={1} max={200} value={km} onChange={(e) => setKm(e.target.value)} />
            <label className="label" htmlFor="pl-z">{t("zone_override")}</label>
            <input id="pl-z" className="input" placeholder="Hatton=40, Walapane=40" value={zones} onChange={(e) => setZones(e.target.value)} />
            <label className="label" htmlFor="pl-f">{t("coverage_floor")}</label>
            <input id="pl-f" className="input" placeholder="Hatton|ta=0.9" value={floor} onChange={(e) => setFloor(e.target.value)} />
            <label className="label" htmlFor="pl-l">{t("scenario")}</label>
            <input id="pl-l" className="input" value={label} onChange={(e) => setLabel(e.target.value)} />
            <button className="btn" disabled={busy || !base}>{t("compare")}</button>
          </form>
        </div>
        {busy && <Loading />}
        <ErrorBox error={err} />
      </Section>
      {cmp && (
        <Section title={`${t("compare")}: ${cmp.label}`}>
          <MetricsTable cols={[{ label: t("base"), m: cmp.base }, { label: t("scenario"), m: cmp.scenario }]} />
        </Section>
      )}
    </div>
  );
}

export function FairnessPanel() {
  const { t } = useI18n();
  const api = useApi();
  const plans = usePlans();
  const plan = plans.data?.find((p) => p.status === "approved") || plans.data?.[0];
  const f = useLoad(() => api<unknown>(`/fairness/${plan!.plan_id}`), [plan?.plan_id]);
  return (
    <Section title={t("fairness")}>
      {(plans.loading || f.loading) && <Loading />}
      <ErrorBox error={f.error} onRetry={f.reload} />
      {f.data !== null && <KeyValues data={f.data} />}
    </Section>
  );
}
