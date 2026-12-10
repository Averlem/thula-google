import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import { fileURLToPath } from "node:url";
import { createJiti } from "jiti";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { API_BASE } from "../lib/config.ts";
import { clearDraft, loadDraft, saveDraft } from "../lib/drafts.ts";
import en, { type Dict } from "../lib/i18n/en.ts";
import si from "../lib/i18n/si.ts";
import type { Lang } from "../lib/types.ts";
import { citationHref, claimCount, matchLines, parseBbox, parsePairs, schoolsFromRows } from "../lib/util.ts";

// Node strips types but these modules also use TS parameter properties, JSX and Next's @ alias.
const load = createJiti(import.meta.url, {
  fsCache: false,
  jsx: { runtime: "automatic" },
  alias: { "@": fileURLToPath(new URL("../", import.meta.url)) },
});
const { ApiError, apiFetch, errorText } = load("../lib/api.ts") as typeof import("../lib/api.ts");
const { ErrorBox } = load("../components/ui.tsx") as typeof import("../components/ui.tsx");
const { DICTS, I18nProvider, useI18n } = load("../lib/i18n/index.tsx") as typeof import("../lib/i18n/index.tsx");

function reply(t: TestContext, response: Response) {
  return t.mock.method(globalThis, "fetch", async () => response);
}

async function fetchError(t: TestContext, response: Response) {
  reply(t, response);
  try {
    await apiFetch("/ask", {});
  } catch (error) {
    assert.ok(error instanceof ApiError);
    return error;
  }
  assert.fail("Expected apiFetch to reject the response");
}

function errorMarkup(error: unknown) {
  return renderToStaticMarkup(createElement(I18nProvider, null, createElement(ErrorBox, { error })));
}

function installWindow(t: TestContext, value: unknown) {
  const previous = Object.getOwnPropertyDescriptor(globalThis, "window");
  Object.defineProperty(globalThis, "window", { configurable: true, value });
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, "window", previous);
    else Reflect.deleteProperty(globalThis, "window");
  });
}

function draftStorage(t: TestContext) {
  const entries = new Map<string, string>();
  const localStorage = {
    getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => entries.set(key, value),
    removeItem: (key: string) => entries.delete(key),
  };
  installWindow(t, { localStorage });
  return localStorage;
}

async function configWith(t: TestContext, env: NodeJS.ProcessEnv) {
  // Each config is evaluated once, as in a fresh build with just these public settings.
  t.mock.property(process, "env", { ...env });
  return await import(new URL(`../lib/config.ts?case=${encodeURIComponent(t.name)}`, import.meta.url).href) as typeof import("../lib/config.ts");
}

/** A bodyless request joins a relative path, forwards auth and decodes JSON. */
test("apiFetch defaults to GET and preserves the query and auth headers", async (t) => {
  const fetch = reply(t, Response.json({ schools: [] }));
  const headers = { "X-Demo-Role": "board" };
  assert.deepEqual(await apiFetch("public/results?zone=Hatton", headers), { schools: [] });
  assert.equal(fetch.mock.callCount(), 1);
  const [url, init] = fetch.mock.calls[0].arguments;
  assert.ok(init);
  assert.equal(url, API_BASE + "/public/results?zone=Hatton");
  assert.equal(init.method, "GET");
  assert.deepEqual(init.headers, headers);
  assert.equal(init.body, undefined);
});

/** A JSON false is a payload and must survive serialization without changing caller headers. */
test("apiFetch posts a false JSON body", async (t) => {
  const fetch = reply(t, Response.json({}));
  const headers = Object.freeze({ "X-Demo-Role": "board" });
  await apiFetch("/requests", headers, { body: false });
  const [url, init] = fetch.mock.calls[0].arguments;
  assert.ok(init);
  assert.equal(url, API_BASE + "/requests");
  assert.equal(init.method, "POST");
  assert.equal(init.body, "false");
  assert.deepEqual(init.headers, { "X-Demo-Role": "board", "Content-Type": "application/json" });
});

/** Form submissions preserve their fields and let fetch assign the multipart boundary. */
test("apiFetch sends FormData with the caller's method", async (t) => {
  const fetch = reply(t, Response.json({}));
  const form = new FormData();
  form.append("language", "ta");
  await apiFetch("/intake", {}, { method: "PUT", form });
  const [, init] = fetch.mock.calls[0].arguments;
  assert.ok(init);
  assert.equal(init.method, "PUT");
  assert.equal(init.body, form);
  assert.equal(new Headers(init.headers).has("Content-Type"), false);
});

/** An empty successful response can be consumed without a JSON parsing error. */
test("apiFetch resolves a 204 response to undefined", async (t) => {
  reply(t, new Response(null, { status: 204 }));
  assert.equal(await apiFetch("/requests", {}), undefined);
});

/** Raw downloads return the original bytes and media type. */
test("apiFetch returns a blob for a raw response", async (t) => {
  const bytes = Uint8Array.of(0, 255, 128);
  reply(t, new Response(bytes, { headers: { "Content-Type": "application/pdf" } }));
  const blob = await apiFetch<Blob>("/circular", {}, { raw: true });
  assert.ok(blob instanceof Blob);
  assert.equal(blob.type, "application/pdf");
  assert.deepEqual(new Uint8Array(await blob.arrayBuffer()), bytes);
});

