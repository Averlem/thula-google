/// <reference types="google.maps" />
"use client";
// Schools coloured red -> green by vacancies, optional highlighted schools and an animated replacement chain.
// Google Maps JS API (via @vis.gl/react-google-maps) when NEXT_PUBLIC_MAPS_KEY is set; otherwise an SVG fallback.
import { APIProvider, Map, useMap, useMapsLibrary } from "@vis.gl/react-google-maps";
import { useEffect, useMemo } from "react";
import { MAPS_KEY } from "@/lib/config";
import { useI18n } from "@/lib/i18n";
import type { School } from "@/lib/types";
import { vacancyColor } from "@/lib/util";

export { vacancyColor };

export interface MapProps {
  schools: School[];
  /** vacancies per school id; missing = unknown (grey) */
  vacancies?: Record<string, number>;
  highlight?: string[];
  /** ordered school ids of one chain (from -> to ...) */
  chain?: string[];
  points?: Array<{ lat: number; lon: number; label?: string }>;
  onSelect?: (schoolId: string) => void;
  height?: number;
}

export function DistrictMap(props: MapProps) {
  const { t } = useI18n();
  return (
    <div>
      {MAPS_KEY ? <GoogleDistrictMap {...props} /> : <SvgDistrictMap {...props} />}
      <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-600">
        <Legend color="#dc2626" label={`2+ ${t("legend_vacant")}`} />
        <Legend color="#f59e0b" label={`1 ${t("legend_vacant")}`} />
        <Legend color="#16a34a" label={t("legend_full")} />
        {props.chain && props.chain.length > 1 && <Legend color="#0f766e" label={t("chains")} line />}
        <span className="ml-auto text-slate-400">
          School locations: 13% from{" "}
          <a className="underline" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">
            © OpenStreetMap contributors
          </a>{" "}
          (ODbL), the rest at division centroids.
        </span>
      </div>
    </div>
  );
}

function Legend({ color, label, line }: { color: string; label: string; line?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1">
      <span style={{ background: color }} className={line ? "inline-block h-0.5 w-4" : "inline-block h-2.5 w-2.5 rounded-full"} />
      {label}
    </span>
  );
}

// ------------------------------------------------------------------ SVG fallback

export function SvgDistrictMap({ schools, vacancies = {}, highlight = [], chain, points, onSelect, height = 420 }: MapProps) {
  const box = useMemo(() => {
    const lats = [...schools.map((s) => s.lat), ...(points || []).map((p) => p.lat)];
    const lons = [...schools.map((s) => s.lon), ...(points || []).map((p) => p.lon)];
    if (!lats.length) return null;
    const pad = 0.01;
    return { minLat: Math.min(...lats) - pad, maxLat: Math.max(...lats) + pad, minLon: Math.min(...lons) - pad, maxLon: Math.max(...lons) + pad };
  }, [schools, points]);
  if (!box) return <div className="flex h-40 items-center justify-center rounded-lg bg-slate-100 text-sm text-slate-500">–</div>;
  const W = 1000;
  const H = Math.round((W * (box.maxLat - box.minLat)) / (box.maxLon - box.minLon)) || 700;
  const x = (lon: number) => ((lon - box.minLon) / (box.maxLon - box.minLon)) * W;
  const y = (lat: number) => H - ((lat - box.minLat) / (box.maxLat - box.minLat)) * H;
  const byId = Object.fromEntries(schools.map((s) => [s.id, s]));
  const hl = new Set(highlight);
  const chainPts = (chain || []).map((id) => byId[id]).filter(Boolean);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ maxHeight: height }} className="w-full rounded-lg border border-slate-200 bg-teal-50/40" role="img" aria-label="District map">
      {schools.map((s) => (
        <circle
          key={s.id}
          cx={x(s.lon)}
          cy={y(s.lat)}
          r={hl.has(s.id) ? 9 : 5}
          fill={vacancyColor(vacancies[s.id])}
          fillOpacity={0.8}
          stroke={hl.has(s.id) ? "#0f172a" : "white"}
          strokeWidth={hl.has(s.id) ? 2.5 : 1}
          onClick={() => onSelect?.(s.id)}
          className={onSelect ? "cursor-pointer" : undefined}
        >
          <title>{`${s.name} · ${s.zone}${vacancies[s.id] !== undefined ? ` · ${vacancies[s.id]}` : ""}`}</title>
        </circle>
      ))}
      {(points || []).map((p, i) => (
        <circle key={`p${i}`} cx={x(p.lon)} cy={y(p.lat)} r={8} fill="none" stroke="#7c3aed" strokeWidth={3}>
          <title>{p.label}</title>
        </circle>
      ))}
      {chainPts.length > 1 && (
        <g key={(chain || []).join(">")}>
          <polyline
            className="chain-path"
            points={chainPts.map((s) => `${x(s.lon)},${y(s.lat)}`).join(" ")}
            fill="none"
            stroke="#0f766e"
            strokeWidth={4}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {chainPts.map((s, i) => (
            <g key={s.id + i}>
              <circle cx={x(s.lon)} cy={y(s.lat)} r={12} fill="#0f766e" />
              <text x={x(s.lon)} y={y(s.lat) + 4} textAnchor="middle" fontSize={13} fill="white" fontWeight={700}>
                {i + 1}
              </text>
            </g>
          ))}
        </g>
      )}
    </svg>
  );
}

