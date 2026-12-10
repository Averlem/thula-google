import type { DictKey } from "./i18n/en.ts";

/** Firebase error codes → plain words; anything else gets the generic line (raw messages are not for people). */
export function authErrorKey(e: unknown): DictKey {
  const code = (e as { code?: string })?.code || "";
  if (["auth/invalid-credential", "auth/wrong-password", "auth/user-not-found", "auth/invalid-email"].includes(code)) return "err_wrong_login";
  if (["auth/invalid-verification-code", "auth/missing-code", "auth/invalid-totp-code"].includes(code)) return "err_wrong_code";
  if (["auth/admin-restricted-operation", "auth/account-exists-with-different-credential", "auth/user-disabled"].includes(code)) return "err_no_account";
  if (["auth/popup-closed-by-user", "auth/popup-blocked", "auth/cancelled-popup-request"].includes(code)) return "err_popup";
  if (code === "auth/requires-recent-login") return "err_recent_login";
  if (code === "auth/too-many-requests") return "err_too_many";
  if (code === "auth/network-request-failed") return "err_network";
  return "err_generic";
}