/** The busy notice uses the delay from the API's Retry-After header. */
test("503 displays the service's retry delay", async (t) => {
  const error = await fetchError(t, Response.json({ detail: "Model at capacity" }, {
    status: 503, headers: { "Retry-After": "17" },
  }));
  assert.equal(error.status, 503);
  assert.equal(error.retryAfter, 17);
  assert.ok(errorMarkup(error).includes(en.err_busy.replace("{s}", "17")));
});

/** A malformed retry delay leaves the display's 30-second default in effect. */
test("503 with an invalid Retry-After uses the default delay", async (t) => {
  const error = await fetchError(t, new Response(null, {
    status: 503, headers: { "Retry-After": "unknown" },
  }));
  assert.equal(error.retryAfter, null);
  assert.ok(errorMarkup(error).includes(en.err_busy.replace("{s}", "30")));
});

/** A non-JSON gateway failure preserves the HTTP reason and displays the upstream notice. */
test("502 displays the upstream error", async (t) => {
  const error = await fetchError(t, new Response("Gateway unavailable", { status: 502, statusText: "Bad Gateway" }));
  assert.equal(error.status, 502);
  assert.equal(error.message, "Bad Gateway");
  assert.equal(error.retryAfter, null);
  assert.ok(errorMarkup(error).includes(en.err_upstream));
});

for (const [status, detail] of [[401, "Sign in required"], [403, "Board role required"], [404, "School not found"]] as const) {
  /** An API refusal preserves the server's explanation together with its status code. */
  test(`${status} retains the server's error message`, async (t) => {
    const error = await fetchError(t, Response.json({ detail }, { status }));
    assert.equal(error.status, status);
    assert.equal(error.detail, detail);
    assert.equal(errorText(error), `${status}: ${detail}`);
    assert.ok(errorMarkup(error).includes(`${status}: ${detail}`));
  });
}

/** Structured validation errors retain their field information in the printable detail. */
test("apiFetch preserves structured error details", async (t) => {
  const detail = [{ loc: ["body", "language"], msg: "Unknown language" }];
  const error = await fetchError(t, Response.json({ detail }, { status: 422 }));
  assert.deepEqual(JSON.parse(error.message), detail);
});

/** Transport errors and non-Error rejections can both be shown as text. */
test("errorText handles errors without an HTTP status", () => {
  assert.equal(errorText(new TypeError("Network unavailable")), "Network unavailable");
  assert.equal(errorText("Disconnected"), "Disconnected");
});

/** Server rendering can load, save and clear a form without browser storage. */
test("draft operations tolerate a missing window", (t) => {
  installWindow(t, undefined);
  saveDraft("apply", { reason: "sample" });
  clearDraft("apply");
  assert.deepEqual(loadDraft("apply", { reason: "" }), { reason: "" });
});

/** Reloading an older form preserves saved choices and fills in newly introduced fields. */
test("drafts merge saved fields with new defaults", (t) => {
  draftStorage(t);
  const saved = { schools: ["S1"] };
  saveDraft("apply", saved);
  saved.schools.push("S2");
  const defaults = { schools: [] as string[], evidence_ok: false };
  assert.deepEqual(loadDraft("apply", defaults), { schools: ["S1"], evidence_ok: false });
  assert.deepEqual(defaults, { schools: [], evidence_ok: false });
});

/** Clearing one form preserves another draft and unrelated storage with the same bare key. */
test("clearDraft only removes the named draft", (t) => {
  const storage = draftStorage(t);
  storage.setItem("apply", "unrelated");
  saveDraft("apply", { reason: "sample" });
  saveDraft("chat", { msgs: ["sample"] });
  clearDraft("apply");
  assert.deepEqual(loadDraft("apply", {}), {});
  assert.deepEqual(loadDraft("chat", {}), { msgs: ["sample"] });
  assert.equal(storage.getItem("apply"), "unrelated");
});

/** A damaged entry cannot stop the form opening with its defaults. */
test("loadDraft recovers from corrupt JSON", (t) => {
  const storage = draftStorage(t);
  storage.setItem("thula:draft:apply", "{");
  assert.deepEqual(loadDraft("apply", { schools: [] }), { schools: [] });
});

/** Storage access denied by the browser leaves loading and saving best-effort. */
test("loadDraft and saveDraft tolerate blocked storage", (t) => {
  installWindow(t, { get localStorage() { throw new DOMException("Storage blocked", "SecurityError"); } });
  saveDraft("apply", { schools: ["S1"] });
  assert.deepEqual(loadDraft("apply", { schools: [] }), { schools: [] });
});

/** A successful submission can finish its draft cleanup when browser storage is blocked. */
test("clearDraft tolerates blocked storage", { todo: "BUG: clearDraft propagates a storage SecurityError after submission" }, (t) => {
  installWindow(t, { get localStorage() { throw new DOMException("Storage blocked", "SecurityError"); } });
  assert.doesNotThrow(() => clearDraft("apply"));
});

