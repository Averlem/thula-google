"use client";
// Lazy Firebase initialisation. Nothing here runs unless NEXT_PUBLIC_FIREBASE_* is configured.
import type { FirebaseApp } from "firebase/app";
import type { AppCheck } from "firebase/app-check";
import type { Auth } from "firebase/auth";
import { APPCHECK_SITE_KEY, FIREBASE_ENABLED, firebaseConfig } from "./config";

let app: FirebaseApp | null = null;
let auth: Auth | null = null;
let appCheck: AppCheck | null = null;

export async function getFirebase(): Promise<{ app: FirebaseApp; auth: Auth; appCheck: AppCheck | null } | null> {
  if (!FIREBASE_ENABLED || typeof window === "undefined") return null;
  if (!app) {
    const { initializeApp, getApps } = await import("firebase/app");
    app = getApps()[0] ?? initializeApp(firebaseConfig);
    const { getAuth } = await import("firebase/auth");
    auth = getAuth(app);
    if (APPCHECK_SITE_KEY) {
      const { initializeAppCheck, ReCaptchaEnterpriseProvider } = await import("firebase/app-check");
      appCheck = initializeAppCheck(app, {
        provider: new ReCaptchaEnterpriseProvider(APPCHECK_SITE_KEY),
        isTokenAutoRefreshEnabled: true,
      });
    }
  }
  return { app: app!, auth: auth!, appCheck };
}

export async function appCheckToken(): Promise<string | null> {
  const fb = await getFirebase();
  if (!fb?.appCheck) return null;
  try {
    const { getToken } = await import("firebase/app-check");
    return (await getToken(fb.appCheck, false)).token;
  } catch {
    return null;
  }
}
