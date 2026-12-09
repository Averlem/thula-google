"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { useAuth } from "@/lib/auth";
import { FIREBASE_ENABLED } from "@/lib/config";
import { LANGS, useI18n } from "@/lib/i18n";
import type { DictKey } from "@/lib/i18n/en";
import type { Role } from "@/lib/types";

const NAV: Array<{ href: string; key: DictKey; roles: Role[] }> = [
  { href: "/teacher/", key: "view_teacher", roles: ["teacher", "admin"] },
  { href: "/principal/", key: "view_principal", roles: ["principal", "admin"] },
  { href: "/board/", key: "view_board", roles: ["board", "admin"] },
  { href: "/ministry/", key: "view_ministry", roles: ["ministry", "board", "admin"] },
  { href: "/public/", key: "view_public", roles: ["public", "teacher", "principal", "board", "ministry", "admin"] },
];

export function Banner() {
  const { t } = useI18n();
  return (
    <div role="note" className="bg-amber-100 px-4 py-1.5 text-center text-xs font-medium text-amber-900">
      {t("banner")}
    </div>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const { t, lang, setLang } = useI18n();
  const auth = useAuth();
  const path = usePathname();
  return (
    <>
      <Banner />
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-4 py-2">
          <Link href="/" className="flex items-center gap-2 font-semibold text-teal-800">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/icon.svg" alt="" width={28} height={28} />
            <span>{t("app_name")}</span>
            <span className="hidden text-xs font-normal text-slate-500 sm:inline">· {t("tagline")}</span>
          </Link>
          <nav className="flex flex-1 flex-wrap gap-1 text-sm" aria-label="Views">
            {NAV.filter((n) => n.roles.includes(auth.role)).map((n) => (
              <Link
                key={n.href}
                href={n.href}
                className={`rounded-md px-2 py-1 ${path?.startsWith(n.href) ? "bg-teal-50 font-semibold text-teal-800" : "text-slate-600 hover:bg-slate-50"}`}
              >
                {t(n.key)}
              </Link>
            ))}
          </nav>
          <label className="flex items-center gap-1 text-xs text-slate-500">
            <span className="sr-only">{t("language")}</span>
            <select className="rounded-md border border-slate-300 px-1 py-1 text-sm" value={lang} onChange={(e) => setLang(e.target.value as typeof lang)}>
              {LANGS.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.label}
                </option>
              ))}
            </select>
          </label>
          <SessionMenu />
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-5">{children}</main>
      <footer className="mx-auto max-w-7xl px-4 pb-6 text-xs text-slate-500">
        {t("ai_proposes")} · {FIREBASE_ENABLED ? "" : `${t("demo_mode")} · `}Thula · AI Kasthiram 2026 ·{" "}
        <Link href="/privacy/" className="underline hover:text-teal-800">{t("privacy")}</Link>
      </footer>
    </>
  );
}

function SessionMenu() {
  const { t } = useI18n();
  const auth = useAuth();
  const [open, setOpen] = useState(false);
  if (!auth.ready) return null;
  return (
    <div className="relative">
      <button className="btn-ghost" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        {auth.role === "public" ? t("sign_in") : `${auth.role}${auth.teacherId ? ` · ${auth.teacherId}` : ""}${auth.schoolId ? ` · ${auth.schoolId}` : ""}`}
      </button>
      {open && (
        <div className="absolute right-0 z-50 mt-2 w-72 rounded-xl border border-slate-200 bg-white p-3 shadow-lg">
          {auth.role !== "public" && (
            <button className="btn-ghost mb-3 w-full" onClick={() => void auth.signOut().then(() => setOpen(false))}>
              {t("sign_out")}
            </button>
          )}
          {auth.mode === "firebase" ? <FirebaseSignIn onDone={() => setOpen(false)} /> : <DemoSwitcher onDone={() => setOpen(false)} />}
        </div>
      )}
    </div>
  );
}

function FirebaseSignIn({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<string | null>(null);
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault();
        setErr(null);
        signIn(email, pw).then(onDone).catch((x: Error) => setErr(x.message));
      }}
    >
      <label className="label" htmlFor="em">{t("email")}</label>
      <input id="em" className="input" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />
      <label className="label" htmlFor="pw">{t("password")}</label>
      <input id="pw" className="input" type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} />
      {err && <p className="text-xs text-red-700">{err}</p>}
      <button className="btn w-full" type="submit">{t("sign_in")}</button>
    </form>
  );
}

function DemoSwitcher({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const auth = useAuth();
  const [role, setRole] = useState<Role>(auth.role === "public" ? "board" : auth.role);
  const [teacher, setTeacher] = useState(auth.teacherId || "");
  const [school, setSchool] = useState(auth.schoolId || "");
  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-500">{t("demo_mode")}</p>
      <label className="label" htmlFor="rl">{t("role")}</label>
      <select id="rl" className="input" value={role} onChange={(e) => setRole(e.target.value as Role)}>
        {(["teacher", "principal", "board", "ministry", "admin", "public"] as Role[]).map((r) => (
          <option key={r} value={r}>{r}</option>
        ))}
      </select>
      {role === "teacher" && (
        <>
          <label className="label" htmlFor="tid">{t("teacher_id")}</label>
          <input id="tid" className="input" placeholder="T00042" value={teacher} onChange={(e) => setTeacher(e.target.value.trim())} />
        </>
      )}
      {role === "principal" && (
        <>
          <label className="label" htmlFor="sid">{t("school_id")}</label>
          <input id="sid" className="input" placeholder="S5001" value={school} onChange={(e) => setSchool(e.target.value.trim())} />
        </>
      )}
      <button
        className="btn w-full"
        onClick={() => {
          auth.setDemo({ role, teacherId: role === "teacher" ? teacher || null : null, schoolId: role === "principal" ? school || null : null });
          onDone();
        }}
      >
        {t("continue")}
      </button>
    </div>
  );
}

/** Shows children only for allowed roles; otherwise a prompt to sign in or switch role. */
export function RoleGate({ roles, children }: { roles: Role[]; children: ReactNode }) {
  const { t } = useI18n();
  const auth = useAuth();
  if (!auth.ready) return null;
  if (!roles.includes(auth.role)) {
    return (
      <div className="card text-sm text-slate-600">
        {t("choose_role")}: {roles.filter((r) => r !== "admin").join(", ")} → {t("sign_in")} ↗
      </div>
    );
  }
  return <>{children}</>;
}
