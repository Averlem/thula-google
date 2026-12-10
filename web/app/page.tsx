"use client";
import Link from "next/link";
import { AnimatePresence } from "motion/react";
import { useEffect, useRef, useState, type ComponentType, type SVGProps } from "react";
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
import { EASE, motion, Reveal, ScrollWords, Stagger, TiltCard, useInView, useReducedMotion, useScroll, useSpring, useTransform } from "@/components/motion";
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

const STEPS: Array<{ Icon: Icon; title: DictKey; body: DictKey }> = [
  { Icon: IconCircular, title: "how_1_t", body: "how_1_d" },
  { Icon: IconSpark, title: "how_2_t", body: "how_2_d" },
  { Icon: IconBoard, title: "how_3_t", body: "how_3_d" },
];

/** true on screens wide enough for the pinned (sticky) scroll scenes */
function useWide(): boolean {
  const [w, setW] = useState(false);
  useEffect(() => {
    const m = window.matchMedia("(min-width: 1024px)");
    const on = () => setW(m.matches);
    on();
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return w;
}

export default function Home() {
  const { t } = useI18n();
  return (
    <div className="space-y-16 sm:space-y-24">
      <Hero />
      <section className="mx-auto max-w-4xl px-2 text-center">
        <LotusBud size={26} className="mx-auto mb-4" />
        <ScrollWords text={t("home_intro")} className="font-display text-2xl leading-snug font-bold text-balance text-kumkum-900 sm:text-4xl sm:leading-tight" />
      </section>
      <HowItWorks />
      <section aria-labelledby="views-h">
        <Reveal>
          <h2 id="views-h" className="mb-6 flex items-center gap-2 font-display text-2xl font-bold text-kumkum-900 sm:text-3xl">
            <LotusBud size={24} /> {t("choose_role")}
          </h2>
        </Reveal>
        <Stagger className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {VIEWS.map(({ href, key, desc, Icon, tint }) => (
            <TiltCard key={href}>
              <Link
                href={href}
                className="group relative flex h-full flex-col overflow-hidden rounded-2xl border border-ola-300/80 bg-white p-5 shadow-sm transition-[border-color,box-shadow] duration-300 hover:border-kamatha-400 hover:shadow-[0_24px_50px_-24px_rgb(74_22_22/0.55)]"
              >
                <KandyanCorner size={30} className="absolute top-1.5 right-1.5 rotate-90 text-kamatha-300 opacity-0 transition group-hover:opacity-100" />
                <span className={`mb-4 grid size-14 place-items-center rounded-2xl bg-gradient-to-br ${tint} ring-1 ring-black/5 transition duration-300 group-hover:scale-110 group-hover:-rotate-6`}>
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
            </TiltCard>
          ))}
        </Stagger>
      </section>
      <Reveal className="relative overflow-hidden rounded-[2rem] bg-kumkum-900 px-6 py-12 text-center text-ola-50 sm:py-16">
        <Rosette size={520} className="pointer-events-none absolute -top-40 -left-40 text-kamatha-400/10" />
        <ThulaMark size={64} animated className="mx-auto mb-4" />
        <p className="mx-auto max-w-2xl font-display text-2xl font-bold text-balance sm:text-3xl">{t("ai_proposes")}</p>
        <div className="mt-8 flex flex-wrap justify-center gap-3">
          <Link href="/teacher/" className="btn-gold min-h-11 text-base">
            <IconTeacher width={20} height={20} /> {t("hero_cta_teacher")}
          </Link>
          <Link href="/public/" className="inline-flex min-h-11 items-center gap-2 rounded-full border border-ola-100/40 px-5 py-2.5 text-base font-semibold transition hover:bg-white/10">
            <IconPublic width={20} height={20} /> {t("hero_cta_public")}
          </Link>
        </div>
      </Reveal>
    </div>
  );
}

/**
 * The hero is a pinned scene on wide screens: while it stays on screen, scrolling turns the rosette, brings
 * the balance level (the plan being weighed, then settled) and steps through the three stages. On phones it
 * scrolls normally with the same effects, and the stages cycle on their own.
 */
function Hero() {
  const { t } = useI18n();
  const wide = useWide();
  const reduce = useReducedMotion();
  const ref = useRef<HTMLElement>(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: wide ? ["start start", "end end"] : ["start start", "end start"] });
  const p = useSpring(scrollYProgress, { stiffness: 120, damping: 26, mass: 0.4 });
  const spin = useTransform(p, [0, 1], [0, 220]);
  const rosetteScale = useTransform(p, [0, 1], [1, 1.25]);
  const tilt = useTransform(p, [0, 0.7], [-12, 0]);
  const cardScale = useTransform(p, [0, 1], [1, wide ? 0.95 : 0.97]);
  const textY = useTransform(p, [0, 1], [0, wide ? -30 : 60]);
  const markY = useTransform(p, [0, 1], [0, wide ? 20 : -30]);
  const markScale = useTransform(p, [0, 0.7], [1, 1.08]);
  const hint = useTransform(p, [0, 0.08], [1, 0]);
  const dust1 = useTransform(p, [0, 1], [0, -160]);
  const dust2 = useTransform(p, [0, 1], [0, -320]);

  const [stage, setStage] = useState(0);
  useEffect(() => {
    if (wide) return p.on("change", (v) => setStage(Math.min(2, Math.floor(v * 3.2))));
    if (reduce) return;
    const id = setInterval(() => setStage((s) => (s + 1) % 3), 2600);
    return () => clearInterval(id);
  }, [wide, reduce, p]);

  const words = t("hero_title").split(/\s+/);
  return (
    <section ref={ref} className="relative lg:h-[230vh]" aria-label={t("app_name")}>
      <div className="lg:sticky lg:top-24 lg:h-[calc(100vh-7rem)] lg:min-h-[560px]">
        <motion.div
          style={{ scale: cardScale }}
          className="relative isolate flex h-full flex-col overflow-hidden rounded-[2rem] bg-[radial-gradient(120%_120%_at_80%_10%,#93322a_0%,#5f1c1b_45%,#2b0b0b_100%)] text-ola-50 shadow-[0_30px_60px_-30px_rgb(43_11_11/0.7)]"
        >
          <LiyapathBand tone="gold" drift className="opacity-90" />
          <motion.div style={{ rotate: spin, scale: rosetteScale }} className="pointer-events-none absolute -top-28 -right-56 -z-10 sm:-right-32 lg:-right-16">
            <Rosette size={620} className="text-kamatha-400/20" />
          </motion.div>
          {/* gold dust drifting up at two speeds */}
          <motion.div style={{ y: dust1 }} aria-hidden className="pointer-events-none absolute inset-0 -z-10">
            {[12, 28, 46, 63, 81, 92].map((x, i) => (
              <span key={x} className="absolute size-1.5 rounded-full bg-kamatha-300/50 blur-[1px]" style={{ left: `${x}%`, top: `${20 + ((i * 37) % 70)}%` }} />
            ))}
          </motion.div>
          <motion.div style={{ y: dust2 }} aria-hidden className="pointer-events-none absolute inset-0 -z-10">
            {[7, 22, 39, 55, 71, 88].map((x, i) => (
              <span key={x} className="absolute size-1 rounded-full bg-ola-100/40" style={{ left: `${x}%`, top: `${35 + ((i * 29) % 60)}%` }} />
            ))}
          </motion.div>

          <div className="grid flex-1 items-center gap-8 px-6 py-10 sm:px-10 lg:grid-cols-[1.3fr_1fr] lg:py-8">
            <motion.div style={{ y: textY }}>
              <h1 className="max-w-[17ch] font-display text-[2rem] leading-[1.12] font-extrabold text-balance [overflow-wrap:anywhere] sm:text-5xl lg:text-[3.5rem]">
                {words.map((w, i) => (
                  <motion.span
                    key={i}
                    className="mr-[0.25em] inline-block"
                    initial={{ opacity: 0, y: "0.6em", filter: "blur(8px)" }}
                    animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                    transition={{ duration: 0.7, ease: EASE, delay: 0.15 + i * 0.07 }}
                  >
                    {w}
                  </motion.span>
                ))}
              </h1>
              <motion.p
                className="mt-5 max-w-[52ch] text-lg leading-relaxed text-ola-100"
                initial={{ opacity: 0, y: 16 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.7, ease: EASE, delay: 0.5 + words.length * 0.05 }}
              >
                {t("tagline")}
              </motion.p>
              <motion.div
                className="mt-8 flex flex-wrap gap-3"
                initial={{ opacity: 0, y: 16 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.7, ease: EASE, delay: 0.65 + words.length * 0.05 }}
              >
                <Link href="/teacher/" className="btn-gold min-h-11 text-base">
                  <IconTeacher width={20} height={20} /> {t("hero_cta_teacher")}
                </Link>
                <Link
                  href="/public/"
                  className="inline-flex min-h-11 items-center gap-2 rounded-full border border-ola-100/40 px-5 py-2.5 text-base font-semibold text-ola-50 transition hover:border-ola-100/70 hover:bg-white/10 active:scale-[0.97]"
                >
                  <IconPublic width={20} height={20} /> {t("hero_cta_public")}
                </Link>
              </motion.div>
            </motion.div>

            <motion.div style={{ y: markY }} className="relative mx-auto flex w-full max-w-sm flex-col items-center">
              <div className="absolute inset-[10%] rounded-full bg-kamatha-400/20 blur-3xl" />
              <motion.div style={{ scale: markScale }} className="relative w-40 sm:w-56 lg:w-72">
                <BalanceMark tilt={tilt} />
              </motion.div>
              {/* the three stages, stepped by scroll on wide screens */}
              <div className="relative mt-6 w-full max-w-xs">
                <div className="mb-3 flex justify-center gap-2" aria-hidden>
                  {STEPS.map((_, i) => (
                    <motion.span
                      key={i}
                      className="h-1.5 rounded-full bg-kamatha-300"
                      animate={{ width: stage === i ? 28 : 8, opacity: stage === i ? 1 : 0.4 }}
                      transition={{ duration: 0.4, ease: EASE }}
                    />
                  ))}
                </div>
                <div className="relative h-14 overflow-hidden text-center" aria-live="polite">
                  <AnimatePresence mode="wait" initial={false}>
                    <motion.p
                      key={stage}
                      className="absolute inset-x-0 flex items-center justify-center gap-2 font-display text-lg font-bold text-kamatha-100"
                      initial={{ opacity: 0, y: 18 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -18 }}
                      transition={{ duration: 0.35, ease: EASE }}
                    >
                      <span className="grid size-7 place-items-center rounded-full bg-kamatha-400 text-sm text-kumkum-950">{stage + 1}</span>
                      {t(STEPS[stage].title)}
                    </motion.p>
                  </AnimatePresence>
                </div>
              </div>
            </motion.div>
          </div>
          <motion.div style={{ opacity: hint }} aria-hidden className="pointer-events-none absolute bottom-6 left-1/2 hidden -translate-x-1/2 lg:block">
            <motion.span
              className="block h-9 w-5 rounded-full border-2 border-ola-100/50"
              animate={{ opacity: [0.6, 1, 0.6] }}
              transition={{ duration: 2, repeat: Infinity }}
            >
              <motion.span
                className="mx-auto mt-1.5 block size-1.5 rounded-full bg-kamatha-300"
                animate={{ y: [0, 12, 0] }}
                transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }}
              />
            </motion.span>
          </motion.div>
          <LiyapathBand tone="gold" className="rotate-180 opacity-90" />
        </motion.div>
      </div>
    </section>
  );
}

