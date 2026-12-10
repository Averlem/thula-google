"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { chainPath, claimCount, estimateAfter } from "@/lib/util";
import type { AskResult, AuditEntry, Chain, District, Letter, PlanItem, PlanSummary, PublicResults, Rule, Rulebook, StaffingConfirmation, WhyNot } from "@/lib/types";
import { DistrictMap } from "./DistrictMap";
import { DataTable, KeyValues, MetricsTable, SchoolName, StaffingStatus, StagesView, WhyNotView } from "./shared";
import { ErrorBox, FilePick, Loading, Section, StatusChip, useLoad } from "./ui";

// ------------------------------------------------------------------ rulebook studio

const STATUSES = ["all", "draft", "needs_interpretation", "approved", "rejected"] as const;

export function RulebookStudio() {
  const { t } = useI18n();
  const api = useApi();
  const books = useLoad(() => api<Rulebook[]>("/rulebooks"), []);
  const [rid, setRid] = useState<string>("");
  const activeRid = rid || books.data?.[0]?.rulebook_id || "";
  const book = useLoad(() => api<Rulebook>(`/rulebooks/${encodeURIComponent(activeRid)}`), [activeRid]);
  const [filter, setFilter] = useState<(typeof STATUSES)[number]>("all");
  const [sel, setSel] = useState<string>("");
  const rules = (book.data?.rules || []).filter((r) => filter === "all" || r.status === filter);
  const rule = (book.data?.rules || []).find((r) => r.rule_id === sel) || rules[0];

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <Section
        title={t("rulebook")}
        actions={
          <select className="max-w-full min-w-0 truncate rounded-md border border-slate-300 px-2 py-1 text-sm" value={activeRid} onChange={(e) => setRid(e.target.value)} aria-label="Rulebook">
            {(books.data || []).map((b) => (
              <option key={b.rulebook_id} value={b.rulebook_id}>{b.title || b.rulebook_id}</option>
            ))}
          </select>
        }
      >
        <ErrorBox error={books.error || book.error} onRetry={book.reload} />
        <div className="mb-2 flex flex-wrap gap-1">
          {STATUSES.map((s) => (
            <button key={s} onClick={() => setFilter(s)} className={`chip ${filter === s ? "border-teal-600 bg-teal-50 text-teal-800" : "border-slate-200"}`}>
              {s.replace(/_/g, " ")}
              {s !== "all" && book.data?.counts_by_status?.[s] !== undefined ? ` (${book.data.counts_by_status[s]})` : ""}
            </button>
          ))}
        </div>
        {book.loading && <Loading />}
        <ul className="max-h-[60vh] divide-y divide-slate-100 overflow-y-auto">
          {rules.map((r) => (
            <li key={r.rule_id}>
              <button onClick={() => setSel(r.rule_id)} className={`w-full px-2 py-2 text-left text-sm ${rule?.rule_id === r.rule_id ? "bg-teal-50" : "hover:bg-slate-50"}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">{r.title || r.rule_id}</span>
                  <StatusChip status={r.status} />
                </div>
                <div className="text-xs text-slate-500">{r.kind} · §{r.source.clause} · v{r.version}</div>
              </button>
            </li>
          ))}
        </ul>
        <CircularUpload onDone={book.reload} />
      </Section>
      {rule && <RuleDetail key={`${rule.rule_id}:${rule.version}`} rid={activeRid} rule={rule} onChange={book.reload} />}
    </div>
  );
}

function RuleDetail({ rid, rule, onChange }: { rid: string; rule: Rule; onChange: () => void }) {
  const { t } = useI18n();
  const api = useApi();
  const [note, setNote] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [tests, setTests] = useState<unknown>(null);
  const src = rule.source;
  const circ = rule.circular_id || (src.document_uri ? src.document_uri.split("/").pop()?.replace(/\.pdf$/i, "") : undefined);
  const viewHref = circ
    ? `/circular/?id=${encodeURIComponent(circ)}&page=${src.page}${src.bbox ? `&bbox=${src.bbox.join(",")}` : ""}&q=${encodeURIComponent(src.quote.slice(0, 300))}`
    : null;

  async function act(kind: "approve" | "reject") {
    setErr(null);
    try {
      await api(`/rulebooks/${encodeURIComponent(rid)}/rules/${encodeURIComponent(rule.rule_id)}/${kind}`, { body: { note } });
      setNote("");
      onChange();
    } catch (e) {
      setErr(e);
    }
  }

  return (
    <Section title={<span>{rule.title || rule.rule_id} <StatusChip status={rule.status} /></span>}>
      <div className="space-y-3 text-sm">
        <p className="text-xs text-slate-500">
          <code>{rule.rule_id}</code> · {rule.kind} · {rule.strength} · v{rule.version}
          {rule.approved_by && ` · ${rule.approved_by} ${rule.approved_at || ""}`}
        </p>
        <blockquote className="border-l-4 border-teal-600 bg-teal-50/60 px-3 py-2" lang={src.language}>
          “{src.quote}”
          <footer className="mt-1 text-xs text-slate-600">
            {src.document}{src.circular_no ? ` (${src.circular_no})` : ""} · {t("clause")} {src.clause} · {t("page")} {src.page}
            {src.quote_verified !== undefined && <span> · quote {src.quote_verified ? "✓ verified" : "✗ not verified"}</span>}
          </footer>
        </blockquote>
        {viewHref && <Link className="text-teal-800 underline" href={viewHref}>{t("page")} {src.page} ↗</Link>}
        {rule.interpretation_note && (
          <p className="rounded-lg bg-amber-50 p-2 text-amber-900"><b>{t("interpretation")}:</b> {rule.interpretation_note}</p>
        )}
        <div>
          <span className="label">params</span>
          <pre className="overflow-x-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{JSON.stringify(rule.params, null, 2)}</pre>
        </div>
        <button
          className="btn-ghost"
          onClick={async () => {
            try {
              setTests(await api(`/rulebooks/${encodeURIComponent(rid)}/rules/${encodeURIComponent(rule.rule_id)}/tests`));
            } catch (e) {
              setErr(e);
            }
          }}
        >
          ▶ tests
        </button>
        {tests !== null && <KeyValues data={tests} />}
        {rule.status !== "approved" && rule.status !== "superseded" && (
          <div className="space-y-2 border-t border-slate-100 pt-3">
            <label className="label" htmlFor="note">{t("note")}</label>
            <input id="note" className="input" value={note} onChange={(e) => setNote(e.target.value)} />
            <div className="flex gap-2">
              <button className="btn" onClick={() => void act("approve")}>{t("approve")}</button>
              <button className="btn-danger" onClick={() => void act("reject")}>{t("reject")}</button>
            </div>
          </div>
        )}
        <ErrorBox error={err} />
      </div>
    </Section>
  );
}

function CircularUpload({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const api = useApi();
  const [lang, setLang] = useState("en");
  const [docTitle, setDocTitle] = useState("");
  const [circNo, setCircNo] = useState("");
  const [res, setRes] = useState<unknown>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="mt-4 space-y-2 border-t border-slate-100 pt-3">
      <span className="label">Circular → Policy Compiler</span>
      <div className="flex flex-wrap items-center gap-2">
        <select className="max-w-full min-w-0 truncate rounded-md border border-slate-300 px-2 py-1 text-sm" value={lang} onChange={(e) => setLang(e.target.value)} aria-label={t("language")}>
          <option value="en">English</option>
          <option value="si">සිංහල</option>
          <option value="ta">தமிழ்</option>
        </select>
        <input className="input max-w-56" placeholder={t("circular_title")} aria-label={t("circular_title")} value={docTitle} onChange={(e) => setDocTitle(e.target.value)} />
        <input className="input max-w-32" placeholder={t("circular_no")} aria-label={t("circular_no")} value={circNo} onChange={(e) => setCircNo(e.target.value)} />
        <FilePick
          id="circular-pdf"
          accept="application/pdf"
          disabled={busy || !docTitle.trim() || !circNo.trim()}
          className="max-w-xs"
          onFile={async (f) => {
            setBusy(true);
            setErr(null);
            try {
              const form = new FormData();
              form.append("file", f);
              form.append("document", docTitle.trim());
              form.append("circular_no", circNo.trim());
              form.append("language", lang);
              setRes(await api("/circulars", { method: "POST", form }));
              onDone();
            } catch (x) {
              setErr(x);
            } finally {
              setBusy(false);
            }
          }}
        />
      </div>
      {busy && <Loading />}
      <ErrorBox error={err} />
      {res !== null && <KeyValues data={res} />}
    </div>
  );
}

// ------------------------------------------------------------------ plan

export function usePlans() {
  const api = useApi();
  return useLoad(async () => [...(await api<PlanSummary[]>("/plans"))].sort((a, b) => (a.created_at < b.created_at ? 1 : -1)), []);
}

export function useDistrict() {
  const api = useApi();
  return useLoad(() => api<District>("/district"), []);
}

export function PlanPanel() {
  const { t } = useI18n();
  const api = useApi();
  const plans = usePlans();
  const district = useDistrict();
  const [pid, setPid] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [view, setView] = useState<"after" | "before">("after");
  const [chain, setChain] = useState<Chain | null>(null);
  const [note, setNote] = useState("");
  const plan = (plans.data || []).find((p) => p.plan_id === pid) || plans.data?.[0];
  // /public/results carries the exact per-school aggregate for one plan only (latest approved, else latest).
  // Vacancies before a plan are the same for every plan; after a different plan they are estimated from its moves.
  const results = useLoad(() => api<PublicResults>("/public/results"), [plan?.plan_id]);
  const exact = Boolean(plan && results.data?.plan_id === plan.plan_id);
  const moves = useLoad(() => api<PlanItem[]>(`/plans/${plan!.plan_id}/items?moved=true`), [results.data && !exact ? plan?.plan_id : null]);
  const chains = useLoad(() => api<Chain[]>(`/plans/${plan!.plan_id}/chains?min_released=1`), [plan?.plan_id]);

  const vac = useMemo(() => {
    const rows = results.data?.schools || [];
    const before = Object.fromEntries(rows.map((r) => [r.school_id, r.vacancies_before]));
    if (view === "before") return before;
    if (exact) return Object.fromEntries(rows.map((r) => [r.school_id, r.vacancies_after]));
    return moves.data ? estimateAfter(before, moves.data) : {};
  }, [results.data, view, exact, moves.data]);
  const chainIds = useMemo(() => (chain ? chainPath(chain) : undefined), [chain]);
  const names = useMemo(() => Object.fromEntries((district.data?.schools || []).map((s) => [s.id, s.name])), [district.data]);

  async function run() {
    setBusy(true);
    setErr(null);
    try {
      const p = await api<PlanSummary>("/plans", { body: {} });
      plans.reload();
      setPid(p.plan_id);
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  async function approve() {
    try {
      await api(`/plans/${plan!.plan_id}/approve`, { body: { note } });
      plans.reload();
    } catch (e) {
      setErr(e);
    }
  }

  return (
    <div className="space-y-4">
      <Section
        title={t("plan")}
        actions={
          <div className="flex max-w-full min-w-0 flex-wrap items-center gap-2">
            {(plans.data || []).length > 0 && (
              <select className="max-w-full min-w-0 truncate rounded-md border border-slate-300 px-2 py-1 text-sm" value={plan?.plan_id} onChange={(e) => setPid(e.target.value)} aria-label={t("plan")}>
                {(plans.data || []).map((p) => (
                  <option key={p.plan_id} value={p.plan_id}>
                    {p.created_at.slice(0, 16)} · {p.status} · {p.scenario_id}
                  </option>
                ))}
              </select>
            )}
            <button className="btn" onClick={() => void run()} disabled={busy}>{busy ? t("running_plan") : t("run_plan")}</button>
          </div>
        }
      >
        <ErrorBox error={err || plans.error} />
        <StaffingIndicator total={district.data?.totals?.schools} names={names} />
        {plans.loading && <Loading />}
        {!plans.loading && !plans.error && (plans.data || []).length === 0 && !busy && <p className="py-6 text-center text-sm text-slate-600">{t("plan_empty")}</p>}
        {busy && <Loading hint={t("running_plan")} />}
        {plan && (
          <div className="grid gap-4 xl:grid-cols-2 [&>*]:min-w-0">
            <div className="space-y-4">
              <div>
                <h3 className="mb-1 text-sm font-semibold">{t("stages")}</h3>
                <StagesView stages={plan.stages} />
              </div>
              <div>
                <h3 className="mb-1 text-sm font-semibold">{t("metrics")}</h3>
                <MetricsTable
                  cols={[
                    { label: t("before"), m: plan.metrics.before },
                    { label: t("baseline"), m: plan.metrics.baseline },
                    { label: t("thula"), m: plan.metrics.thula },
                  ]}
                />
              </div>
              {plan.status !== "approved" && (
                <div className="space-y-1">
                  <div className="flex gap-2">
                    <input className="input" placeholder={t("note")} value={note} onChange={(e) => setNote(e.target.value)} aria-label={t("note")} />
                    <button className="btn" onClick={() => void approve()}>{t("approve_plan")}</button>
                  </div>
                  <p className="text-xs text-slate-500">{t("letters_need_approval")}</p>
                </div>
              )}
            </div>
            <div className="space-y-2">
              <div className="flex gap-2 text-sm">
                <button className={view === "before" ? "btn" : "btn-ghost"} onClick={() => setView("before")}>{t("before")}</button>
                <button className={view === "after" ? "btn" : "btn-ghost"} onClick={() => setView("after")}>{t("thula")}</button>
              </div>
              {view === "after" && !exact && results.data && <p className="text-xs text-amber-800">{t("map_estimate")}</p>}
              <DistrictMap schools={district.data?.schools || []} vacancies={vac} chain={chainIds} highlight={chainIds} />
              <ErrorBox error={district.error || results.error || moves.error} />
            </div>
          </div>
        )}
      </Section>
      {plan && plan.status === "approved" && <LettersPanel planId={plan.plan_id} />}
      {plan && (
        <Section title={`${t("chains")} (${chains.data?.length ?? "…"})`}>
          <ErrorBox error={chains.error} />
          <ul className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {(chains.data || []).slice(0, 60).map((c) => (
              <li key={c.chain_id}>
                <button onClick={() => setChain(c)} className={`w-full rounded-lg border p-2 text-left text-xs ${chain?.chain_id === c.chain_id ? "border-teal-600 bg-teal-50" : "border-slate-200 bg-white hover:bg-slate-50"}`}>
                  <div className="mb-1 font-semibold">
                    {c.chain_id} · {c.people_placed} {t("chain_placed")} · {c.teachers_released} {t("chain_released")}
                  </div>
                  <ol className="space-y-0.5">
                    {c.links.map((l, i) => (
                      <li key={i}>
                        {i + 1}. {l.person_id}{" "}
                        {l.from_school && <><SchoolName id={l.from_school} names={names} /> </>}→ <SchoolName id={l.to_school} names={names} />
                      </li>
                    ))}
                  </ol>
                </button>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ letters: prepare, check, release

type Prepared = { letters: number; ready: number; audit_failed: number; failed: Array<{ id: string; failures: unknown[] }> };

/** Prepare one teacher's letter from an approved plan (composed and checked by the Auditor), preview it, release.
 * One person at a time: preparing every letter of a district plan takes minutes. */
function LettersPanel({ planId }: { planId: string }) {
  const { t } = useI18n();
  const api = useApi();
  const [person, setPerson] = useState("T00042");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [prepared, setPrepared] = useState<Prepared | null>(null);
  const [preview, setPreview] = useState<Letter | null>(null);
  const [released, setReleased] = useState<{ released: number; blocked_by_audit: number } | null>(null);

  async function prepare() {
    setBusy(true);
    setErr(null);
    setReleased(null);
    setPreview(null);
    try {
      const id = person.trim();
      setPrepared(await api<Prepared>("/letters/generate", { body: { plan_id: planId, person_ids: [id] } }));
      setPreview(await api<Letter>(`/letters/${encodeURIComponent(id)}?plan_id=${encodeURIComponent(planId)}&lang=en`));
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  async function release() {
    setBusy(true);
    setErr(null);
    try {
      setReleased(await api<{ released: number; blocked_by_audit: number }>("/letters/release", { body: { plan_id: planId } }));
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title={t("letters")}>
      <p className="mb-2 text-sm text-slate-600">{t("letters_help")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <input className="input max-w-[12rem]" value={person} onChange={(e) => setPerson(e.target.value)} aria-label={t("letters_person")} placeholder={t("letters_person")} />
        <button className="btn" disabled={busy || !person.trim()} onClick={() => void prepare()}>{t("letters_prepare")}</button>
        <button className="btn-ghost" disabled={busy || !prepared || prepared.ready === 0} onClick={() => void release()}>{t("letters_release")}</button>
      </div>
      {busy && <Loading hint={t("letters_preparing")} />}
      <ErrorBox error={err} />
      {prepared && (
        <p className="mt-2 text-sm">
          {t("letters_prepared").replace("{n}", String(prepared.letters)).replace("{ok}", String(prepared.ready)).replace("{bad}", String(prepared.audit_failed))}
        </p>
      )}
      {released && (
        <p className="mt-1 text-sm font-semibold text-leaf-700">
          {t("letters_released").replace("{n}", String(released.released)).replace("{b}", String(released.blocked_by_audit))}
        </p>
      )}
      {preview && (
        <div className="mt-3 space-y-2">
          <article lang={preview.language} className="max-h-80 overflow-y-auto whitespace-pre-wrap rounded-lg border border-slate-200 bg-white p-3 text-sm leading-relaxed">
            {preview.text}
          </article>
          {preview.audit && (
            <div className="text-xs text-slate-600">
              <p>
                {t("auditor")}: {preview.audit.pass ? "✓" : "✗"}{" "}
                {claimCount(preview.audit.checked_claims) !== null ? `· ${claimCount(preview.audit.checked_claims)} ${t("claims_checked")}` : ""} · <StatusChip status={preview.status} />
              </p>
              {!preview.audit.pass && (
                <ul className="mt-1 list-disc pl-5 text-red-700">
                  {preview.audit.failures.map((f, i) => (
                    <li key={i}>{typeof f === "string" ? f : JSON.stringify(f)}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}
    </Section>
  );
}

// ------------------------------------------------------------------ audit log

export function AuditLog() {
  const { t } = useI18n();
  const api = useApi();
  const rows = useLoad(() => api<AuditEntry[]>("/audit?limit=200"), []);
  return (
    <Section title={t("audit_log")} actions={<button className="btn-ghost" onClick={rows.reload}>{t("refresh")}</button>}>
      <p className="mb-2 text-sm text-slate-600">{t("audit_help")}</p>
      {rows.loading && <Loading />}
      <ErrorBox error={rows.error} onRetry={rows.reload} />
      {rows.data && rows.data.length === 0 && <p className="py-4 text-center text-sm text-slate-500">{t("audit_empty")}</p>}
      {rows.data && rows.data.length > 0 && (
        <table className="tbl">
          <thead>
            <tr>
              <th>{t("audit_when")}</th>
              <th>{t("audit_who")}</th>
              <th>{t("audit_action")}</th>
              <th>{t("audit_target")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.data.map((r, i) => (
              <tr key={i}>
                <td className="whitespace-nowrap">{r.at.slice(0, 19).replace("T", " ")}</td>
                <td>{r.actor}</td>
                <td>{r.action.replace(/[_.]/g, " ")}</td>
                <td className="whitespace-nowrap">{r.target}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Section>
  );
}

/** Small indicator: how many principals confirmed (or flagged) their school's staffing needs before planning. */
function StaffingIndicator({ total, names }: { total?: number; names: Record<string, string> }) {
  const { t } = useI18n();
  const api = useApi();
  const rows = useLoad(() => api<StaffingConfirmation[]>("/staffing-confirmations"), []);
  if (rows.error) return <ErrorBox error={rows.error} onRetry={rows.reload} />;
  if (!rows.data) return null;
  const flagged = rows.data.filter((r) => r.status === "flagged");
  const confirmed = rows.data.filter((r) => r.status === "confirmed");
  return (
    <details className="mb-3 text-xs text-slate-600">
      <summary className="cursor-pointer">
        {t("staffing_by_principals")}: {confirmed.length}
        {total ? ` / ${total}` : ""} {t("staffing_schools")}
        {flagged.length > 0 && <span className="text-amber-800"> · ⚑ {flagged.length} {t("staffing_flagged")}</span>}
      </summary>
      <ul className="mt-1 max-h-48 space-y-1 overflow-y-auto pl-4">
        {[...flagged, ...confirmed].map((r) => (
          <li key={r.school_id}>
            <SchoolName id={r.school_id} names={names} />
            <StaffingStatus c={r} />
          </li>
        ))}
      </ul>
    </details>
  );
}

// ------------------------------------------------------------------ appeals + override + why-not

export function AppealsPanel() {
  const { t } = useI18n();
  const api = useApi();
  const plans = usePlans();
  const plan = plans.data?.[0];
  const [teacher, setTeacher] = useState("");
  const [school, setSchool] = useState("");
  const [res, setRes] = useState<WhyNot | null>(null);
  const [why, setWhy] = useState<WhyNot | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [ov, setOv] = useState({ person_id: "", post_id: "", reason: "" });
  const [ovDone, setOvDone] = useState<string | null>(null);

  const call = async (fn: () => Promise<void>) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };

  if (!plan) return plans.loading ? <Loading /> : <p className="card text-center text-sm text-slate-500">{t("plan_empty")}</p>;
  return (
    <div className="grid gap-4 lg:grid-cols-2 [&>*]:min-w-0">
      <Section title={t("appeals")}>
        <div className="space-y-2">
          <label className="label" htmlFor="ap-t">{t("teacher_id")}</label>
          <input id="ap-t" className="input" value={teacher} onChange={(e) => setTeacher(e.target.value.trim())} placeholder="T00042" />
          <label className="label" htmlFor="ap-s">{t("school_id")}</label>
          <input id="ap-s" className="input" value={school} onChange={(e) => setSchool(e.target.value.trim())} placeholder="S5001" />
          <div className="flex flex-wrap gap-2">
            <button
              className="btn"
              disabled={!teacher || !school || busy}
              onClick={() => void call(async () => setRes(await api<WhyNot>(`/plans/${plan.plan_id}/appeals/simulate`, { body: { teacher_id: teacher, school_id: school } })))}
            >
              {t("simulate")}
            </button>
            <button
              className="btn-ghost"
              disabled={!teacher || busy}
              onClick={() =>
                void call(async () => setWhy(await api<WhyNot>(`/plans/${plan.plan_id}/why-not/${encodeURIComponent(teacher)}${school ? `?school_id=${encodeURIComponent(school)}` : ""}`)))
              }
            >
              {t("why_not")}
            </button>
          </div>
          {busy && <Loading />}
          <ErrorBox error={err} />
          {why && <WhyNotView w={why} />}
          {res && (
            <div>
              <h3 className="mt-2 text-sm font-semibold">{t("knock_on")}</h3>
              <WhyNotView w={res} />
            </div>
          )}
        </div>
      </Section>
      <Section title={t("override")}>
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            void call(async () => {
              await api(`/plans/${plan.plan_id}/override`, { body: ov });
              setOvDone(`${ov.person_id} → ${ov.post_id}`);
              setOv({ person_id: "", post_id: "", reason: "" });
            });
          }}
        >
          <label className="label" htmlFor="ov-p">person_id</label>
          <input id="ov-p" className="input" value={ov.person_id} onChange={(e) => setOv({ ...ov, person_id: e.target.value.trim() })} />
          <label className="label" htmlFor="ov-post">post_id</label>
          <input id="ov-post" className="input" placeholder="S5001|maths|ta|secondary" value={ov.post_id} onChange={(e) => setOv({ ...ov, post_id: e.target.value.trim() })} />
          <label className="label" htmlFor="ov-r">{t("override_reason")}</label>
          <textarea id="ov-r" className="input" rows={3} value={ov.reason} onChange={(e) => setOv({ ...ov, reason: e.target.value })} />
          <button className="btn" disabled={!ov.person_id || !ov.post_id || ov.reason.trim().length < 5 || busy}>{t("override")}</button>
          {ovDone && <p className="text-sm text-green-800">✓ {ovDone}</p>}
        </form>
      </Section>
    </div>
  );
}

// ------------------------------------------------------------------ Ask Thula

export function AskThula() {
  const { t, lang } = useI18n();
  const api = useApi();
  const district = useDistrict();
  const plans = usePlans();
  const [q, setQ] = useState("");
  const [res, setRes] = useState<AskResult | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const schoolIds = useMemo(() => {
    if (!res) return [];
    if (res.map_layer?.school_ids) return res.map_layer.school_ids;
    return (res.rows || []).map((r) => (Array.isArray(r) ? undefined : (r as Record<string, unknown>).school_id)).filter(Boolean) as string[];
  }, [res]);

  return (
    <div className="grid gap-4 xl:grid-cols-2 [&>*]:min-w-0">
      <Section title={t("ask_thula")}>
        <form
          className="flex gap-2"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setErr(null);
            try {
              setRes(await api<AskResult>("/ask", { body: { question: q, language: lang, plan_id: plans.data?.[0]?.plan_id } }));
            } catch (x) {
              setErr(x);
            } finally {
              setBusy(false);
            }
          }}
        >
          <label htmlFor="ask" className="sr-only">{t("ask_thula")}</label>
          <input id="ask" className="input" placeholder={t("ask_thula_hint")} value={q} onChange={(e) => setQ(e.target.value)} />
          <button className="btn" disabled={busy || !q.trim()}>{t("send")}</button>
        </form>
        {busy && <Loading />}
        <ErrorBox error={err} />
        {res && (
          <div className="mt-3 space-y-3">
            {res.answer && <p className="text-sm">{res.answer}</p>}
            {res.error && <p className="text-sm text-red-700">{res.error}</p>}
            {res.rows && <DataTable rows={res.rows} columns={res.columns} />}
            {res.sql && (
              <details open>
                <summary className="cursor-pointer text-xs font-semibold text-slate-600">{t("query_ran")}</summary>
                <pre className="mt-1 overflow-x-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{res.sql}</pre>
              </details>
            )}
          </div>
        )}
      </Section>
      <Section title={t("map")}>
        <DistrictMap schools={district.data?.schools || []} highlight={schoolIds} points={res?.map_layer?.points} />
      </Section>
    </div>
  );
}
