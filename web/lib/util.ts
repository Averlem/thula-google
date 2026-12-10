// Pure helpers (no React), unit-tested with node --test.
import type { Chain, Citation } from "./types";

export function parseBbox(s: string | null): Bbox | null {
  if (!s) return null;
  const n = s.split(",").map(Number);
  return n.length === 4 && n.every((x) => Number.isFinite(x) && x >= 0 && x <= 1) ? (n as Bbox) : null;
}

/** "Hatton=40, Walapane=35" -> {Hatton: 40, Walapane: 35}; invalid pairs are dropped. */
export function parsePairs(s: string, sep = "="): Record<string, number> {
  const out: Record<string, number> = {};
  for (const part of s.split(",")) {
    const [k, v] = part.split(sep).map((x) => x?.trim());
    const n = Number(v);
    if (k && v && Number.isFinite(n)) out[k] = n;
  }
  return out;
}

export function vacancyColor(v: number | undefined): string {
  if (v === undefined) return "#94a3b8";
  if (v <= 0) return "#16a34a";
  if (v === 1) return "#f59e0b";
  return "#dc2626";
}

/** Ordered school ids a chain passes through: the first mover's origin (if a teacher), then each destination. */
export function chainPath(chain: Pick<Chain, "links"> | null | undefined): string[] {
  if (!chain) return [];
  const ids: string[] = [];
  const first = chain.links[0];
  if (first?.from_school) ids.push(first.from_school);
  for (const l of chain.links) if (ids[ids.length - 1] !== l.to_school) ids.push(l.to_school);
  return ids;
}

export type Bbox = [number, number, number, number];

const norm = (s: string) => s.toLowerCase().replace(/[\s​-‍]+/g, " ").trim();

/**
 * Indexes of the page lines that hold a quote: the lines are joined and the quote is found in the
 * joined text (so it may start or end mid-line); lines whose bbox overlaps `box` also count.
 * If the whole quote is not found, its first 40 characters are tried.
 */
export function matchLines(lines: Array<{ text: string; bbox?: Bbox | null }>, quote: string, box?: Bbox | null): Set<number> {
  const hits = new Set<number>();
  if (box) {
    lines.forEach((l, i) => {
      const b = l.bbox;
      if (b && b[0] < box[2] && b[2] > box[0] && b[1] < box[3] && b[3] > box[1]) hits.add(i);
    });
  }
  const q = norm(quote);
  if (!q) return hits;
  const starts: number[] = [];
  let joined = "";
  for (const l of lines) {
    starts.push(joined.length);
    joined += norm(l.text) + " ";
  }
  for (const needle of [q, q.slice(0, 40)]) {
    if (needle.length < 4) continue;
    const at = joined.indexOf(needle);
    if (at < 0) continue;
    const end = at + needle.length;
    starts.forEach((s, i) => {
      const e = i + 1 < starts.length ? starts[i + 1] : joined.length;
      if (s < end && e > at) hits.add(i);
    });
    break;
  }
  return hits;
}

type RowLike = { school_id: string; name?: string | null; zone?: string | null; lat?: number | null; lon?: number | null };

/** Map points from /public/results rows (which carry lat/lon); rows without a location are left off the map. */
export function schoolsFromRows(rows: RowLike[]): Array<{ id: string; name: string; zone: string; school_class: string; lat: number; lon: number }> {
  return rows
    .filter((r) => typeof r.lat === "number" && typeof r.lon === "number")
    .map((r) => ({ id: r.school_id, name: r.name || r.school_id, zone: r.zone || "", school_class: "", lat: r.lat as number, lon: r.lon as number }));
}

/**
 * Per-school vacancies after a plan, ESTIMATED from its moves when the exact per-school aggregate is not
 * published (only /public/results' plan has it): before − placed in + moved out, floored at 0. It ignores
 * subject/medium fit within a school, so it is labelled an estimate wherever it is shown.
 */
export function estimateAfter(
  before: Record<string, number>,
  items: Array<{ moved: boolean; from_school: string | null; to_school: string | null }>,
): Record<string, number> {
  const out = { ...before };
  for (const it of items) {
    if (!it.moved) continue;
    if (it.to_school && it.to_school in out) out[it.to_school] -= 1;
    if (it.from_school && it.from_school in out) out[it.from_school] += 1;
  }
  for (const k of Object.keys(out)) out[k] = Math.max(0, out[k]);
  return out;
}

/** Where a citation opens: our circular viewer for a stored circular, else an http(s) source; gs:// and resource names are not linkable. */
export function citationHref(c: Citation): string | undefined {
  if (c.document && /^[\w.-]+$/.test(c.document)) return `/circular/?id=${encodeURIComponent(c.document)}&page=${c.page ?? 1}`;
  if (c.uri && /^https?:/.test(c.uri)) return c.uri;
  return undefined;
}

/** The Auditor's checked-claims field is a count; tolerate a list too. */
export function claimCount(c: number | unknown[] | undefined | null): number | null {
  if (typeof c === "number") return c;
  return Array.isArray(c) ? c.length : null;
}
