"use client";
import Link from "next/link";
import { useI18n } from "@/lib/i18n";
import type { DictKey } from "@/lib/i18n/en";

const VIEWS: Array<{ href: string; key: DictKey; icon: string }> = [
  { href: "/teacher/", key: "view_teacher", icon: "🧑‍🏫" },
  { href: "/principal/", key: "view_principal", icon: "🏫" },
  { href: "/board/", key: "view_board", icon: "⚖️" },
  { href: "/ministry/", key: "view_ministry", icon: "🏛️" },
  { href: "/public/", key: "view_public", icon: "📊" },
];

export default function Home() {
  const { t } = useI18n();
  return (
    <div className="space-y-6">
      <section className="rounded-2xl bg-gradient-to-br from-teal-700 to-teal-900 p-6 text-white">
        <h1 className="text-2xl font-semibold">Thula · තුලා · துலா</h1>
        <p className="mt-2 max-w-3xl text-teal-50">{t("home_intro")}</p>
        <p className="mt-3 text-sm text-teal-100">{t("ai_proposes")}</p>
      </section>
      <section>
        <h2 className="mb-3 text-sm font-semibold text-slate-600">{t("choose_role")}</h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {VIEWS.map((v) => (
            <Link key={v.href} href={v.href} className="card flex items-center gap-3 hover:border-teal-400">
              <span aria-hidden className="text-2xl">{v.icon}</span>
              <span className="font-medium text-teal-900">{t(v.key)}</span>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}
