"use client";
import { useState } from "react";
import { RoleGate } from "@/components/Shell";
import { SchoolName, useSchoolNames } from "@/components/shared";
import { ErrorBox, Loading, Section, useLoad } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import type { SchoolDetail, TeacherRequest } from "@/lib/types";

export default function PrincipalPage() {
  return (
    <RoleGate roles={["principal", "admin"]}>
      <Principal />
    </RoleGate>
  );
}

function Principal() {
  const { t } = useI18n();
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
    <div className="grid gap-4 lg:grid-cols-2">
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
                <th>subject</th>
                <th>medium</th>
                <th>level</th>
                <th className="text-right">{t("required")}</th>
                <th className="text-right">{t("staffed")}</th>
              </tr>
            </thead>
            <tbody>
              {school.data.posts.map((p) => (
                <tr key={p.post_id} className={p.staffed < p.required ? "bg-red-50" : undefined}>
                  <td>{p.subject}</td>
                  <td>{p.medium}</td>
                  <td>{p.level}</td>
                  <td className="text-right tabular-nums">{p.required}</td>
                  <td className="text-right tabular-nums">{p.staffed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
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
