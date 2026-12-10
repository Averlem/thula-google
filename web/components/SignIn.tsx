"use client";
// Firebase sign-in: email/password, optional Google / Apple (accounts that already exist), and the
// authenticator-app second step. Shown only when the app runs with Firebase Auth (cloud mode).
import { useEffect, useState } from "react";
import type { MultiFactorResolver } from "firebase/auth";
import { SecondFactorNeeded, useAuth, type Provider, type TotpSetup } from "@/lib/auth";
import { AUTH_PROVIDERS, MFA_STATE } from "@/lib/config";
import { useI18n } from "@/lib/i18n";
import { authErrorKey } from "@/lib/authErrors";
import type { DictKey } from "@/lib/i18n/en";

const CODE_RE = /^\d{6}$/;

function CodeInput({ id, value, onChange }: { id: string; value: string; onChange: (v: string) => void }) {
  const { t } = useI18n();
  return (
    <>
      <label className="label" htmlFor={id}>{t("two_step_code")}</label>
      <input
        id={id}
        className="input text-center font-mono text-lg tracking-[0.4em]"
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="\d{6}"
        maxLength={6}
        autoFocus
        value={value}
        onChange={(e) => onChange(e.target.value.replace(/\D/g, "").slice(0, 6))}
      />
    </>
  );
}

function ProviderMark({ p }: { p: Provider }) {
  return p === "google" ? (
    <svg aria-hidden viewBox="0 0 24 24" className="h-4 w-4">
      <path fill="#4285F4" d="M22.5 12.3c0-.8-.1-1.5-.2-2.2H12v4.2h5.9a5 5 0 0 1-2.2 3.3v2.7h3.5c2.1-1.9 3.3-4.7 3.3-8Z" />
      <path fill="#34A853" d="M12 23c3 0 5.5-1 7.2-2.7l-3.5-2.7c-1 .7-2.2 1-3.7 1-2.9 0-5.3-1.9-6.2-4.5H2.2v2.8A11 11 0 0 0 12 23Z" />
      <path fill="#FBBC05" d="M5.8 14.1a6.6 6.6 0 0 1 0-4.2V7.1H2.2a11 11 0 0 0 0 9.8l3.6-2.8Z" />
      <path fill="#EA4335" d="M12 5.4c1.6 0 3 .6 4.2 1.6l3.1-3.1A11 11 0 0 0 2.2 7.1l3.6 2.8C6.7 7.3 9.1 5.4 12 5.4Z" />
    </svg>
  ) : (
    <svg aria-hidden viewBox="0 0 24 24" className="h-4 w-4" fill="currentColor">
      <path d="M16.4 12.6c0-2.6 2.1-3.8 2.2-3.9-1.2-1.8-3.1-2-3.7-2-1.6-.2-3.1.9-3.9.9s-2-.9-3.4-.9a5 5 0 0 0-4.2 2.6c-1.8 3.1-.5 7.7 1.3 10.2.8 1.2 1.8 2.6 3.1 2.5 1.3 0 1.7-.8 3.3-.8 1.5 0 1.9.8 3.3.8s2.2-1.2 3-2.5c.9-1.4 1.3-2.7 1.3-2.8-.1 0-2.7-1-2.7-4.1ZM13.9 5c.7-.8 1.2-2 1-3.1-1 0-2.2.7-2.9 1.5-.6.7-1.2 1.9-1 3 1.1.1 2.2-.6 2.9-1.4Z" />
    </svg>
  );
}

