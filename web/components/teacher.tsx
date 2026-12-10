"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, errorText, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { clearDraft, loadDraft, saveDraft } from "@/lib/drafts";
import { useI18n } from "@/lib/i18n";
import type { DictKey } from "@/lib/i18n/en";
import type { AssistantReply, Citation, District, Letter, PlanItem, PlanSummary, Teacher, WhyNot } from "@/lib/types";
import { claimCount } from "@/lib/util";
import { ErrorBox, Loading, useLoad } from "./ui";
import { Citations, OfflineBadge } from "./VoiceSession";
import { WhyNotView } from "./shared";

// ------------------------------------------------------------------ Sahaya chat

type Msg = { who: "you" | "sahaya"; text: string; citations?: Citation[]; handoff?: boolean; offline?: boolean };

export function SahayaChat({ intent, seed }: { intent?: string; seed?: string }) {
  const { t, lang } = useI18n();
  const { teacherId } = useAuth();
  const api = useApi();
  const key = `chat:${teacherId || "anon"}:${intent || "general"}`;
  const [msgs, setMsgs] = useState<Msg[]>(() => loadDraft<{ msgs: Msg[] }>(key, { msgs: [] }).msgs);
  const [session, setSession] = useState<string | undefined>(() => loadDraft<{ s?: string }>(key + ":s", {}).s);
  const [text, setText] = useState(seed || "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    saveDraft(key, { msgs: msgs.slice(-40) });
  }, [key, msgs]);
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "nearest" }); // newer browsers return a Promise: never return it
  }, [msgs]);

  async function send(message: string) {
    if (!message.trim()) return;
    setErr(null);
    setBusy(true);
    setMsgs((m) => [...m, { who: "you", text: message }]);
    setText("");
    try {
      const r = await api<AssistantReply>("/assistant/sahaya/query", {
        body: { message, session_id: session, language: lang, teacher_id: teacherId, intent },
      });
      if (r.session_id) {
        setSession(r.session_id);
        saveDraft(key + ":s", { s: r.session_id });
      }
      setMsgs((m) => [...m, { who: "sahaya", text: r.answer || "", citations: r.citations, handoff: r.handoff, offline: r.offline }]);
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="max-h-[50vh] min-h-32 space-y-3 overflow-y-auto rounded-lg bg-slate-50 p-3" aria-live="polite">
        {msgs.length === 0 && <p className="text-sm text-slate-500">{t("sahaya_intro")}</p>}
        {msgs.map((m, i) => (
          <div key={i} className={m.who === "you" ? "ml-auto max-w-[85%] rounded-xl bg-teal-700 px-3 py-2 text-sm text-white" : "max-w-[90%] rounded-xl bg-white px-3 py-2 text-sm shadow-sm"}>
            {m.offline && <div className="mb-1"><OfflineBadge /></div>}
            <p className="whitespace-pre-wrap">{m.text}</p>
            {m.citations && m.citations.length > 0 && (
              <div className="mt-2 border-t border-slate-100 pt-2">
                <Citations items={m.citations} />
              </div>
            )}
            {m.handoff && <p className="mt-1 text-xs text-amber-800">{t("handoff_done")}</p>}
          </div>
        ))}
        {busy && <Loading hint={t("wait_assistant")} />}
        <div ref={endRef} />
      </div>
      <ErrorBox error={err} />
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void send(text);
        }}
      >
        <label htmlFor="chat-in" className="sr-only">{t("ask_placeholder")}</label>
        <input id="chat-in" className="input" placeholder={t("ask_placeholder")} value={text} onChange={(e) => setText(e.target.value)} disabled={busy} />
        <button className="btn" disabled={busy || !text.trim()}>{t("send")}</button>
      </form>
      <div className="flex flex-wrap gap-2">
        <button className="btn-ghost" onClick={() => void send(t("handoff"))} disabled={busy}>{t("handoff")}</button>
        {msgs.length > 0 && (
          <button
            className="btn-ghost"
            onClick={() => {
              setMsgs([]);
              setSession(undefined);
              clearDraft(key);
              clearDraft(key + ":s");
            }}
          >
            ↺
          </button>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ apply form

const REASONS = ["medical", "spouse", "hardship_service", "children_schooling", "other"] as const;

export interface SchoolChoice {
  rank: number;
  text: string;
  confident: boolean;
  candidates: Array<{ school_id: string; name: string; zone: string; score: number }>;
}

export interface ApplyDraft {
  schools: string[];
  reason: (typeof REASONS)[number];
  evidence_ok: boolean;
  confirmed: Record<string, boolean>;
  /** set when the draft came from an upload: confirming goes to /intake/jobs/{id}/confirm, which creates the request */
  job_id?: string;
  school_choices?: SchoolChoice[];
  needs_officer_judgement?: boolean;
}

export function ApplyForm({ prefill }: { prefill?: Partial<ApplyDraft> }) {
  const { t, lang } = useI18n();
  const { teacherId } = useAuth();
  const api = useApi();
  const key = `apply:${teacherId}`;
  // A new prefill (from a scanned form or voice note) remounts this form via `key`, and every field must be re-confirmed.
  const [d, setD] = useState<ApplyDraft>(() => {
    const saved = loadDraft<ApplyDraft>(key, { schools: [], reason: "other", evidence_ok: false, confirmed: {} });
    return prefill ? { ...saved, ...prefill, confirmed: {} } : saved;
  });
  const [q, setQ] = useState("");
  const [done, setDone] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const district = useLoad(() => api<District>("/district"), []);
  useEffect(() => {
    saveDraft(key, d);
  }, [key, d]);

  const byId = useMemo(() => Object.fromEntries((district.data?.schools || []).map((s) => [s.id, s])), [district.data]);
  const matches = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (s.length < 2) return [];
    return (district.data?.schools || []).filter((x) => !d.schools.includes(x.id) && (x.name.toLowerCase().includes(s) || x.id.toLowerCase().includes(s) || x.zone.toLowerCase().includes(s))).slice(0, 8);
  }, [q, district.data, d.schools]);

  const unresolved = (d.school_choices || []).filter((c) => !c.confident);
  const fields = ["schools", "reason", "evidence"];
  const allConfirmed = fields.every((f) => d.confirmed[f]) && d.schools.length > 0;
  const set = (patch: Partial<ApplyDraft>, field?: string) =>
    setD((x) => ({ ...x, ...patch, confirmed: field ? { ...x.confirmed, [field]: false } : x.confirmed }));

  async function submit() {
    setErr(null);
    try {
      if (d.job_id) {
        await api(`/intake/jobs/${encodeURIComponent(d.job_id)}/confirm`, {
          body: { preferred_schools: d.schools, reason: d.reason, evidence_ok: d.evidence_ok },
        });
      } else {
        await api("/requests", {
          body: { teacher_id: teacherId, preferred_schools: d.schools, reason: d.reason, evidence_ok: d.evidence_ok, source: "form", language: lang },
        });
      }
      clearDraft(key);
      setDone(true);
    } catch (e) {
      setErr(e);
    }
  }

  if (!teacherId) return <p className="text-sm text-slate-500">{t("teacher_id")}?</p>;
  if (done) return <p className="rounded-lg bg-green-50 p-3 text-sm text-green-800">✓ {t("application_sent")}</p>;
  return (
    <div className="space-y-4">
      <p className="text-xs text-slate-500">{t("saved_draft")}</p>
      {d.job_id && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg bg-teal-50 p-2 text-xs text-teal-900">
          <span>{t("from_upload")}</span>
          {d.needs_officer_judgement && <span className="chip bg-amber-100 text-amber-900">{t("officer_judgement")}</span>}
          <button className="underline" onClick={() => setD((x) => ({ ...x, job_id: undefined, school_choices: undefined, needs_officer_judgement: undefined }))}>
            {t("discard_upload")}
          </button>
        </div>
      )}
      {unresolved.length > 0 && (
        <div className="space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-2 text-sm">
          <p className="text-xs font-semibold text-amber-900">{t("pick_school")}</p>
          {unresolved.map((c) => (
            <div key={c.rank}>
              <p className="line-clamp-2 text-xs text-slate-700 [overflow-wrap:anywhere]" title={c.text}>#{c.rank} “{c.text.length > 160 ? `${c.text.slice(0, 160)}…` : c.text}”</p>
              <div className="mt-1 flex flex-wrap gap-1">
                {c.candidates.length === 0 && <span className="text-xs text-slate-500">{t("none")}</span>}
                {c.candidates.map((cand) => (
                  <button
                    key={cand.school_id}
                    className="rounded-md border border-slate-300 bg-white px-2 py-0.5 text-xs hover:bg-teal-50 disabled:opacity-50"
                    disabled={d.schools.includes(cand.school_id) || d.schools.length >= 5}
                    onClick={() =>
                      setD((x) => ({
                        ...x,
                        schools: insertAt(x.schools, cand.school_id, c.rank - 1),
                        school_choices: (x.school_choices || []).map((y) => (y.rank === c.rank ? { ...y, confident: true } : y)),
                        confirmed: { ...x.confirmed, schools: false },
                      }))
                    }
                  >
                    {cand.name} <span className="text-slate-500">· {cand.zone}</span>
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
      <div>
        <span className="label">{t("preferred_schools")}</span>
        <ol className="space-y-1">
          {d.schools.map((id, i) => (
            <li key={id} className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-2 py-1 text-sm">
              <span className="w-5 font-semibold text-teal-800">{i + 1}</span>
              <span className="flex-1">{byId[id]?.name || id} <span className="text-xs text-slate-500">{byId[id]?.zone}</span></span>
              <button className="text-xs text-slate-500" aria-label="up" disabled={i === 0} onClick={() => set({ schools: swap(d.schools, i, i - 1) }, "schools")}>▲</button>
              <button className="text-xs text-slate-500" aria-label="down" disabled={i === d.schools.length - 1} onClick={() => set({ schools: swap(d.schools, i, i + 1) }, "schools")}>▼</button>
              <button className="text-xs text-red-700" onClick={() => set({ schools: d.schools.filter((x) => x !== id) }, "schools")}>{t("remove")}</button>
            </li>
          ))}
        </ol>
        {d.schools.length < 5 && (
          <div className="relative mt-2">
            <label htmlFor="sch-q" className="sr-only">{t("add_school")}</label>
            <input id="sch-q" className="input" placeholder={`${t("add_school")} – ${t("search")}`} value={q} onChange={(e) => setQ(e.target.value)} />
            {district.loading && <Loading />}
            {matches.length > 0 && (
              <ul className="absolute z-10 mt-1 w-full rounded-lg border border-slate-200 bg-white shadow">
                {matches.map((s) => (
                  <li key={s.id}>
                    <button className="w-full px-3 py-1.5 text-left text-sm hover:bg-teal-50" onClick={() => { set({ schools: [...d.schools, s.id] }, "schools"); setQ(""); }}>
                      {s.name} <span className="text-xs text-slate-500">· {s.zone} · {s.id}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        <Confirm field="schools" d={d} setD={setD} />
      </div>
      <div>
        <label className="label" htmlFor="reason">{t("reason_category")}</label>
        <select id="reason" className="input" value={d.reason} onChange={(e) => set({ reason: e.target.value as ApplyDraft["reason"] }, "reason")}>
          {REASONS.map((r) => (
            <option key={r} value={r}>{t(`reason_${r}` as DictKey)}</option>
          ))}
        </select>
        <Confirm field="reason" d={d} setD={setD} />
      </div>
      <div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={d.evidence_ok} onChange={(e) => set({ evidence_ok: e.target.checked }, "evidence")} />
          {t("evidence_ok")}
        </label>
        <Confirm field="evidence" d={d} setD={setD} />
      </div>
      <p className="text-xs text-slate-600">{t("confirm_fields")}</p>
      <ErrorBox error={err} />
      <button className="btn" disabled={!allConfirmed} onClick={() => void submit()}>{t("submit")}</button>
    </div>
  );
}

function Confirm({ field, d, setD }: { field: string; d: ApplyDraft; setD: (f: (x: ApplyDraft) => ApplyDraft) => void }) {
  const { t } = useI18n();
  return (
    <label className="mt-1 flex items-center gap-2 text-xs text-teal-900">
      <input type="checkbox" checked={Boolean(d.confirmed[field])} onChange={(e) => setD((x) => ({ ...x, confirmed: { ...x.confirmed, [field]: e.target.checked } }))} />
      {t("confirm_field")}
    </label>
  );
}

function insertAt<T>(a: T[], x: T, i: number): T[] {
  const b = a.filter((y) => y !== x);
  b.splice(Math.min(i, b.length), 0, x);
  return b.slice(0, 5);
}

function swap<T>(a: T[], i: number, j: number): T[] {
  const b = [...a];
  [b[i], b[j]] = [b[j], b[i]];
  return b;
}

// ------------------------------------------------------------------ upload (photo / voice / PDF) with live status

export interface IntakeJob {
  id: string;
  /** queued, "<step>:<state>" while running, then awaiting_teacher_confirmation | blocked | failed | confirmed */
  status: string;
  steps?: Array<{ name: string; status: string; [k: string]: unknown }>;
  result?: {
    preferred_schools: string[];
    reason: string;
    language?: string;
    needs_officer_judgement?: boolean;
    school_choices?: SchoolChoice[];
  };
  reason?: string;
  error?: string;
}

const JOB_DONE = ["awaiting_teacher_confirmation", "blocked", "failed", "confirmed"];

export function IntakeUpload({ onExtracted }: { onExtracted: (job: IntakeJob) => void }) {
  const { t, lang } = useI18n();
  const { teacherId } = useAuth();
  const api = useApi();
  const [job, setJob] = useState<IntakeJob | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const handed = useRef<string | null>(null);
  const [pollN, setPollN] = useState(0);

  useEffect(() => {
    if (!job || JOB_DONE.includes(job.status)) return;
    // Keep polling through a transient error (503 busy, 502): back off for Retry-After, then try again.
    const wait = err instanceof ApiError && err.status >= 500 ? (err.retryAfter || 10) * 1000 : 2500;
    if (err && !(err instanceof ApiError && err.status >= 500)) return;
    const id = window.setTimeout(async () => {
      try {
        const next = await api<IntakeJob>(`/intake/jobs/${encodeURIComponent(job.id)}`);
        setErr(null);
        setJob(next);
      } catch (e) {
        setErr(e);
        setPollN((n) => n + 1);
      }
    }, wait);
    return () => window.clearTimeout(id);
  }, [job, api, err, pollN]);

  useEffect(() => {
    if (job?.result && job.status === "awaiting_teacher_confirmation" && handed.current !== job.id) {
      handed.current = job.id;
      onExtracted(job);
    }
  }, [job, onExtracted]);

  async function upload(file: File) {
    setErr(null);
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("teacher_id", teacherId || "");
      form.append("language", lang);
      setJob(await api<IntakeJob>("/intake/upload", { method: "POST", form }));
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  const bad = job && (job.status === "blocked" || job.status === "failed");
  return (
    <div className="space-y-3">
      <label className="label" htmlFor="up">{t("upload_form")}</label>
      <input
        id="up"
        type="file"
        accept="image/*,application/pdf,audio/*"
        capture="environment"
        className="block w-full text-sm file:mr-3 file:rounded-lg file:border-0 file:bg-teal-700 file:px-3 file:py-2 file:text-white"
        disabled={busy}
        onChange={(e) => e.target.files?.[0] && void upload(e.target.files[0])}
      />
      <ErrorBox error={err} />
      {(busy || (job && !JOB_DONE.includes(job.status) && !(err && !(err instanceof ApiError && err.status >= 500)))) && (
        <Loading hint={t("wait_upload")} />
      )}
      {job && (
        <div className="rounded-lg bg-slate-50 p-3 text-sm" aria-live="polite">
          <p className="font-semibold">{t("upload_status")}: {job.status.replace(/_/g, " ")}</p>
          <ol className="mt-1 space-y-0.5">
            {(job.steps || []).map((s) => (
              <li key={s.name} className="flex gap-2">
                <span>{s.status === "done" ? "✓" : s.status === "failed" || s.status === "blocked" ? "✗" : "…"}</span>
                <span>{s.name.replace(/_/g, " ")}</span>
                <span className="text-xs text-slate-500">{s.status.replace(/_/g, " ")}</span>
              </li>
            ))}
          </ol>
          {job.status === "awaiting_teacher_confirmation" && <p className="mt-1 text-teal-800">{t("upload_ready")}</p>}
          {bad && <p className="mt-1 text-red-700">{job.reason || job.error || job.status}</p>}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ status, letter, why-not, appeal

export function useLatestPlan() {
  const api = useApi();
  return useLoad(async () => {
    const plans = await api<PlanSummary[]>("/plans");
    const sorted = [...plans].sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
    return sorted.find((p) => p.status === "approved") || sorted[0] || null;
  }, []);
}

export function MyStatus() {
  const { t } = useI18n();
  const { teacherId } = useAuth();
  const api = useApi();
  const teacher = useLoad(() => api<Teacher>(`/teachers/${encodeURIComponent(teacherId!)}`), [teacherId]);
  const plan = useLatestPlan();
  const item = useLoad(
    async () => (await api<PlanItem[]>(`/plans/${plan.data!.plan_id}/items?person_id=${encodeURIComponent(teacherId!)}`))[0] || null,
    [plan.data?.plan_id, teacherId],
  );
  if (teacher.loading) return <Loading />;
  return (
    <div className="space-y-2 text-sm">
      <ErrorBox error={teacher.error} onRetry={teacher.reload} />
      {teacher.data && (
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
          <dt className="text-slate-500">{t("teacher_id")}</dt>
          <dd>{teacher.data.id}</dd>
          <dt className="text-slate-500">{t("school")}</dt>
          <dd>{String(teacher.data.post_id).split("|")[0]}</dd>
          <dt className="text-slate-500">{t("preferred_schools")}</dt>
          <dd>{teacher.data.request?.preferred_schools?.join(", ") || t("none")}</dd>
          <dt className="text-slate-500">{t("status")}</dt>
          <dd>{teacher.data.request?.status || (teacher.data.request ? "submitted" : t("none"))}</dd>
        </dl>
      )}
      {plan.data && item.data && (
        <p className="rounded-lg bg-teal-50 p-2">
          {t("plan")} {plan.data.status}: {item.data.moved ? `→ ${item.data.to_school}` : "–"}
          {item.data.granted && item.data.rank ? ` (#${item.data.rank})` : ""}
        </p>
      )}
    </div>
  );
}

export function LetterView() {
  const { t, lang } = useI18n();
  const { teacherId } = useAuth();
  const api = useApi();
  const plan = useLatestPlan();
  const planQ = plan.data?.plan_id ? `&plan_id=${encodeURIComponent(plan.data.plan_id)}` : "";
  const letter = useLoad(
    () => api<Letter>(`/letters/${encodeURIComponent(teacherId!)}?lang=${lang}${planQ}`),
    [teacherId, lang, plan.loading ? null : `p${planQ}`],
  );
  const [audio, setAudio] = useState<string | null>(null);
  const [audioErr, setAudioErr] = useState<unknown>(null);

  useEffect(() => () => {
    if (audio) URL.revokeObjectURL(audio);
  }, [audio]);

  async function readAloud() {
    setAudioErr(null);
    try {
      // audio/wav, keyed by the person (not the letter)
      const blob = await api<Blob>(`/letters/${encodeURIComponent(teacherId!)}/audio?lang=${lang}${planQ}`, { raw: true });
      setAudio(URL.createObjectURL(blob));
    } catch (e) {
      setAudioErr(e);
    }
  }

  if (letter.loading || plan.loading) return <Loading />;
  if (letter.error) {
    const notFound = errorText(letter.error).startsWith("404");
    return notFound ? <p className="text-sm text-slate-500">{t("no_letter")}</p> : <ErrorBox error={letter.error} onRetry={letter.reload} />;
  }
  if (!letter.data) return null;
  const L = letter.data;
  const audit = L.audit;
  return (
    <div className="space-y-3">
      {L.language !== "en" && L.language_review && (
        <p className="text-xs text-amber-800">{t("letter_review_note")} ({L.language_review})</p>
      )}
      <article lang={L.language} className="whitespace-pre-wrap rounded-lg border border-slate-200 bg-white p-4 text-sm leading-relaxed">
        {L.text}
      </article>
      {audit && (
        <div className="text-xs text-slate-500">
          <p>
            {t("auditor")}: {audit.pass ? "✓" : "✗"} {claimCount(audit.checked_claims) !== null ? `· ${claimCount(audit.checked_claims)} ${t("claims_checked")}` : ""}
          </p>
          {!audit.pass && audit.failures.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-red-700">
              {audit.failures.map((f, i) => (
                <li key={i}>{typeof f === "string" ? f : JSON.stringify(f)}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      <button className="btn-ghost" onClick={() => void readAloud()}>🔊 {t("read_aloud")}</button>
      {audio && <audio controls autoPlay src={audio} className="w-full" />}
      <ErrorBox error={audioErr} />
    </div>
  );
}

export function WhyNotMine() {
  const { t } = useI18n();
  const { teacherId } = useAuth();
  const api = useApi();
  const plan = useLatestPlan();
  const [res, setRes] = useState<WhyNot | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="space-y-2">
      <button
        className="btn-ghost"
        disabled={!plan.data || busy}
        onClick={async () => {
          setBusy(true);
          setErr(null);
          try {
            setRes(await api<WhyNot>(`/plans/${plan.data!.plan_id}/why-not/${encodeURIComponent(teacherId!)}`));
          } catch (e) {
            setErr(e);
          } finally {
            setBusy(false);
          }
        }}
      >
        {t("why_not")}
      </button>
      {busy && <Loading />}
      <ErrorBox error={err} />
      {res && <WhyNotView w={res} />}
    </div>
  );
}

export function AppealDraft() {
  const { t } = useI18n();
  return (
    <div className="space-y-2">
      <p className="text-sm text-slate-600">{t("appeal_help")}</p>
      <SahayaChat intent="appeal_draft" />
    </div>
  );
}
