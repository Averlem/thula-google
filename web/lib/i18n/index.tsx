"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Lang } from "../types";
import en, { type DictKey } from "./en";
import si from "./si";
import ta from "./ta";

export const DICTS = { en, si, ta } as const;
export const LANGS: Array<{ code: Lang; label: string }> = [
  { code: "si", label: "සිංහල" },
  { code: "ta", label: "தமிழ்" },
  { code: "en", label: "English" },
];
const KEY = "thula:lang";

interface I18n {
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (k: DictKey) => string;
  /** a data code shown to people (status, subject, metric…): "<prefix><code>" from the dictionary, else the code in words */
  tc: (prefix: string, code: string | null | undefined) => string;
}

const Ctx = createContext<I18n | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>("en");
  useEffect(() => {
    const saved = window.localStorage.getItem(KEY) as Lang | null;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time hydrate from localStorage
    if (saved && saved in DICTS) setLangState(saved);
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  const setLang = useCallback((l: Lang) => {
    window.localStorage.setItem(KEY, l);
    setLangState(l);
  }, []);
  const t = useCallback((k: DictKey) => DICTS[lang][k] ?? en[k] ?? k, [lang]);
  const tc = useCallback(
    (prefix: string, code: string | null | undefined) => {
      if (!code) return "";
      const k = (prefix + code) as DictKey;
      return DICTS[lang][k] ?? en[k] ?? code.replace(/_/g, " ");
    },
    [lang],
  );
  const v = useMemo(() => ({ lang, setLang, t, tc }), [lang, setLang, t, tc]);
  return <Ctx.Provider value={v}>{children}</Ctx.Provider>;
}

export function useI18n(): I18n {
  const v = useContext(Ctx);
  if (!v) throw new Error("useI18n outside I18nProvider");
  return v;
}

export type { DictKey };
