"use client";
// Circular page viewer: the page's transcribed lines, with the cited quote's line(s) highlighted.
// GET /circulars/{id} gives the title (`document`) and page count (`pages`);
// GET /circulars/{id}/pages/{n} gives {lines: [{text, bbox|null}]}, bbox normalised 0..1.
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { ErrorBox, Loading, Section, useLoad } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { matchLines, parseBbox, type Bbox } from "@/lib/util";

interface CircularDoc {
  document?: string;
  circular_no?: string;
  language?: string;
  pages?: number;
  source_url?: string;
}

interface CircularPage {
  circular_id: string;
  page: number;
  width?: number;
  height?: number;
  lines: Array<{ text: string; bbox: Bbox | null }>;
}

export default function CircularViewerPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Viewer />
    </Suspense>
  );
}

function Viewer() {
  const { t } = useI18n();
  const api = useApi();
  const sp = useSearchParams();
  const id = sp.get("id") || "";
  const startPage = Number(sp.get("page") || 1);
  const [page, setPage] = useState(startPage);
  const q = sp.get("q") || "";
  const bbox = parseBbox(sp.get("bbox"));
  const doc = useLoad(() => api<CircularDoc>(`/circulars/${encodeURIComponent(id)}`), [id]);
  const data = useLoad(() => api<CircularPage>(`/circulars/${encodeURIComponent(id)}/pages/${page}`), [id, page]);
  const lines = useMemo(() => data.data?.lines || [], [data.data]);
  // The quote and bbox belong to the cited page only.
  const hits = useMemo(() => (page === startPage ? matchLines(lines, q, bbox) : new Set<number>()), [lines, q, bbox, page, startPage]);
  const firstHit = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    firstHit.current?.scrollIntoView({ block: "center" }); // may return a Promise in newer browsers
  }, [hits]);
  const pages = doc.data?.pages;
  const boxes = lines.some((l) => l.bbox);
  const aspect = data.data?.width && data.data?.height ? data.data.height / data.data.width : 1.414;

  const firstIdx = hits.size ? Math.min(...hits) : -1;
  if (!id)
    return (
      <Section title={t("circular_viewer")}>
        <p className="py-6 text-center text-sm text-slate-500">{t("circular_open_hint")}</p>
      </Section>
    );
  return (
    <Section
      title={`${doc.data?.document || id}${doc.data?.circular_no ? ` (${doc.data.circular_no})` : ""} · ${t("page")} ${page}${pages ? ` / ${pages}` : ""}`}
      actions={
        <div className="flex gap-2">
          <button className="btn-ghost" disabled={page <= 1} onClick={() => setPage((p) => p - 1)} aria-label="previous page">‹</button>
          <button className="btn-ghost" disabled={Boolean(pages) && page >= (pages || 0)} onClick={() => setPage((p) => p + 1)} aria-label="next page">›</button>
        </div>
      }
    >
      {(data.loading || doc.loading) && <Loading />}
      <ErrorBox error={data.error} onRetry={data.reload} />
      {q && page === startPage && hits.size === 0 && !data.loading && lines.length > 0 && (
        <p className="mb-2 text-xs text-amber-800">{t("quote_not_found")}</p>
      )}
      <div className={`grid gap-4 ${boxes ? "lg:grid-cols-[1fr_220px]" : ""}`}>
        <div className="max-h-[75vh] overflow-auto rounded-lg bg-white p-3 text-sm leading-relaxed">
          {lines.map((l, i) => {
            const hit = hits.has(i);
            return (
              <p key={i} ref={i === firstIdx ? firstHit : undefined} className={hit ? "rounded bg-amber-200 px-1" : "px-1"}>
                {l.text || " "}
              </p>
            );
          })}
        </div>
        {boxes && (
          <div aria-hidden className="relative hidden w-full rounded border border-slate-200 bg-white lg:block" style={{ paddingTop: `${aspect * 100}%` }}>
            {lines.map((l, i) =>
              l.bbox ? (
                <div
                  key={i}
                  className={`absolute rounded-sm ${hits.has(i) ? "bg-amber-400" : "bg-slate-200"}`}
                  style={{ left: `${l.bbox[0] * 100}%`, top: `${l.bbox[1] * 100}%`, width: `${(l.bbox[2] - l.bbox[0]) * 100}%`, height: `${Math.max(0.4, (l.bbox[3] - l.bbox[1]) * 100)}%` }}
                />
              ) : null,
            )}
          </div>
        )}
      </div>
      {doc.data?.source_url && (
        <p className="mt-2 text-xs">
          <a className="text-teal-800 underline" href={doc.data.source_url} target="_blank" rel="noreferrer">{t("original_pdf")}</a>
        </p>
      )}
    </Section>
  );
}
