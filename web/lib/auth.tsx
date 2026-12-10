"use client";
// Two modes:
//  - Firebase Auth (cloud): email/password demo accounts, optionally Sign in with Google / Apple for accounts that
//    already exist, and optional two-step verification with an authenticator app (TOTP);
//    role/teacher_id/school_id come from custom claims.
//  - Local demo (no Firebase config): a role switcher; the API trusts X-Demo-* headers in local mode only.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { FIREBASE_ENABLED } from "./config";
import { appCheckToken, getFirebase } from "./firebase";
import type { MultiFactorResolver, TotpSecret } from "firebase/auth";
import type { Role } from "./types";

export interface Session {
  mode: "firebase" | "demo";
  role: Role;
  uid: string | null;
  email: string | null;
  teacherId: string | null;
  schoolId: string | null;
  ready: boolean;
  /** an authenticator app is set up for this account */
  mfaEnrolled: boolean;
  /** this session's sign-in used the second step */
  mfaUsed: boolean;
}

export type Provider = "google" | "apple";

/** Sign-in that needs the authenticator code next. */
export class SecondFactorNeeded extends Error {
  constructor(public resolver: MultiFactorResolver) {
    super("second factor needed");
  }
}

export interface TotpSetup {
  secret: TotpSecret;
  secretKey: string;
  uri: string;
}

interface AuthApi extends Session {
  signIn: (email: string, password: string) => Promise<void>;
  signInWith: (p: Provider) => Promise<void>;
  /** finish a sign-in that threw SecondFactorNeeded, with the 6-digit code from the authenticator app */
  finishSecondFactor: (resolver: MultiFactorResolver, code: string) => Promise<void>;
  startTotpSetup: () => Promise<TotpSetup>;
  finishTotpSetup: (setup: TotpSetup, code: string) => Promise<void>;
  signOut: () => Promise<void>;
  setDemo: (p: { role: Role; teacherId?: string | null; schoolId?: string | null }) => void;
  headers: () => Promise<Record<string, string>>;
}

const DEMO_KEY = "thula:demo-session";
const DEFAULT: Session = {
  mode: FIREBASE_ENABLED ? "firebase" : "demo",
  role: "public",
  uid: null,
  email: null,
  teacherId: null,
  schoolId: null,
  ready: false,
  mfaEnrolled: false,
  mfaUsed: false,
};

/** Rethrow Firebase's "second factor required" as SecondFactorNeeded; other errors as they are. */
async function secondFactorOr(e: unknown): Promise<never> {
  if ((e as { code?: string })?.code === "auth/multi-factor-auth-required") {
    const fb = await getFirebase();
    const { getMultiFactorResolver } = await import("firebase/auth");
    throw new SecondFactorNeeded(getMultiFactorResolver(fb!.auth, e as Parameters<typeof getMultiFactorResolver>[1]));
  }
  throw e;
}