/** ThulaMark whose beam follows a motion value (degrees). */
function BalanceMark({ tilt }: { tilt: ReturnType<typeof useTransform<number, number>> }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(
    () =>
      tilt.on("change", (v) => {
        const g = ref.current?.querySelector<SVGGElement>("[data-beam]");
        if (g) g.style.transform = `rotate(${v}deg)`;
      }),
    [tilt],
  );
  return (
    <div ref={ref}>
      <ThulaMark size={320} className="h-auto w-full drop-shadow-[0_24px_30px_rgb(0_0_0/0.45)]" beamStyle={{ transform: "rotate(-12deg)" }} />
    </div>
  );
}

/**
 * How it works, told by scrolling. Wide screens: the left panel stays put and changes with the step you are
 * reading, while a gold line fills down the steps. Phones: the steps rise in one by one along the line.
 */
function HowItWorks() {
  const { t } = useI18n();
  const ref = useRef<HTMLDivElement>(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start 70%", "end 60%"] });
  const line = useSpring(scrollYProgress, { stiffness: 120, damping: 28 });
  const [active, setActive] = useState(0);
  const { Icon } = STEPS[active];
  return (
    <section aria-labelledby="how-h" className="relative">
      <Reveal>
        <h2 id="how-h" className="mb-8 flex items-center gap-2 font-display text-2xl font-bold text-kumkum-900 sm:text-3xl">
          <LotusBud size={24} /> {t("how_title")}
        </h2>
      </Reveal>
      <div className="grid gap-10 lg:grid-cols-[1fr_1.15fr]">
        <div className="hidden lg:block">
          <div className="sticky top-32 grid h-[60vh] place-items-center overflow-hidden rounded-[2rem] bg-gradient-to-br from-kumkum-800 to-kumkum-950 text-ola-50">
            <Rosette size={460} className="pointer-events-none absolute text-kamatha-400/10" />
            <AnimatePresence mode="wait">
              <motion.div
                key={active}
                className="relative flex flex-col items-center gap-5 px-10 text-center"
                initial={{ opacity: 0, scale: 0.85, rotate: -6 }}
                animate={{ opacity: 1, scale: 1, rotate: 0 }}
                exit={{ opacity: 0, scale: 1.1, rotate: 6 }}
                transition={{ duration: 0.45, ease: EASE }}
              >
                <span className="font-display text-[7rem] leading-none font-extrabold text-kamatha-400/25">0{active + 1}</span>
                <span className="-mt-16 grid size-28 place-items-center rounded-full bg-kamatha-400 text-kumkum-950 shadow-[0_0_0_10px_rgb(235_189_82/0.15)]">
                  <Icon width={56} height={56} />
                </span>
                <p className="font-display text-2xl font-bold">{t(STEPS[active].title)}</p>
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
        <div ref={ref} className="relative min-w-0 pl-10">
          <div className="absolute top-2 bottom-2 left-[15px] w-[3px] rounded-full bg-ola-300/70" aria-hidden />
          <motion.div style={{ scaleY: line }} className="absolute top-2 bottom-2 left-[15px] w-[3px] origin-top rounded-full bg-gradient-to-b from-kamatha-400 via-lotus-500 to-kumkum-700" aria-hidden />
          <ol className="space-y-6 lg:space-y-0">
            {STEPS.map((s, n) => (
              <Step key={s.title} n={n} active={active === n} onActive={setActive} {...s} />
            ))}
          </ol>
        </div>
      </div>
    </section>
  );
}

function Step({ n, title, body, Icon, active, onActive }: { n: number; title: DictKey; body: DictKey; Icon: Icon; active: boolean; onActive: (n: number) => void }) {
  const { t } = useI18n();
  const ref = useRef<HTMLLIElement>(null);
  const inView = useInView(ref, { amount: 0.6 });
  useEffect(() => {
    if (inView) onActive(n);
  }, [inView, n, onActive]);
  return (
    <li ref={ref} className="relative lg:flex lg:min-h-[52vh] lg:items-center">
      <motion.span
        className="absolute top-5 -left-10 grid size-8 place-items-center rounded-full border-2 text-sm font-bold lg:top-auto"
        animate={{
          backgroundColor: active ? "#e3a11b" : "#fffaf0",
          borderColor: active ? "#e3a11b" : "#e8d9b5",
          color: active ? "#2b0b0b" : "#7a2522",
          scale: active ? 1.15 : 1,
        }}
        transition={{ duration: 0.35 }}
      >
        {n + 1}
      </motion.span>
      <Reveal className="card w-full p-6 sm:p-8" y={40}>
        <span className="mb-4 grid size-14 place-items-center rounded-2xl bg-kumkum-700 text-kamatha-200 lg:hidden">
          <Icon width={28} height={28} />
        </span>
        <h3 className="font-display text-xl font-bold text-kumkum-900 [overflow-wrap:anywhere] sm:text-2xl">{t(title)}</h3>
        <p className="mt-2 text-base leading-relaxed text-slate-600">{t(body)}</p>
      </Reveal>
    </li>
  );
}
