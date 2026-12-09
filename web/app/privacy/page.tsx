"use client";
// Privacy notice. Every statement is checked against the repo: regions from infra/regions.tf (README "Regions"),
// 30-day upload deletion from infra/storage.tf, redaction scope from guard/README.md and api/thula/intake/jobs.py,
// append-only audit log from api/thula/store.py. Update this page when any of those change.
import type { ReactNode } from "react";
import { useI18n } from "@/lib/i18n";
import type { DictKey } from "@/lib/i18n/en";

const ELSEWHERE: DictKey[] = [
  "privacy_where_docai",
  "privacy_where_search",
  "privacy_where_gemini",
  "privacy_where_translation",
  "privacy_where_speech",
  "privacy_where_firebase",
];

export default function PrivacyPage() {
  const { t, lang } = useI18n();
  return (
    <article className="card mx-auto max-w-3xl space-y-5 text-sm leading-relaxed text-slate-700">
      <header className="space-y-2">
        <h1 className="text-xl font-semibold text-teal-900">{t("privacy")}</h1>
        {lang !== "en" && <p className="text-xs text-amber-800">{t("letter_review_note")}</p>}
        <p>{t("privacy_intro")}</p>
      </header>
      <Part title={t("privacy_data_h")}>
        <p>{t("privacy_synthetic")}</p>
        <p>{t("privacy_schools")}</p>
        <p>
          {t("privacy_osm")}{" "}
          <a className="text-teal-800 underline" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">
            openstreetmap.org/copyright
          </a>
        </p>
      </Part>
      <Part title={t("privacy_law_h")}>
        <p>{t("privacy_pdpa")}</p>
      </Part>
      <Part title={t("privacy_where_h")}>
        <p>{t("privacy_where_default")}</p>
        <ul className="list-disc space-y-1 pl-5">
          {ELSEWHERE.map((k) => (
            <li key={k}>{t(k)}</li>
          ))}
        </ul>
      </Part>
      <Part title={t("privacy_protect_h")}>
        <ul className="list-disc space-y-1 pl-5">
          <li>{t("privacy_uploads")}</li>
          <li>{t("privacy_guard")}</li>
          <li className="font-medium text-amber-900">{t("privacy_guard_scope")}</li>
          <li>{t("privacy_roles")}</li>
          <li>{t("privacy_audit")}</li>
        </ul>
      </Part>
      <Part title={t("privacy_contact_h")}>
        <p>{t("privacy_contact")}</p>
      </Part>
    </article>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h2 className="text-base font-semibold text-teal-900">{title}</h2>
      {children}
    </section>
  );
}
