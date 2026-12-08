"use client";
// Sahaya voice through Firebase AI Logic -> Gemini Live API (firebase 13.x "firebase/ai").
// API verified against node_modules/@firebase/ai/dist/ai-public.d.ts: getAI, AgentPlatformBackend,
// getLiveGenerativeModel, LiveGenerativeModel.connect, startAudioConversation, LiveSession.receive.
// receive() allows one consumer and startAudioConversation owns it, so we wrap receive() before starting
// the conversation to copy transcriptions out without stealing audio.
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { AI_BACKEND, AI_LOCATION, FIREBASE_ENABLED, LIVE_MODEL, VOICE_SESSION_CAP_MS } from "@/lib/config";
import { getFirebase } from "@/lib/firebase";
import { useI18n } from "@/lib/i18n";
import type { Citation } from "@/lib/types";
import { citationHref } from "@/lib/util";

type Line = { who: "you" | "sahaya"; text: string };

const SYSTEM = (lang: string) =>
  `You are Sahaya, a helpful assistant for Sri Lankan government school teachers about teacher transfers. ` +
  `Speak in the user's language (Sinhala, Tamil or English; code-mixing is fine). Preferred language: ${lang}. ` +
  `For any policy question, call search_circulars first and answer only from what it returns, naming the circular and clause. ` +
  `If nothing relevant is found, say you don't know and suggest the zonal office. Never promise a transfer outcome. ` +
  `The Transfer Board decides. This is a demo with synthetic data; never ask for NIC numbers or other personal identifiers.`;

export function VoiceSession() {
  const { t, lang } = useI18n();
  const { headers } = useAuth();
  const [active, setActive] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [cites, setCites] = useState<Citation[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [left, setLeft] = useState(VOICE_SESSION_CAP_MS);
  const stopRef = useRef<(() => Promise<void>) | null>(null);

  const append = useCallback((who: Line["who"], text?: string) => {
    if (!text) return;
    setLines((ls) => {
      const last = ls[ls.length - 1];
      if (last && last.who === who) return [...ls.slice(0, -1), { who, text: last.text + text }];
      return [...ls, { who, text }];
    });
  }, []);

  const stop = useCallback(async () => {
    const s = stopRef.current;
    stopRef.current = null;
    setActive(false);
    if (s) await s().catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!active) return;
    const started = Date.now();
    const id = window.setInterval(() => {
      const rem = VOICE_SESSION_CAP_MS - (Date.now() - started);
      setLeft(rem);
      if (rem <= 0) void stop();
    }, 1000);
    return () => window.clearInterval(id);
  }, [active, stop]);

  useEffect(() => () => void stopRef.current?.(), []);

  const start = useCallback(async () => {
    setErr(null);
    setLines([]);
    setCites([]);
    try {
      const fb = await getFirebase();
      if (!fb) throw new Error(t("voice_unavailable"));
      const ai = await import("firebase/ai");
      const backend = AI_BACKEND === "google" ? new ai.GoogleAIBackend() : new ai.AgentPlatformBackend(AI_LOCATION);
      const inst = ai.getAI(fb.app, { backend, useLimitedUseAppCheckTokens: true });
      const model = ai.getLiveGenerativeModel(inst, {
        model: LIVE_MODEL,
        systemInstruction: SYSTEM(lang),
        generationConfig: {
          responseModalities: [ai.ResponseModality.AUDIO],
          inputAudioTranscription: {},
          outputAudioTranscription: {},
        },
        tools: [
          {
            functionDeclarations: [
              {
                name: "search_circulars",
                description: "Search the teacher transfer circular archive (Sinhala, Tamil, English). Returns passages with circular, clause and page.",
                parameters: ai.Schema.object({ properties: { query: ai.Schema.string({ description: "search query" }) } }),
              },
            ],
          },
        ],
      });
      const session = await model.connect();
      const orig = session.receive.bind(session);
      (session as unknown as { receive: typeof orig }).receive = async function* () {
        for await (const m of orig()) {
          if (m.type === "serverContent") {
            append("you", m.inputTranscription?.text);
            append("sahaya", m.outputTranscription?.text);
          }
          yield m;
        }
      } as typeof orig;
      const ctl = await ai.startAudioConversation(session, {
        functionCallingHandler: async (calls) => {
          const call = calls[0];
          const q = String((call.args as { query?: string }).query || "");
          let result: unknown = { results: [] };
          try {
            const r = await apiFetch<{ citations?: Citation[]; results?: unknown[]; answer?: string | null }>(
              `/search/archive?q=${encodeURIComponent(q)}&language=${lang}`,
              await headers(),
            );
            result = { answer: r.answer, citations: r.citations, results: r.results };
            if (r.citations) setCites(r.citations.slice(0, 5));
          } catch (e) {
            result = { error: String(e) };
          }
          return { id: call.id, name: call.name, response: result as object };
        },
      });
      stopRef.current = async () => {
        await ctl.stop();
        await session.close();
      };
      setLeft(VOICE_SESSION_CAP_MS);
      setActive(true);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      await stop();
    }
  }, [append, headers, lang, stop, t]);

  if (!FIREBASE_ENABLED) {
    return <p className="text-sm text-slate-500">{t("voice_unavailable")}</p>;
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        {!active ? (
          <button className="btn" onClick={start}>
            🎙 {t("voice_start")}
          </button>
        ) : (
          <button className="btn-danger" onClick={stop}>
            ■ {t("voice_stop")}
          </button>
        )}
        <span className="text-xs text-slate-500">
          {t("voice_cap")} {active && `(${Math.max(0, Math.ceil(left / 1000))} s)`}
        </span>
      </div>
      {err && <p className="text-sm text-red-700" role="alert">{err}</p>}
      {lines.length > 0 && (
        <div aria-live="polite" className="max-h-64 space-y-1 overflow-y-auto rounded-lg bg-slate-50 p-3 text-sm">
          <p className="text-xs font-semibold text-slate-500">{t("transcript")}</p>
          {lines.map((l, i) => (
            <p key={i} className={l.who === "you" ? "text-slate-700" : "text-teal-900"}>
              <span className="font-semibold">{l.who === "you" ? "›" : "Sahaya:"}</span> {l.text}
            </p>
          ))}
        </div>
      )}
      {cites.length > 0 && <Citations items={cites} />}
    </div>
  );
}

export function Citations({ items }: { items: Citation[] }) {
  const { t } = useI18n();
  return (
    <div className="text-xs">
      <p className="font-semibold text-slate-500">{t("sources")}</p>
      <ul className="mt-1 space-y-1">
        {items.map((c, i) => {
          const href = citationHref(c);
          const label = [c.title || c.document, c.clause && `§${c.clause}`, c.page && `p.${c.page}`].filter(Boolean).join(" · ") || `#${i + 1}`;
          return (
            <li key={i}>
              {href ? (
                <a className="text-teal-800 underline" href={href} target={href.startsWith("http") ? "_blank" : undefined} rel="noreferrer">
                  [{i + 1}] {label}
                </a>
              ) : (
                <span>[{i + 1}] {label}</span>
              )}
              {c.snippet && <span className="text-slate-500"> – {c.snippet.slice(0, 160)}</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Shown when the API has no AI model configured and answered from retrieval alone. */
export function OfflineBadge() {
  const { t } = useI18n();
  return <span className="chip bg-slate-200 text-slate-700">{t("offline_badge")}</span>;
}
