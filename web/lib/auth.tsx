"use client";
// Two modes:
//  - Firebase Auth (cloud): email/password demo accounts; role/teacher_id/school_id come from custom claims.
//  - Local demo (no Firebase config): a role switcher; the API trusts X-Demo-* headers in local mode only.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { FIREBASE_ENABLED } from "./config";
import { appCheckToken, getFirebase } from "./firebase";
import type { Role } from "./types";

export interface Session {
  mode: "firebase" | "demo";
  role: Role;
  uid: string | null;
  email: string | null;
  teacherId: string | null;
  schoolId: string | null;
  ready: boolean;
}

interface AuthApi extends Session {
  signIn: (email: string, password: string) => Promise<void>;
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
};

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
      const { onIdTokenChanged } = await import("firebase/auth");
      unsub = onIdTokenChanged(fb.auth, async (user) => {
        if (!user) {
          setS({ ...DEFAULT, mode: "firebase", ready: true });
          return;
        }
        const res = await user.getIdTokenResult();
        const c = res.claims as Record<string, unknown>;
        setS({
          mode: "firebase",
          role: ((c.role as Role) || "public") as Role,
          uid: user.uid,
          email: user.email,
          teacherId: (c.teacher_id as string) || null,
          schoolId: (c.school_id as string) || null,
          ready: true,
        });
      });
    })();
    return () => unsub?.();
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const fb = await getFirebase();
    if (!fb) throw new Error("Firebase is not configured");
    const { signInWithEmailAndPassword } = await import("firebase/auth");
    await signInWithEmailAndPassword(fb.auth, email, password);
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

  const value = useMemo<AuthApi>(() => ({ ...s, signIn, signOut, setDemo, headers }), [s, signIn, signOut, setDemo, headers]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthApi {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
