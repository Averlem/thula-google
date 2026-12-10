// Thula's Sri Lankan motif library. Every mark here is original artwork drawn for Thula: inspired by
// Kandyan lacquer and Liyapath (vine-and-leaf) borders, lotus (nelum) blooms and the balance (thula),
// but it reproduces no state emblem, government logo or other brand's mark.
import type { CSSProperties, SVGProps } from "react";

type Svg = SVGProps<SVGSVGElement>;

const range = (n: number) => Array.from({ length: n }, (_, i) => i);

/** Thula's mark: a balance rising from a lotus, inside a roundel ringed with gold beads. */
export function ThulaMark({ size = 36, animated = false, ...p }: Svg & { size?: number; animated?: boolean }) {
  return (
    <svg viewBox="0 0 64 64" width={size} height={size} aria-hidden {...p}>
      <defs>
        <radialGradient id="tm-bg" cx="50%" cy="35%" r="70%">
          <stop offset="0" stopColor="#93322a" />
          <stop offset="1" stopColor="#4a1616" />
        </radialGradient>
      </defs>
      <circle cx="32" cy="32" r="31" fill="url(#tm-bg)" />
      <circle cx="32" cy="32" r="27.5" fill="none" stroke="#e3a11b" strokeWidth="1" opacity=".8" />
      {range(24).map((i) => (
        <circle key={i} cx="32" cy="2.9" r="1" fill="#ebbd52" transform={`rotate(${i * 15} 32 32)`} />
      ))}
      {/* lotus base */}
      <g fill="#e3a11b">
        <path d="M32 50c-3-3-3-7 0-10 3 3 3 7 0 10z" />
        <path d="M32 50c-5 0-9-3-10-7 5-1 9 2 10 7z" opacity=".85" />
        <path d="M32 50c5 0 9-3 10-7-5-1-9 2-10 7z" opacity=".85" />
      </g>
      {/* stem and beam */}
      <g stroke="#f9ecc8" strokeWidth="2.2" strokeLinecap="round" fill="none">
        <path d="M32 41V17" />
        <g style={animated ? { transformOrigin: "32px 18px", animation: "sway 4s ease-in-out infinite" } : undefined}>
          <path d="M17 19.5h30" />
          <path d="M19 20l-4 10M19 20l4 10M45 20l-4 10M45 20l4 10" strokeWidth="1.2" />
          <path d="M13.5 30a5.5 3 0 0 0 11 0z M39.5 30a5.5 3 0 0 0 11 0z" fill="#f9ecc8" strokeWidth="1" />
        </g>
      </g>
      <circle cx="32" cy="15" r="2.6" fill="#e3a11b" />
    </svg>
  );
}

/** Blooming lotus loader: eight petals open in turn inside a turning bead ring. */
export function LotusLoader({ size = 56, label, className = "" }: { size?: number; label?: string; className?: string }) {
  return (
    <span role="status" className={`inline-flex flex-col items-center gap-2 ${className}`}>
      <svg viewBox="0 0 100 100" width={size} height={size} aria-hidden>
        <g style={{ transformOrigin: "50px 50px", animation: "turn 6s linear infinite" }}>
          <circle cx="50" cy="50" r="46" fill="none" stroke="#e3a11b" strokeWidth="2" strokeDasharray="1 7" strokeLinecap="round" />
        </g>
        {range(8).map((i) => (
          <g key={i} transform={`rotate(${i * 45} 50 50)`}>
            <path
              className="lotus-petal"
              style={{ animationDelay: `${i * 0.12}s` }}
              d="M50 50C43 40 43 26 50 14 57 26 57 40 50 50z"
              fill={i % 2 ? "#d9677b" : "#ef9fb0"}
              stroke="#9e3a50"
              strokeWidth=".8"
            />
          </g>
        ))}
        <circle cx="50" cy="50" r="7" fill="#e3a11b" stroke="#7d4c10" strokeWidth="1" />
        {range(6).map((i) => (
          <circle key={i} cx="50" cy="45.5" r="1" fill="#7d4c10" transform={`rotate(${i * 60} 50 50)`} />
        ))}
      </svg>
      {label && <span className="text-sm text-kumkum-800/80">{label}</span>}
    </span>
  );
}

/**
 * Liyapath band: a repeating border of leaf scrolls and lozenges, after the painted borders of
 * Kandyan temple ceilings. Use as a divider; `drift` makes it travel slowly.
 */