// ------------------------------------------------------------------ Google Maps

function GoogleDistrictMap(props: MapProps) {
  const center = useMemo(() => {
    const s = props.schools;
    if (!s.length) return { lat: 6.97, lng: 80.77 };
    return { lat: s.reduce((a, b) => a + b.lat, 0) / s.length, lng: s.reduce((a, b) => a + b.lon, 0) / s.length };
  }, [props.schools]);
  return (
    <APIProvider apiKey={MAPS_KEY}>
      <div style={{ height: props.height ?? 420 }} className="overflow-hidden rounded-lg border border-slate-200">
        <Map defaultCenter={center} defaultZoom={10} gestureHandling="cooperative" disableDefaultUI={false} clickableIcons={false}>
          <Overlays {...props} />
        </Map>
      </div>
    </APIProvider>
  );
}

function Overlays({ schools, vacancies = {}, highlight = [], chain, points, onSelect }: MapProps) {
  const map = useMap();
  const lib = useMapsLibrary("maps");
  useEffect(() => {
    if (!map || !lib) return;
    const hl = new Set(highlight);
    const objs: Array<google.maps.Circle | google.maps.Polyline> = [];
    for (const s of schools) {
      const c = new lib.Circle({
        map,
        center: { lat: s.lat, lng: s.lon },
        radius: hl.has(s.id) ? 450 : 250,
        fillColor: vacancyColor(vacancies[s.id]),
        fillOpacity: 0.8,
        strokeColor: hl.has(s.id) ? "#0f172a" : "#ffffff",
        strokeWeight: hl.has(s.id) ? 2 : 1,
        clickable: Boolean(onSelect),
      });
      if (onSelect) c.addListener("click", () => onSelect(s.id));
      objs.push(c);
    }
    for (const p of points || []) {
      objs.push(new lib.Circle({ map, center: { lat: p.lat, lng: p.lon }, radius: 500, fillOpacity: 0, strokeColor: "#7c3aed", strokeWeight: 3 }));
    }
    const byId = Object.fromEntries(schools.map((s) => [s.id, s]));
    const path = (chain || []).map((id) => byId[id]).filter(Boolean).map((s) => ({ lat: s.lat, lng: s.lon }));
    let timer: number | undefined;
    if (path.length > 1) {
      const line = new lib.Polyline({
        map,
        path: [path[0]],
        strokeColor: "#0f766e",
        strokeWeight: 5,
        icons: [{ icon: { path: google.maps.SymbolPath.FORWARD_CLOSED_ARROW, scale: 3 }, offset: "100%" }],
      });
      objs.push(line);
      let i = 1;
      timer = window.setInterval(() => {
        if (i >= path.length) return window.clearInterval(timer);
        line.getPath().push(new google.maps.LatLng(path[i]));
        i += 1;
      }, 700);
    }
    return () => {
      if (timer) window.clearInterval(timer);
      objs.forEach((o) => o.setMap(null));
    };
  }, [map, lib, schools, vacancies, highlight, chain, points, onSelect]);
  return null;
}
