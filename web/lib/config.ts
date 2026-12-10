// Build-time public configuration (NEXT_PUBLIC_* are inlined by Next.js at build).
// Cloud builds set NEXT_PUBLIC_API_BASE=/api: nginx in thula-web forwards /api/ to the API sidecar on 127.0.0.1:8081
// (same origin, behind Identity-Aware Proxy); Firebase Hosting rewrites /api/** only when public_access = true.
// Local development keeps http://localhost:8080.
const DEFAULT_API_BASE = process.env.NODE_ENV === "production" ? "/api" : "http://localhost:8080";
export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE || DEFAULT_API_BASE).replace(/\/$/, "");

export const firebaseConfig = {
  apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY || "",
  authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN || "",
  projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID || "",
  appId: process.env.NEXT_PUBLIC_FIREBASE_APP_ID || "",
  storageBucket: process.env.NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET || "",
};

export const FIREBASE_ENABLED = Boolean(firebaseConfig.apiKey && firebaseConfig.projectId && firebaseConfig.appId);
export const APPCHECK_SITE_KEY = process.env.NEXT_PUBLIC_APPCHECK_SITE_KEY || "";
export const AI_BACKEND = (process.env.NEXT_PUBLIC_AI_BACKEND || "vertex") as "vertex" | "google";
export const AI_LOCATION = process.env.NEXT_PUBLIC_AI_LOCATION || "global";
export const LIVE_MODEL = process.env.NEXT_PUBLIC_LIVE_MODEL || "gemini-live-2.5-flash-native-audio";
export const MAPS_KEY = process.env.NEXT_PUBLIC_MAPS_KEY || "";

export const VOICE_SESSION_CAP_MS = 5 * 60 * 1000;

/** Extra sign-in options shown when configured in Identity Platform (Terraform sets these at build time). */
export const AUTH_PROVIDERS = (process.env.NEXT_PUBLIC_AUTH_PROVIDERS || "")
  .split(",")
  .map((p) => p.trim())
  .filter((p): p is "google" | "apple" => p === "google" || p === "apple");
/** Two-step verification (authenticator app) in Identity Platform: DISABLED | ENABLED | MANDATORY. */
export const MFA_STATE = process.env.NEXT_PUBLIC_MFA || "DISABLED";