export function LiyapathBand({ className = "", tone = "gold", drift = false }: { className?: string; tone?: "gold" | "maroon"; drift?: boolean }) {
  const c = tone === "gold" ? { a: "#e3a11b", b: "#7a2522", bg: "transparent" } : { a: "#7a2522", b: "#e3a11b", bg: "transparent" };
  const svg = encodeURIComponent(
    `<svg xmlns='http://www.w3.org/2000/svg' width='48' height='24' viewBox='0 0 48 24'>` +
      `<path d='M0 1.5h48M0 22.5h48' stroke='${c.a}' stroke-width='1.5'/>` +
      `<path d='M24 5l7 7-7 7-7-7z' fill='${c.b}'/>` +
      `<path d='M24 8.5l3.5 3.5-3.5 3.5-3.5-3.5z' fill='${c.a}'/>` +
      `<path d='M17 12c-4-6-9-6-11-2 0 3 3 4 5 2M31 12c4 6 9 6 11 2 0-3-3-4-5-2' fill='none' stroke='${c.a}' stroke-width='1.4' stroke-linecap='round'/>` +
      `<path d='M5 15c-2 1-3 3-2 5 2 0 3-2 2-5zM43 9c2-1 3-3 2-5-2 0-3 2-2 5z' fill='${c.b}'/>` +
      `</svg>`,
  );
  return (
    <div
      aria-hidden
      className={`h-6 w-full ${drift ? "liyapath-drift" : ""} ${className}`}
      style={{ backgroundImage: `url("data:image/svg+xml,${svg}")`, backgroundRepeat: "repeat-x", backgroundSize: "48px 24px", backgroundColor: c.bg }}
    />
  );
}

/** Pala-peti rosette: concentric petal and bead rings, a decorative backdrop for the hero. */
export function Rosette({ size = 420, className = "", style }: { size?: number; className?: string; style?: CSSProperties }) {
  return (
    <svg viewBox="0 0 400 400" width={size} height={size} aria-hidden className={className} style={style}>
      <g fill="none" stroke="currentColor">
        <circle cx="200" cy="200" r="196" strokeWidth="1" />
        <circle cx="200" cy="200" r="186" strokeWidth="0.6" />
        {range(36).map((i) => (
          <path key={`o${i}`} d="M200 14c-8 10-8 22 0 30 8-8 8-20 0-30z" strokeWidth="1" transform={`rotate(${i * 10} 200 200)`} />
        ))}
        <circle cx="200" cy="200" r="150" strokeWidth="1" />
        {range(48).map((i) => (
          <circle key={`b${i}`} cx="200" cy="58" r="2.2" fill="currentColor" stroke="none" transform={`rotate(${i * 7.5} 200 200)`} />
        ))}
        <circle cx="200" cy="200" r="132" strokeWidth="0.6" strokeDasharray="4 6" />
        {range(16).map((i) => (
          <path key={`m${i}`} d="M200 72c-18 22-18 46 0 62 18-16 18-40 0-62z" strokeWidth="1.1" transform={`rotate(${i * 22.5} 200 200)`} />
        ))}
        <circle cx="200" cy="200" r="64" strokeWidth="1" />
        {range(12).map((i) => (
          <path key={`i${i}`} d="M200 140c-7 9-7 18 0 24 7-6 7-15 0-24z" fill="currentColor" stroke="none" opacity=".6" transform={`rotate(${i * 30} 200 200)`} />
        ))}
      </g>
    </svg>
  );
}

