"use client";
import { useState } from "react";
import { RoleGate } from "@/components/Shell";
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
  if (!schoolId) return <p className="text-sm text-slate-500">{t("school_id")}?</p>;
  const pending = (reqs.data || []).filter((r) => r.status !== "confirmed");
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Section title={`${t("pending_requests")} (${pending.length})`}>
        {reqs.loading && <Loading />}
        <ErrorBox error={reqs.error || err} onRetry={reqs.reload} />
        <ul className="space-y-3">
          {(reqs.data || []).map((r) => (
            <li key={r.teacher_id} className="rounded-lg border border-slate-200 p-3 text-sm">
              <div className="flex justify-between">
                <span className="font-medium">{r.teacher_id}</span>
                <span className="text-xs text-slate-500">{r.status || "submitted"} · {r.source}</span>
              </div>
              <p className="text-slate-600">{t("preferred_schools")}: {r.preferred_schools.join(", ")}</p>
              <p className="text-slate-600">{t("reason")}: {r.reason}</p>
              {r.status !== "confirmed" ? (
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
              ) : (
                <p className="mt-1 text-xs text-green-800">✓ {t("confirmed")}</p>
              )}
            </li>
          ))}
        </ul>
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