const Ctx = createContext<AuthApi | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [s, setS] = useState<Session>(DEFAULT);

  useEffect(() => {
    if (!FIREBASE_ENABLED) {
      let saved: Partial<Session> = {};
      try {
        saved = JSON.parse(window.localStorage.getItem(DEMO_KEY) || "{}");
      } catch {
        /* ignore */
      }
      // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time hydrate from localStorage
      setS({ ...DEFAULT, ...saved, mode: "demo", ready: true });
      return;
    }
    let unsub: (() => void) | undefined;
    (async () => {
      const fb = await getFirebase();
      if (!fb) return;
      const { onIdTokenChanged, multiFactor } = await import("firebase/auth");
      unsub = onIdTokenChanged(fb.auth, async (user) => {
        if (!user) {
          setS({ ...DEFAULT, mode: "firebase", ready: true });
          return;
        }
        const res = await user.getIdTokenResult();
        const c = res.claims as Record<string, unknown>;
        const fbClaim = (c.firebase as Record<string, unknown>) || {};
        setS({
          mode: "firebase",
          role: ((c.role as Role) || "public") as Role,
          uid: user.uid,
          email: user.email,
          teacherId: (c.teacher_id as string) || null,
          schoolId: (c.school_id as string) || null,
          ready: true,
          mfaEnrolled: multiFactor(user).enrolledFactors.length > 0,
          mfaUsed: Boolean(fbClaim.sign_in_second_factor),
        });
      });
    })();
    return () => unsub?.();
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const fb = await getFirebase();
    if (!fb) throw new Error("Firebase is not configured");
    const { signInWithEmailAndPassword } = await import("firebase/auth");
    await signInWithEmailAndPassword(fb.auth, email, password).catch(secondFactorOr);
  }, []);

  const signInWith = useCallback(async (p: Provider) => {
    const fb = await getFirebase();
    if (!fb) throw new Error("Firebase is not configured");
    const { GoogleAuthProvider, OAuthProvider, signInWithPopup } = await import("firebase/auth");
    const provider = p === "google" ? new GoogleAuthProvider() : new OAuthProvider("apple.com");
    if (provider instanceof OAuthProvider) provider.addScope("email");
    await signInWithPopup(fb.auth, provider).catch(secondFactorOr);
  }, []);

  const finishSecondFactor = useCallback(async (resolver: MultiFactorResolver, code: string) => {
    const { TotpMultiFactorGenerator } = await import("firebase/auth");
    const hint = resolver.hints.find((h) => h.factorId === TotpMultiFactorGenerator.FACTOR_ID);
    if (!hint) throw new Error("This account's second step is not an authenticator app.");
    await resolver.resolveSignIn(TotpMultiFactorGenerator.assertionForSignIn(hint.uid, code));
  }, []);

  const startTotpSetup = useCallback(async (): Promise<TotpSetup> => {
    const fb = await getFirebase();
    const user = fb?.auth.currentUser;
    if (!user) throw new Error("Sign in first.");
    const { multiFactor, TotpMultiFactorGenerator } = await import("firebase/auth");
    const secret = await TotpMultiFactorGenerator.generateSecret(await multiFactor(user).getSession());
    return { secret, secretKey: secret.secretKey, uri: secret.generateQrCodeUrl(user.email || user.uid, "Thula") };
  }, []);

  const finishTotpSetup = useCallback(async (setup: TotpSetup, code: string) => {
    const fb = await getFirebase();
    const user = fb?.auth.currentUser;
    if (!user) throw new Error("Sign in first.");
    const { multiFactor, TotpMultiFactorGenerator } = await import("firebase/auth");
    await multiFactor(user).enroll(TotpMultiFactorGenerator.assertionForEnrollment(setup.secret, code), "Authenticator app");
    await user.getIdToken(true); // refresh, so the session shows two-step as set up
    setS((x) => ({ ...x, mfaEnrolled: true }));
  }, []);

  const signOut = useCallback(async () => {
    if (FIREBASE_ENABLED) {
      const fb = await getFirebase();
      if (fb) {
        const { signOut: so } = await import("firebase/auth");
        await so(fb.auth);
      }
    } else {
      window.localStorage.removeItem(DEMO_KEY);
      setS({ ...DEFAULT, mode: "demo", ready: true });
    }
  }, []);

  const setDemo = useCallback((p: { role: Role; teacherId?: string | null; schoolId?: string | null }) => {
    const next: Session = {
      ...DEFAULT,
      mode: "demo",
      ready: true,
      role: p.role,
      teacherId: p.teacherId ?? null,
      schoolId: p.schoolId ?? null,
    };
    window.localStorage.setItem(DEMO_KEY, JSON.stringify({ role: next.role, teacherId: next.teacherId, schoolId: next.schoolId }));
    setS(next);
  }, []);

  const headers = useCallback(async (): Promise<Record<string, string>> => {
    const h: Record<string, string> = {};
    if (s.mode === "firebase") {
      const fb = await getFirebase();
      const user = fb?.auth.currentUser;
      // Not "Authorization": behind Identity-Aware Proxy that header belongs to IAP. The API reads X-Firebase-Auth.
      if (user) h["X-Firebase-Auth"] = `Bearer ${await user.getIdToken()}`;
      const ac = await appCheckToken();
      if (ac) h["X-Firebase-AppCheck"] = ac;
    } else if (s.role !== "public") {
      h["X-Demo-Role"] = s.role;
      if (s.teacherId) h["X-Demo-Teacher"] = s.teacherId;
      if (s.schoolId) h["X-Demo-School"] = s.schoolId;
    }
    return h;
  }, [s.mode, s.role, s.teacherId, s.schoolId]);

  const value = useMemo<AuthApi>(
    () => ({ ...s, signIn, signInWith, finishSecondFactor, startTotpSetup, finishTotpSetup, signOut, setDemo, headers }),
    [s, signIn, signInWith, finishSecondFactor, startTotpSetup, finishTotpSetup, signOut, setDemo, headers],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthApi {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