/** Small lotus used as a heading bullet. */
export function LotusBud({ size = 16, className = "" }: { size?: number; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden className={className}>
      <path d="M12 20c-3-3-3-9 0-14 3 5 3 11 0 14z" fill="#d9677b" />
      <path d="M12 20c-5 0-8-4-9-8 5 0 8 3 9 8zM12 20c5 0 8-4 9-8-5 0-8 3-9 8z" fill="#ef9fb0" />
      <path d="M5 21h14" stroke="#e3a11b" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

/** Kandyan corner flourish for framing cards. Rotate with className for the other corners. */
export function KandyanCorner({ size = 40, className = "" }: { size?: number; className?: string }) {
  return (
    <svg viewBox="0 0 40 40" width={size} height={size} aria-hidden className={className}>
      <g fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
        <path d="M2 38V8a6 6 0 0 1 6-6h30" />
        <path d="M7 38V13c0-3 3-6 6-6h25" opacity=".6" />
        <path d="M13 13c4 0 7 2 7 6-3 0-5-2-5-4M13 13c0 4 2 7 6 7" />
      </g>
      <circle cx="13" cy="13" r="2" fill="currentColor" />
    </svg>
  );
}

// ---------- role icons (line art, inherit currentColor) ----------

const iconProps = { viewBox: "0 0 48 48", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round" } as const;

/** Teacher: an ola-leaf book with a stylus. */
export function IconTeacher(p: Svg) {
  return (
    <svg {...iconProps} {...p} aria-hidden>
      <path d="M6 14c6-3 13-3 18 1 5-4 12-4 18-1v22c-6-3-13-3-18 1-5-4-12-4-18-1z" />
      <path d="M24 15v22M11 20c3-1 6-1 9 0M11 25c3-1 6-1 9 0M28 20c3-1 6-1 9 0M28 25c3-1 6-1 9 0" opacity=".7" />
      <path d="M36 4l4 4-10 10-5 1 1-5z" fill="currentColor" fillOpacity=".15" />
    </svg>
  );
}

/** Principal: a school under a tiered Kandyan roof. */
export function IconPrincipal(p: Svg) {
  return (
    <svg {...iconProps} {...p} aria-hidden>
      <path d="M15 14l9-7 9 7M12 15q-2 1-4-1M36 15q2 1 4-1" />
      <path d="M5 23l19-10 19 10M5 23q-2 0-3-2M43 23q2 0 3-2" />
      <path d="M9 23v17h30V23" />
      <path d="M20 40v-9h8v9M13 28h4M31 28h4" />
      <circle cx="24" cy="19" r="1.6" fill="currentColor" />
    </svg>
  );
}

/** Transfer Board: the balance. */
export function IconBoard(p: Svg) {
  return (
    <svg {...iconProps} {...p} aria-hidden>
      <path d="M24 8v30M15 41h18M24 38c-3 0-5 1-6 3M24 38c3 0 5 1 6 3" />
      <g className="origin-[24px_12px] transition-transform duration-500 group-hover:rotate-6">
        <path d="M9 12h30" />
        <path d="M10 13l-5 11M10 13l5 11M38 13l-5 11M38 13l5 11" strokeWidth="1.4" />
        <path d="M4 24a6 3.5 0 0 0 12 0zM32 24a6 3.5 0 0 0 12 0z" fill="currentColor" fillOpacity=".15" />
      </g>
      <circle cx="24" cy="7" r="2" fill="currentColor" />
    </svg>
  );
}

/** Ministry: a pillared audience hall with an upturned roof. */
export function IconMinistry(p: Svg) {
  return (
    <svg {...iconProps} {...p} aria-hidden>
      <path d="M4 18L24 7l20 11M4 18q-2 0-3-2M44 18q2 0 3-2" />
      <path d="M8 20h32M10 21v15M18 21v15M30 21v15M38 21v15" />
      <path d="M6 37h36M3 41h42" />
      <path d="M21 13h6" opacity=".7" />
    </svg>
  );
}

/** Public results: bars rising from a lotus leaf. */
export function IconPublic(p: Svg) {
  return (
    <svg {...iconProps} {...p} aria-hidden>
      <path d="M13 34v-8M21 34V18M29 34V24M37 34V12" strokeWidth="3" />
      <path d="M6 37c8 5 28 5 36 0" />
      <path d="M37 7c-2 2-2 4 0 5 2-1 2-3 0-5z" fill="currentColor" />
    </svg>
  );
}

/** Steps for "How it works". */
export function IconCircular(p: Svg) {
  return (
    <svg {...iconProps} {...p} aria-hidden>
      <path d="M12 5h18l8 8v30H12z" />
      <path d="M30 5v8h8M17 20h16M17 26h16M17 32h10" />
    </svg>
  );
}
export function IconSpark(p: Svg) {
  return (
    <svg {...iconProps} {...p} aria-hidden>
      <path d="M24 4c1 9 5 13 14 14-9 1-13 5-14 14-1-9-5-13-14-14 9-1 13-5 14-14z" fill="currentColor" fillOpacity=".15" />
      <path d="M38 30c.5 4 2 6 6 6.5-4 .5-5.5 2-6 6-.5-4-2-5.5-6-6 4-.5 5.5-2.5 6-6.5z" />
    </svg>
  );
}
