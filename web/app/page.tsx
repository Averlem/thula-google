"use client";
import Link from "next/link";
import { useEffect, useRef, type ComponentType, type SVGProps } from "react";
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

/**
 * Scroll progress of an element through the viewport (0 at rest, 1 once it has scrolled away), written
 * straight to a CSS variable so scrolling never re-renders React. With reduced motion it stays at 0 and
 * --tilt is set to 0, so nothing moves and the balance simply stands level.
 */
function useScrollVar(ref: React.RefObject<HTMLElement | null>, name = "--p") {
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      el.style.setProperty("--tilt", "0");
      return;
    }
    let raf = 0;
    const update = () => {
      raf = 0;
      const r = el.getBoundingClientRect();
      const p = Math.min(1, Math.max(0, -r.top / Math.max(1, r.height)));
      el.style.setProperty(name, p.toFixed(3));
    };
    const on = () => {
      if (!raf) raf = requestAnimationFrame(update);
    };
    update();
    window.addEventListener("scroll", on, { passive: true });
    window.addEventListener("resize", on);
    return () => {
      window.removeEventListener("scroll", on);
      window.removeEventListener("resize", on);
      cancelAnimationFrame(raf);
    };
  }, [ref, name]);
}

function Hero() {
  const { t } = useI18n();
  const ref = useRef<HTMLElement>(null);
  useScrollVar(ref);
  return (
    <section
      ref={ref}
      style={{ ["--p" as string]: 0 }}
      className="relative isolate overflow-hidden rounded-[2rem] bg-[radial-gradient(120%_120%_at_80%_10%,#93322a_0%,#5f1c1b_45%,#2b0b0b_100%)] text-ola-50 shadow-[0_30px_60px_-30px_rgb(43_11_11/0.7)]"
    >
      <LiyapathBand tone="gold" drift className="opacity-90" />
      {/* the rosette turns as the page scrolls */}
      <Rosette
        size={600}
        className="pointer-events-none absolute -top-28 -right-56 -z-10 text-kamatha-400/20 sm:-right-32 lg:-right-16"
        style={{ transform: "rotate(calc(var(--p) * 140deg))" }}
      />
      <div className="grid items-center gap-6 px-6 py-10 sm:px-10 lg:grid-cols-[1.35fr_1fr] lg:py-16">
        <div style={{ transform: "translateY(calc(var(--p) * 70px))", opacity: "calc(1 - var(--p) * 1.1)" }}>
          <div className="page-enter">
            <h1 className="max-w-[16ch] font-display text-4xl leading-[1.08] font-extrabold text-balance sm:text-5xl lg:text-[3.4rem]">{t("hero_title")}</h1>
            <p className="mt-5 max-w-[56ch] text-lg leading-relaxed text-ola-100">{t("home_intro")}</p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/teacher/" className="btn-gold min-h-11 text-base">
                <IconTeacher width={20} height={20} /> {t("hero_cta_teacher")}
              </Link>
              <Link
                href="/public/"
                className="inline-flex min-h-11 items-center gap-2 rounded-full border border-ola-100/40 px-5 py-2.5 text-base font-semibold text-ola-50 transition hover:border-ola-100/70 hover:bg-white/10"
              >
                <IconPublic width={20} height={20} /> {t("hero_cta_public")}
              </Link>
            </div>
            <p className="mt-7 flex items-center gap-2 text-sm text-kamatha-200">
              <IconBoard width={18} height={18} /> {t("ai_proposes")}
            </p>
          </div>
        </div>
        {/* the balance starts tipped and comes level as you scroll: the plan being weighed, then settled */}
        <div
          className="relative mx-auto grid w-40 place-items-center sm:w-56 lg:w-full lg:max-w-sm"
          style={{ transform: "translateY(calc(var(--p) * -40px)) scale(calc(1 - var(--p) * 0.12))" }}
        >
          <div className="absolute inset-[12%] rounded-full bg-kamatha-400/15 blur-3xl" />
          <ThulaMark
            size={320}
            className="relative h-auto w-full drop-shadow-[0_24px_30px_rgb(0_0_0/0.45)]"
            beamStyle={{ transform: "rotate(calc(-8deg * var(--tilt, 1) * max(0, 1 - var(--p) * 2.5)))", transition: "transform 120ms linear" }}
          />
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
      <ol className="stagger relative grid gap-4 md:grid-cols-3">
        {steps.map(({ Icon, title, body }, n) => (
          <li key={title} className="card relative flex flex-col items-center bg-white text-center">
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