/** Production uses the same-origin API sidecar with demo auth when Firebase is unconfigured. */
test("production config defaults to the same-origin API", async (t) => {
  const config = await configWith(t, { NODE_ENV: "production" });
  assert.equal(config.API_BASE, "/api");
  assert.equal(config.FIREBASE_ENABLED, false);
});

/** Local builds default to localhost and cannot enable Firebase with just two identifiers. */
test("development config uses localhost and requires the Firebase app ID", async (t) => {
  const config = await configWith(t, {
    NODE_ENV: "development", NEXT_PUBLIC_FIREBASE_API_KEY: "sample-key", NEXT_PUBLIC_FIREBASE_PROJECT_ID: "sample-project",
  });
  assert.equal(config.API_BASE, "http://localhost:8080");
  assert.equal(config.FIREBASE_ENABLED, false);
});

/** Public build settings select a custom API prefix and enable configured Firebase auth. */
test("config trims a custom API base and enables configured Firebase", async (t) => {
  const config = await configWith(t, {
    NODE_ENV: "production", NEXT_PUBLIC_API_BASE: "/custom/api/",
    NEXT_PUBLIC_FIREBASE_API_KEY: "sample-key", NEXT_PUBLIC_FIREBASE_PROJECT_ID: "sample-project",
    NEXT_PUBLIC_FIREBASE_APP_ID: "sample-app",
  });
  assert.equal(config.API_BASE, "/custom/api");
  assert.equal(config.FIREBASE_ENABLED, true);
});

/** Rendered on the server the provider uses English, and an unknown key falls back to the key itself. */
test("i18n renders English by default and falls back to the key", () => {
  function Labels() {
    const { t: translate, lang } = useI18n();
    // @ts-expect-error Simulate an unknown key reaching the provider at runtime.
    const unknown = translate("missing_test_label");
    return [lang, translate("retry"), unknown].join("|");
  }
  const text = renderToStaticMarkup(createElement(I18nProvider, null, createElement(Labels)));
  assert.equal(text, ["en", en.retry, "missing_test_label"].join("|"));
});

/** The provider's lookup (selected language, then English) gives text for every key in Sinhala and Tamil. */
test("i18n lookup resolves every key in si and ta", () => {
  for (const lang of ["si", "ta"] as Lang[]) {
    const dict = DICTS[lang] as Partial<Dict>;
    for (const key of Object.keys(en) as Array<keyof Dict>) {
      const value = dict[key] ?? en[key];
      assert.equal(typeof value, "string", `${lang}.${String(key)}`);
      assert.ok(value.length > 0, `${lang}.${String(key)} is empty`);
    }
  }
  assert.equal((DICTS.si as Partial<Dict>).retry, si.retry);
});

/** A normalized bounding box requires a number in each of its four coordinate slots. */
test("parseBbox rejects a missing coordinate", { todo: "BUG: an empty coordinate is parsed as zero" }, () => {
  assert.equal(parseBbox("0,,1,1"), null);
});

/** A custom separator accepts zero, trims labels and drops empty or non-finite entries. */
test("parsePairs handles a custom separator and non-finite values", () => {
  assert.deepEqual(parsePairs(" A : 0, B : 0.75, :4, C:, D:Infinity, E:NaN", ":"), { A: 0, B: 0.75 });
});

/** Each override must consist of a key and a number separated once. */
test("parsePairs drops a value with an extra separator", { todo: "BUG: parsePairs silently ignores trailing fields" }, () => {
  assert.deepEqual(parsePairs("Hatton=40=bad,Walapane=35"), { Walapane: 35 });
});

/** A quote with a changed ending still matches its normalized 40-character prefix. */
test("matchLines uses the prefix when the full quote is absent", () => {
  const lines = [{ text: "Teachers with at least" }, { text: "five years at this school qualify." }, { text: "Next clause." }];
  const quote = "TEACHERS\u200bWITH at least five years at this school may transfer.";
  assert.deepEqual([...matchLines(lines, quote)], [0, 1]);
});

/** Missing map labels fall back to the school ID and an empty zone while zero coordinates survive. */
test("schoolsFromRows preserves zero coordinates with missing labels", () => {
  assert.deepEqual(schoolsFromRows([{ school_id: "S1", name: "", zone: null, lat: 0, lon: 0 }]), [
    { id: "S1", name: "S1", zone: "", school_class: "", lat: 0, lon: 0 },
  ]);
});

/** Stored circular citations take precedence over their external URI and default to page one. */
test("citationHref uses page one when a stored citation has no page", () => {
  assert.equal(citationHref({ document: "sample.en", page: null, uri: "https://example.invalid/circular" }),
    "/circular/?id=sample.en&page=1");
});

/** A known count of zero stays distinct from an absent audit for both supported claim shapes. */
test("claimCount distinguishes an empty audit from a missing count", () => {
  assert.equal(claimCount(0), 0);
  assert.equal(claimCount([]), 0);
  assert.equal(claimCount(null), null);
});
