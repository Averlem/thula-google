"use client";
import Link from "next/link";
import { useEffect, useState, type ComponentType, type SVGProps } from "react";
import {
  IconBoard,
  IconCircular,
  IconMinistry,
  IconPrincipal,
  IconPublic,
  IconSpark,
  IconTeacher,
  KandyanCorner,
  LiyapathBand,
  LotusBud,
  Rosette,
  ThulaMark,
} from "@/components/lanka";
import { useI18n } from "@/lib/i18n";
import type { DictKey } from "@/lib/i18n/en";

type Icon = ComponentType<SVGProps<SVGSVGElement>>;

const VIEWS: Array<{ href: string; key: DictKey; desc: DictKey; Icon: Icon; tint: string }> = [
  { href: "/teacher/", key: "view_teacher", desc: "view_teacher_d", Icon: IconTeacher, tint: "from-lotus-100 to-white text-lotus-700" },
  { href: "/principal/", key: "view_principal", desc: "view_principal_d", Icon: IconPrincipal, tint: "from-kamatha-100 to-white text-kamatha-700" },
  { href: "/board/", key: "view_board", desc: "view_board_d", Icon: IconBoard, tint: "from-kumkum-100 to-white text-kumkum-700" },
  { href: "/ministry/", key: "view_ministry", desc: "view_ministry_d", Icon: IconMinistry, tint: "from-ola-200 to-white text-kumkum-800" },
  { href: "/public/", key: "view_public", desc: "view_public_d", Icon: IconPublic, tint: "from-leaf-100 to-white text-leaf-700" },
];

// "Fair" in all three languages, cycled in the hero whatever the UI language is.
const FAIR = [
  { text: "සාධාරණයි", lang: "si" },
  { text: "நியாயமானது", lang: "ta" },
  { text: "Fair.", lang: "en" },
];

export default function Home() {
  const { t } = useI18n();
  return (
    <div className="space-y-10">
      <Hero />
      <HowItWorks />
      <section aria-labelledby="views-h">
        <h2 id="views-h" className="mb-4 flex items-center gap-2 font-display text-2xl font-bold text-kumkum-900">
          <LotusBud size={22} /> {t("choose_role")}
        </h2>
        <div className="stagger grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {VIEWS.map(({ href, key, desc, Icon, tint }) => (
            <Link
              key={href}
              href={href}
              className="group relative flex flex-col overflow-hidden rounded-2xl border border-ola-300/80 bg-white p-5 shadow-sm transition duration-300 hover:-translate-y-1 hover:border-kamatha-400 hover:shadow-[0_18px_40px_-20px_rgb(74_22_22/0.5)]"
            >
              <KandyanCorner size={30} className="absolute top-1.5 right-1.5 rotate-90 text-kamatha-300 opacity-0 transition group-hover:opacity-100" />
              <span className={`mb-4 grid size-14 place-items-center rounded-2xl bg-gradient-to-br ${tint} ring-1 ring-black/5 transition duration-300 group-hover:scale-110 group-hover:-rotate-3`}>
                <Icon width={32} height={32} />
              </span>
              <span className="font-display text-xl font-bold text-kumkum-900">{t(key)}</span>
              <span className="mt-1 flex-1 text-sm text-slate-600">{t(desc)}</span>
              <span className="mt-4 inline-flex items-center gap-1 text-sm font-semibold text-kumkum-700">
                {t("open_view")}
                <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden className="transition-transform group-hover:translate-x-1">
                  <path d="M3 8h9M8 4l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
              <span className="absolute inset-x-0 bottom-0 h-1 origin-left scale-x-0 bg-gradient-to-r from-kamatha-400 via-lotus-500 to-kumkum-700 transition-transform duration-500 group-hover:scale-x-100" />
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}

function Hero() {
  const { t } = useI18n();
  const [i, setI] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => setI((x) => (x + 1) % FAIR.length), 2600);
    return () => window.clearInterval(id);
  }, []);
  const word = FAIR[i];
  return (
    <section className="relative isolate overflow-hidden rounded-[2rem] bg-[radial-gradient(120%_120%_at_80%_10%,#93322a_0%,#5f1c1b_45%,#2b0b0b_100%)] text-ola-50 shadow-[0_30px_60px_-30px_rgb(43_11_11/0.7)]">
      <LiyapathBand tone="gold" drift className="opacity-90" />
      <Rosette
        size={560}
        className="pointer-events-none absolute -top-24 -right-40 -z-10 text-kamatha-400/25 sm:-right-24 lg:-right-10"
        style={{ animation: "var(--animate-spin-slow)" }}
      />
      <div className="grid items-center gap-8 px-6 py-10 sm:px-10 lg:grid-cols-[1.4fr_1fr] lg:py-14">
        <div className="page-enter">
          <p className="mb-3 inline-flex items-center gap-2 rounded-full border border-kamatha-400/40 bg-kamatha-400/10 px-3 py-1 text-xs font-semibold tracking-wide text-kamatha-200">
            <span className="size-1.5 animate-pulse rounded-full bg-kamatha-300" />
            {t("hero_kicker")}
          </p>
          <h1 className="font-display text-5xl leading-[1.05] font-extrabold sm:text-6xl">
            <span className="text-kamatha-300">තුලා</span> <span className="text-ola-200/60">·</span> துலா <span className="text-ola-200/60">·</span> Thula
          </h1>
          <div className="mt-3 h-14 overflow-hidden font-display text-4xl font-bold text-lotus-300 sm:text-5xl" aria-live="off">
            <span key={i} lang={word.lang} className="inline-block" style={{ animation: "word-in 2.6s ease-in-out both" }}>
              {word.text}
            </span>
          </div>
          <p className="mt-4 max-w-xl text-base leading-relaxed text-ola-100/90 sm:text-lg">{t("home_intro")}</p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Link href="/teacher/" className="btn-gold">
              <IconTeacher width={18} height={18} /> {t("hero_cta_teacher")}
            </Link>
            <Link href="/public/" className="inline-flex items-center gap-2 rounded-full border border-ola-100/30 px-5 py-2.5 text-sm font-semibold text-ola-50 transition hover:bg-white/10">
              <IconPublic width={18} height={18} /> {t("hero_cta_public")}
            </Link>
          </div>
          <p className="mt-6 flex items-center gap-2 text-sm text-kamatha-200/90">
            <IconBoard width={16} height={16} /> {t("ai_proposes")}
          </p>
        </div>
        <div className="relative mx-auto hidden aspect-square w-full max-w-sm place-items-center lg:grid">
          <div className="absolute inset-6 rounded-full bg-kamatha-400/10 blur-2xl" />
          <ThulaMark size={260} animated className="relative drop-shadow-[0_20px_30px_rgb(0_0_0/0.45)]" />
        </div>
      </div>
      <LiyapathBand tone="gold" className="rotate-180 opacity-90" />
    </section>
  );
}

