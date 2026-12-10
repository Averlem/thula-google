"use client";
// The band at the top of each role page: icon, title and one line, on the lacquer-maroon ground. The rosette
// turns and the band lifts slightly as you scroll away from it.
import { useRef, type ComponentType, type SVGProps } from "react";
import { LiyapathBand, Rosette } from "./lanka";
import { EASE, motion, useScroll, useTransform } from "./motion";

export function PageHero({ Icon, title, line }: { Icon: ComponentType<SVGProps<SVGSVGElement>>; title: string; line: string }) {
  const ref = useRef<HTMLElement>(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start start", "end start"] });
  const spin = useTransform(scrollYProgress, [0, 1], [0, 90]);
  const y = useTransform(scrollYProgress, [0, 1], [0, 30]);
  const fade = useTransform(scrollYProgress, [0, 0.9], [1, 0.2]);
  return (
    <motion.section
      ref={ref}
      initial={{ opacity: 0, y: 16, scale: 0.985 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ duration: 0.6, ease: EASE }}
      className="relative isolate overflow-hidden rounded-[1.75rem] bg-[radial-gradient(120%_140%_at_90%_0%,#93322a_0%,#5f1c1b_50%,#2b0b0b_100%)] text-ola-50 shadow-[0_20px_40px_-24px_rgb(43_11_11/0.7)]"
    >
      <LiyapathBand tone="gold" drift className="opacity-80" />
      <motion.div style={{ rotate: spin }} className="pointer-events-none absolute -top-24 -right-24 -z-10">
        <Rosette size={320} className="text-kamatha-400/20" />
      </motion.div>
      <motion.div style={{ y, opacity: fade }} className="flex items-center gap-4 px-5 py-5 sm:px-8 sm:py-7">
        <motion.span
          initial={{ scale: 0.6, rotate: -20, opacity: 0 }}
          animate={{ scale: 1, rotate: 0, opacity: 1 }}
          transition={{ type: "spring", stiffness: 260, damping: 18, delay: 0.1 }}
          className="grid size-14 shrink-0 place-items-center rounded-2xl bg-kamatha-400 text-kumkum-950 shadow-[0_0_0_6px_rgb(235_189_82/0.15)] sm:size-16"
        >
          <Icon width={30} height={30} />
        </motion.span>
        <div className="min-w-0">
          <motion.h1
            initial={{ opacity: 0, x: -12 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.55, ease: EASE, delay: 0.15 }}
            className="font-display text-2xl leading-tight font-extrabold sm:text-3xl"
          >
            {title}
          </motion.h1>
          <motion.p
            initial={{ opacity: 0, x: -12 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ duration: 0.55, ease: EASE, delay: 0.25 }}
            className="mt-1 text-sm text-ola-100 sm:text-base"
          >
            {line}
          </motion.p>
        </div>
      </motion.div>
    </motion.section>
  );
}