export function FirebaseSignIn({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const { signIn, signInWith, finishSecondFactor } = useAuth();
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<DictKey | null>(null);
  const [resolver, setResolver] = useState<MultiFactorResolver | null>(null);

  const attempt = (p: Promise<void>) => {
    setErr(null);
    setBusy(true);
    p.then(onDone)
      .catch((x: unknown) => {
        if (x instanceof SecondFactorNeeded) setResolver(x.resolver);
        else setErr(authErrorKey(x));
      })
      .finally(() => setBusy(false));
  };

  if (resolver) {
    return (
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (CODE_RE.test(code)) attempt(finishSecondFactor(resolver, code));
        }}
      >
        <p className="font-display font-bold text-kumkum-900">{t("two_step")}</p>
        <CodeInput id="mfa-in" value={code} onChange={setCode} />
        {err && <p role="alert" className="text-xs text-red-700">{t(err)}</p>}
        <button className="btn w-full" type="submit" disabled={busy || !CODE_RE.test(code)}>{t("two_step_verify")}</button>
        <button className="btn-ghost w-full" type="button" onClick={() => { setResolver(null); setCode(""); setErr(null); }}>{t("back")}</button>
      </form>
    );
  }

  return (
    <div className="space-y-3">
      {AUTH_PROVIDERS.length > 0 && (
        <>
          <div className="space-y-2">
            {AUTH_PROVIDERS.map((p) => (
              <button
                key={p}
                type="button"
                disabled={busy}
                onClick={() => attempt(signInWith(p))}
                className={`flex min-h-11 w-full items-center justify-center gap-2 rounded-full border px-4 text-sm font-semibold transition disabled:opacity-60 ${
                  p === "apple" ? "border-black bg-black text-white hover:bg-slate-800" : "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"
                }`}
              >
                <ProviderMark p={p} />
                {t(p === "google" ? "continue_google" : "continue_apple")}
              </button>
            ))}
            <p className="text-[11px] leading-snug text-slate-500">{t("signin_existing_only")}</p>
          </div>
          <div className="flex items-center gap-2 text-xs text-slate-500" aria-hidden>
            <span className="h-px flex-1 bg-slate-200" />{t("or_continue")}<span className="h-px flex-1 bg-slate-200" />
          </div>
        </>
      )}
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          attempt(signIn(email, pw));
        }}
      >
        <label className="label" htmlFor="em">{t("email")}</label>
        <input id="em" className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <label className="label" htmlFor="pw">{t("password")}</label>
        <input id="pw" className="input" type="password" autoComplete="current-password" required value={pw} onChange={(e) => setPw(e.target.value)} />
        {err && <p role="alert" className="text-xs text-red-700">{t(err)}</p>}
        <button className="btn w-full" type="submit" disabled={busy}>{t("sign_in")}</button>
      </form>
    </div>
  );
}

/** Set up the authenticator app for the signed-in account (Identity Platform TOTP). */
export function TwoStepPanel() {
  const { t } = useI18n();
  const auth = useAuth();
  const [setup, setSetup] = useState<TotpSetup | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [err, setErr] = useState<DictKey | null>(null);

  useEffect(() => {
    if (!setup) return;
    let live = true;
    import("qrcode")
      .then((q) => q.toDataURL(setup.uri, { margin: 1, width: 176 }))
      .then((u) => live && setQr(u))
      .catch(() => live && setQr(null));
    return () => {
      live = false;
    };
  }, [setup]);

  if (MFA_STATE === "DISABLED" || auth.mode !== "firebase" || auth.role === "public") return null;

  const run = (p: Promise<unknown>) => {
    setErr(null);
    setBusy(true);
    return p.catch((x: unknown) => { setErr(authErrorKey(x)); throw x; }).finally(() => setBusy(false));
  };

  return (
    <section aria-labelledby="two-step-h" className="mt-3 space-y-2 border-t border-ola-200 pt-3">
      <p id="two-step-h" className="text-sm font-semibold text-kumkum-900">{t("two_step")}</p>
      {done ? (
        <p role="status" className="text-xs text-emerald-800">{t("two_step_done")}</p>
      ) : auth.mfaEnrolled ? (
        <p className="text-xs text-emerald-800">{t("two_step_on")}</p>
      ) : !setup ? (
        <>
          <p className="text-xs text-slate-600">{t("two_step_off")}</p>
          <button className="btn-ghost w-full" disabled={busy} onClick={() => void run(auth.startTotpSetup().then(setSetup)).catch(() => {})}>
            {t("two_step_setup")}
          </button>
        </>
      ) : (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (CODE_RE.test(code)) void run(auth.finishTotpSetup(setup, code).then(() => setDone(true))).catch(() => {});
          }}
        >
          <p className="text-xs text-slate-600">{t("two_step_scan")}</p>
          {qr && (
            // eslint-disable-next-line @next/next/no-img-element -- a data: URL made in the browser; next/image adds nothing here
            <img src={qr} alt={t("two_step_setup")} width={176} height={176} className="mx-auto rounded-lg border border-ola-200" />
          )}
          <p className="text-[11px] text-slate-500">{t("two_step_key")}:</p>
          <code className="block select-all break-all rounded bg-ola-50 px-2 py-1 text-center font-mono text-xs">{setup.secretKey}</code>
          <CodeInput id="mfa-setup" value={code} onChange={setCode} />
          <button className="btn w-full" type="submit" disabled={busy || !CODE_RE.test(code)}>{t("two_step_verify")}</button>
        </form>
      )}
      {err && <p role="alert" className="text-xs text-red-700">{t(err)}</p>}
    </section>
  );
}
