"use client";
import { useState } from "react";
import { PageHero } from "@/components/PageHero";
import { IconPrincipal } from "@/components/lanka";
import { RoleGate } from "@/components/Shell";
import { SchoolName, StaffingStatus, useSchoolNames } from "@/components/shared";
import { ErrorBox, Loading, Section, useLoad } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import type { SchoolDetail, StaffingConfirmation, TeacherRequest } from "@/lib/types";

export default function PrincipalPage() {
  return (
    <RoleGate roles={["principal", "admin"]}>
      <Principal />
    </RoleGate>
  );
}

function Principal() {
  const { t, tc } = useI18n();
  const { schoolId } = useAuth();
  const api = useApi();
  const reqs = useLoad(() => api<TeacherRequest[]>(`/requests?school_id=${encodeURIComponent(schoolId!)}`), [schoolId]);
  const school = useLoad(() => api<SchoolDetail>(`/schools/${encodeURIComponent(schoolId!)}`), [schoolId]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  const names = useSchoolNames();
  if (!schoolId) return <p className="text-sm text-slate-500">{t("school_id")}?</p>;
  const all = reqs.data || [];
  const pending = all.filter((r) => (r.status || "submitted") === "submitted");
  const confirmed = all.filter((r) => r.status === "confirmed");
  return (
    <div className="grid gap-4 lg:grid-cols-2 [&>*]:min-w-0">
      <div className="lg:col-span-2">
        <PageHero Icon={IconPrincipal} title={t("view_principal")} line={t("view_principal_d")} />
      </div>
      <Section title={`${t("waiting_confirmation")} (${pending.length})`}>
        {reqs.loading && <Loading />}
        <ErrorBox error={reqs.error || err} onRetry={reqs.reload} />
        {!reqs.loading && pending.length === 0 && <p className="text-sm text-slate-500">{t("none")}</p>}
        <ul className="space-y-3">
          {pending.map((r) => (
            <li key={r.teacher_id} className="rounded-lg border border-slate-200 p-3 text-sm">
              <RequestInfo r={r} names={names} />
              <div className="mt-2 flex gap-2">
                <input
                  className="input"
                  placeholder={t("reason")}
                  aria-label={t("reason")}
                  value={notes[r.teacher_id] || ""}
                  onChange={(e) => setNotes({ ...notes, [r.teacher_id]: e.target.value })}
                />
                <button
                  className="btn"
                  disabled={!(notes[r.teacher_id] || "").trim()}
                  onClick={async () => {
                    setErr(null);
                    try {
                      await api(`/requests/${encodeURIComponent(r.teacher_id)}/confirm`, { body: { note: notes[r.teacher_id] } });
                      reqs.reload();
                    } catch (e) {
                      setErr(e);
                    }
                  }}
                >
                  {t("confirm_request")}
                </button>
              </div>
            </li>
          ))}
        </ul>
        {confirmed.length > 0 && (
          <details className="mt-4">
            <summary className="cursor-pointer text-sm font-semibold text-slate-700">{t("already_confirmed")} ({confirmed.length})</summary>
            <ul className="mt-2 space-y-2">
              {confirmed.map((r) => (
                <li key={r.teacher_id} className="rounded-lg border border-slate-200 p-3 text-sm">
                  <RequestInfo r={r} names={names} />
                  <p className="mt-1 text-xs text-green-800">✓ {t("confirmed")}{r.note ? ` · ${r.note}` : ""}</p>
                </li>
              ))}
            </ul>
          </details>
        )}
      </Section>
      <Section title={`${t("staffing")} · ${school.data?.name || schoolId}`}>
        {school.loading && <Loading />}
        <ErrorBox error={school.error} onRetry={school.reload} />
        {school.data && (
          <table className="tbl">
            <thead>
              <tr>
                <th>{t("col_subject")}</th>
                <th>{t("col_medium")}</th>
                <th>{t("col_level")}</th>
                <th className="text-right">{t("required")}</th>
                <th className="text-right">{t("staffed")}</th>
              </tr>
            </thead>
            <tbody>
              {school.data.posts.map((p) => (
                <tr key={p.post_id} className={p.staffed < p.required ? "bg-red-50" : undefined}>
                  <td>{tc("subj_", p.subject)}</td>
                  <td>{tc("med_", p.medium)}</td>
                  <td>{tc("lvl_", p.level)}</td>
                  <td className="text-right tabular-nums">{p.required}</td>
                  <td className="text-right tabular-nums">{p.staffed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <StaffingConfirm schoolId={schoolId} />
      </Section>
    </div>
  );
}

/** Principal confirms the school's staffing needs (or flags a problem) before the Transfer Board plans. */
function StaffingConfirm({ schoolId }: { schoolId: string }) {
  const { t } = useI18n();
  const api = useApi();
  const path = `/schools/${encodeURIComponent(schoolId)}/staffing-confirmation`;
  const conf = useLoad(() => api<StaffingConfirmation>(path), [schoolId]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);

  async function send(status: "confirmed" | "flagged") {
    setBusy(true);
    setErr(null);
    try {
      conf.setData(await api<StaffingConfirmation>(path, { body: { status, note } }));
      setNote("");
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-4 space-y-2 border-t border-slate-100 pt-3 text-sm">
      <StaffingStatus c={conf.data} />
      <ErrorBox error={conf.error || err} onRetry={conf.error ? conf.reload : undefined} />
      <p className="text-xs text-slate-500">{t("staffing_confirm_hint")}</p>
      <div className="flex flex-wrap gap-2">
        <input
          className="input min-w-0 flex-1"
          placeholder={t("staffing_flag_note")}
          aria-label={t("staffing_flag_note")}
          maxLength={500}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <button className="btn" disabled={busy || conf.loading} onClick={() => void send("confirmed")}>
          {t("staffing_confirm")}
        </button>
        <button className="btn-danger" disabled={busy || conf.loading || !note.trim()} onClick={() => void send("flagged")}>
          {t("staffing_flag")}
        </button>
      </div>
    </div>
  );
}

function RequestInfo({ r, names }: { r: TeacherRequest; names: Record<string, string> }) {
  const { t } = useI18n();
  return (
    <>
      <div className="flex justify-between">
        <span className="font-medium">{r.teacher_id}</span>
        <span className="text-xs text-slate-500">{r.status || "submitted"}{r.source ? ` · ${r.source}` : ""}</span>
      </div>
      <p className="text-slate-600">
        {t("preferred_schools")}:{" "}
        {r.preferred_schools.map((id, i) => (
          <span key={id}>
            {i > 0 && ", "}
            <SchoolName id={id} names={names} />
          </span>
        ))}
      </p>
      <p className="text-slate-600">{t("reason")}: {r.reason}</p>
    </>
  );
}