function HowItWorks() {
  const { t } = useI18n();
  const steps: Array<{ Icon: Icon; title: DictKey; body: DictKey }> = [
    { Icon: IconCircular, title: "how_1_t", body: "how_1_d" },
    { Icon: IconSpark, title: "how_2_t", body: "how_2_d" },
    { Icon: IconBoard, title: "how_3_t", body: "how_3_d" },
  ];
  return (
    <section aria-labelledby="how-h" className="relative">
      <h2 id="how-h" className="mb-5 flex items-center gap-2 font-display text-2xl font-bold text-kumkum-900">
        <LotusBud size={22} /> {t("how_title")}
      </h2>
      {/* the dotted thread that ties the three steps, drawn on load */}
      <svg aria-hidden className="pointer-events-none absolute top-[4.6rem] left-0 hidden h-10 w-full md:block" viewBox="0 0 1000 40" preserveAspectRatio="none">
        <path d="M160 20 C 300 -10, 360 50, 500 20 S 700 -10, 840 20" pathLength={1} className="draw-path" fill="none" stroke="#e3a11b" strokeWidth="2" />
      </svg>
      <ol className="stagger relative grid gap-4 md:grid-cols-3">
        {steps.map(({ Icon, title, body }, n) => (
          <li key={title} className="card relative flex flex-col items-center text-center">
            <span className="relative mb-3 grid size-16 place-items-center rounded-full bg-kumkum-700 text-kamatha-200 ring-4 ring-kamatha-300/40">
              <Icon width={30} height={30} />
              <span className="absolute -top-1 -right-1 grid size-6 place-items-center rounded-full bg-kamatha-400 text-xs font-bold text-kumkum-950">{n + 1}</span>
            </span>
            <h3 className="font-display text-lg font-bold text-kumkum-900">{t(title)}</h3>
            <p className="mt-1 text-sm text-slate-600">{t(body)}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}
