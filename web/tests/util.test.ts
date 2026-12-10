import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import en from "../lib/i18n/en.ts";
import si from "../lib/i18n/si.ts";
import ta from "../lib/i18n/ta.ts";
import { chainPath, citationHref, claimCount, estimateAfter, matchLines, parseBbox, parsePairs, schoolsFromRows, vacancyColor } from "../lib/util.ts";

test("si and ta dictionaries have exactly the English keys, none empty", () => {
  const keys = Object.keys(en).sort();
  for (const [name, d] of [["si", si], ["ta", ta]] as const) {
    assert.deepEqual(Object.keys(d).sort(), keys, name);
    for (const [k, v] of Object.entries(d)) assert.ok(String(v).trim().length > 0, `${name}.${k} empty`);
  }
});

test("demo banner present in all languages", () => {
  for (const d of [en, si, ta]) assert.ok(d.banner.length > 10);
});

test("parseBbox accepts normalised boxes only", () => {
  assert.deepEqual(parseBbox("0.1,0.2,0.9,0.3"), [0.1, 0.2, 0.9, 0.3]);
  assert.equal(parseBbox("0.1,0.2,1.5,0.3"), null);
  assert.equal(parseBbox("a,b"), null);
  assert.equal(parseBbox(null), null);
});

test("parsePairs drops invalid pairs", () => {
  assert.deepEqual(parsePairs("Hatton=40, Walapane = 35, bad, x=y"), { Hatton: 40, Walapane: 35 });
  assert.deepEqual(parsePairs("Hatton|ta=0.9"), { "Hatton|ta": 0.9 });
});

test("vacancy colours", () => {
  assert.equal(vacancyColor(0), "#16a34a");
  assert.equal(vacancyColor(1), "#f59e0b");
  assert.equal(vacancyColor(3), "#dc2626");
  assert.equal(vacancyColor(undefined), "#94a3b8");
});

test("chain path follows recruit -> A -> B -> C", () => {
  const fx = JSON.parse(readFileSync(new URL("../fixtures/plan.json", import.meta.url), "utf8"));
  assert.deepEqual(chainPath(fx.chain), ["SA", "SB", "SC"]);
  assert.deepEqual(chainPath({ links: [{ ...fx.chain.links[1] }] }), ["SA", "SB"]);
  assert.deepEqual(chainPath(null), []);
});

test("matchLines finds a quote that starts and ends mid-line, and bbox overlap", () => {
  const lines = [
    { text: "2.4 Other categories apply. It should be", bbox: null },
    { text: "considered that schools are classified", bbox: [0.1, 0.5, 0.9, 0.52] as [number, number, number, number] },
    { text: "under the above 5 categories. Next clause", bbox: null },
    { text: "3.2 unrelated", bbox: [0.1, 0.8, 0.9, 0.82] as [number, number, number, number] },
  ];
  const q = "It should be considered that schools are classified under the above 5 categories.";
  assert.deepEqual([...matchLines(lines, q)].sort(), [0, 1, 2]);
  assert.deepEqual([...matchLines(lines, "", [0, 0.79, 1, 0.83])], [3]);
  assert.equal(matchLines(lines, "not on this page at all").size, 0);
});

test("estimateAfter moves vacancies with placements and departures, floored at 0", () => {
  const before = { A: 2, B: 0, C: 1 };
  const items = [
    { moved: true, from_school: "B", to_school: "A" },
    { moved: true, from_school: null, to_school: "C" },
    { moved: true, from_school: null, to_school: "C" },
    { moved: false, from_school: "A", to_school: "A" },
  ];
  assert.deepEqual(estimateAfter(before, items), { A: 1, B: 1, C: 0 });
});

test("schoolsFromRows keeps rows with a location", () => {
  const s = schoolsFromRows([
    { school_id: "S1", name: "One", zone: "Z", lat: 7.1, lon: 80.6 },
    { school_id: "S2", name: "Two", zone: "Z", lat: null, lon: null },
  ]);
  assert.equal(s.length, 1);
  assert.equal(s[0].id, "S1");
});

test("citationHref links stored circulars to the viewer, http sources out, gs:// nowhere", () => {
  assert.equal(citationHref({ document: "nttp-2007-en", page: 3 }), "/circular/?id=nttp-2007-en&page=3");
  assert.equal(citationHref({ document: "projects/x/documents/y", uri: "https://example.org/a.pdf" }), "https://example.org/a.pdf");
  assert.equal(citationHref({ uri: "gs://bucket/a.pdf" }), undefined);
});

test("claimCount reads the Auditor's count (a number from the API) or a list", () => {
  assert.equal(claimCount(7), 7);
  assert.equal(claimCount([1, 2]), 2);
  assert.equal(claimCount(undefined), null);
});

test("sign-in errors become plain words, never raw Firebase messages", async () => {
  const { authErrorKey } = await import("../lib/authErrors.ts");
  assert.equal(authErrorKey({ code: "auth/invalid-credential" }), "err_wrong_login");
  assert.equal(authErrorKey({ code: "auth/invalid-verification-code" }), "err_wrong_code");
  assert.equal(authErrorKey({ code: "auth/admin-restricted-operation" }), "err_no_account");
  assert.equal(authErrorKey({ code: "auth/popup-blocked" }), "err_popup");
  assert.equal(authErrorKey({ code: "auth/network-request-failed" }), "err_network");
  assert.equal(authErrorKey(new Error("boom")), "err_generic");
  assert.equal(authErrorKey(undefined), "err_generic");
  for (const k of ["err_wrong_login", "err_wrong_code", "err_no_account", "err_popup", "err_network", "err_generic"]) assert.ok(k in en, k);
});

test("si and ta keep every {placeholder} of the English text", () => {
  for (const d of [si, ta] as Record<string, string>[]) {
    for (const [k, v] of Object.entries(en)) {
      const want = (v.match(/\{\w+\}/g) || []).sort().join();
      assert.equal((d[k].match(/\{\w+\}/g) || []).sort().join(), want, k);
    }
  }
});
