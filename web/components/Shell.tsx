"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "@/lib/auth";
import { FIREBASE_ENABLED } from "@/lib/config";
import { LANGS, useI18n } from "@/lib/i18n";
import type { DictKey } from "@/lib/i18n/en";
import type { Role } from "@/lib/types";
import { LiyapathBand, ThulaLogo, ThulaMark } from "./lanka";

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
    <div role="note" className="bg-kamatha-100 px-4 py-1.5 text-center text-xs font-medium text-kamatha-700">
      <span className="mr-1.5 inline-block size-1.5 rounded-full bg-kamatha-500 align-middle" />
      {t("banner")}
    </div>
  );
}

/** Segmented language switch with a sliding gold pill. */
function LangSwitch() {
  const { t, lang, setLang } = useI18n();
  const idx = Math.max(0, LANGS.findIndex((l) => l.code === lang));
  return (
    <div role="radiogroup" aria-label={t("language")} className="relative grid grid-cols-3 rounded-full border border-ola-300 bg-ola-100 p-0.5 text-sm">
      <span
        aria-hidden
        className="absolute inset-y-0.5 left-0.5 w-[calc((100%-4px)/3)] rounded-full bg-kumkum-700 shadow transition-transform duration-300 ease-out"
        style={{ transform: `translateX(${idx * 100}%)` }}
      />
      {LANGS.map((l) => (
        <button
          key={l.code}
          role="radio"
          aria-checked={lang === l.code}
          lang={l.code}
          onClick={() => setLang(l.code)}
          className={`relative z-10 min-h-9 rounded-full px-3 py-1 font-medium transition-colors ${lang === l.code ? "text-ola-50" : "text-kumkum-800 hover:text-kumkum-600"}`}
        >
          {l.label}
        </button>
      ))}
    </div>
  );
}

function useScrolled(threshold = 12): boolean {
  const [s, setS] = useState(false);
  useEffect(() => {
    const on = () => setS(window.scrollY > threshold);
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, [threshold]);
  return s;
}

export function Shell({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const auth = useAuth();
  const path = usePathname();
  const scrolled = useScrolled();
  return (
    <>
      <Banner />
      <header
        className={`sticky top-0 z-40 border-b bg-ola-50/90 backdrop-blur-md transition-[box-shadow,border-color] duration-300 ${
          scrolled ? "border-ola-300 shadow-[0_6px_20px_-12px_rgb(74_22_22/0.35)]" : "border-transparent"
        }`}
      >
        <div className={`mx-auto flex max-w-7xl flex-wrap items-center gap-x-4 gap-y-2 px-4 transition-[padding] duration-300 ${scrolled ? "py-1.5" : "py-3"}`}>
          <Link href="/" aria-label={t("app_name")} className="group rounded-lg">
            <ThulaLogo size={scrolled ? 36 : 44} sub={t("tagline")} className="transition-all duration-300" />
          </Link>
          <nav className="order-last flex basis-full flex-wrap gap-1 text-sm md:order-none md:flex-1 md:basis-auto md:justify-center" aria-label="Views">
            {NAV.filter((n) => n.roles.includes(auth.role)).map((n) => {
              const active = path?.startsWith(n.href);
              return (
                <Link
                  key={n.href}
                  href={n.href}
                  aria-current={active ? "page" : undefined}
                  className={`relative rounded-full px-3 py-1.5 transition ${active ? "bg-kumkum-700 font-semibold text-ola-50 shadow-sm" : "text-slate-700 hover:bg-kamatha-100 hover:text-kumkum-800"}`}
                >
                  {t(n.key)}
                </Link>
              );
            })}
          </nav>
          <span className="flex-1 md:hidden" />
          <LangSwitch />
          <SessionMenu />
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">{children}</main>
      <footer className="mt-10">
        <LiyapathBand tone="maroon" className="opacity-70" />
        <div className="bg-kumkum-900 text-ola-200">
          <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-6 text-sm sm:flex-row sm:flex-wrap sm:items-center sm:gap-4">
            <ThulaLogo size={34} light />
            <span className="flex-1">
              {t("ai_proposes")} · {FIREBASE_ENABLED ? "" : `${t("demo_mode")} · `}AI Kasthiram 2026
            </span>
            <Link href="/privacy/" className="underline decoration-kamatha-400 underline-offset-4 hover:text-kamatha-200">{t("privacy")}</Link>
          </div>
        </div>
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
        <div className="absolute right-0 z-50 mt-2 w-72 animate-[rise_.25s_ease-out_both] rounded-2xl border border-ola-300 bg-white p-4 shadow-xl">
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
      <div className="card page-enter mx-auto flex max-w-lg flex-col items-center gap-3 py-10 text-center text-sm text-slate-600">
        <ThulaMark size={64} animated />
        <p className="font-display text-xl font-bold text-kumkum-900">{auth.role === "public" ? t("sign_in") : t("not_your_view")}</p>
        <p>
          {auth.role === "public" ? t("choose_role") : t("view_for")}:{" "}
          <span className="font-semibold text-kumkum-800">{roles.filter((r) => r !== "admin").join(", ")}</span>
        </p>
        {auth.role !== "public" && (
          <p>
            {t("signed_in_as")}: <span className="font-semibold">{auth.role}</span>
          </p>
        )}
      </div>
    );
  }
  return <>{children}</>;
}
