import { useEffect, useRef, useState } from "react";
import maplibregl, { type Map as MLMap, type GeoJSONSource } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

const KEY = import.meta.env.VITE_MAP_KEY as string | undefined;
const REGION = (import.meta.env.VITE_MAP_REGION as string | undefined) ?? "ap-southeast-2";
const STYLE = KEY ? `https://maps.geo.${REGION}.amazonaws.com/v2/styles/Standard/descriptor?key=${KEY}&color-scheme=Light` : null;
export const DELHI: [number, number] = [77.21, 28.63];

export interface Dot {
  id: string;
  lat: number;
  lng: number;
  kind: "a" | "b" | "c" | "x";
  label: string;
}
export interface Numbered {
  id: string;
  lat: number;
  lng: number;
  n: number;
  pick?: boolean;
  label: string;
}

interface Props {
  dots?: Dot[];
  numbered?: Numbered[];
  pickup?: { lat: number; lng: number } | null;
  onClick?: (lat: number, lng: number) => void;
  onDot?: (id: string) => void;
  onNumbered?: (id: string) => void;
  label: string;
  fit?: boolean;
  zoom?: number;
}

const COLORS = { a: "#1d7a52", b: "#9a600e", c: "#6a4fb6", x: "#b42318" };

export default function MapView({ dots, numbered, pickup, onClick, onDot, onNumbered, label, fit = true, zoom = 10.3 }: Props) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<MLMap | null>(null);
  const markers = useRef<maplibregl.Marker[]>([]);
  const [ready, setReady] = useState(false);
  const fitted = useRef(false);
  const [failed, setFailed] = useState(!STYLE);
  const handlers = useRef({ onClick, onDot, onNumbered });
  handlers.current = { onClick, onDot, onNumbered };

  useEffect(() => {
    if (!el.current || !STYLE) return;
    let m: MLMap;
    try {
      m = new maplibregl.Map({
        container: el.current,
        style: STYLE,
        center: DELHI,
        zoom,
        attributionControl: { compact: false },
        cooperativeGestures: window.matchMedia("(max-width: 899px)").matches,
      });
    } catch {
      setFailed(true);
      return;
    }
    map.current = m;
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    // Fail visibly, never as a blank grey box: a style error, repeated tile errors before any tile
    // loads (e.g. 403 when a privacy setting strips the Referer the map key requires), or no tile in 15 s.
    let tileLoaded = false;
    let tileErrors = 0;
    m.on("data", (e) => {
      if ((e as { dataType?: string; tile?: unknown }).dataType === "source" && (e as { tile?: unknown }).tile) tileLoaded = true;
    });
    m.on("error", (e) => {
      const msg = String(e.error?.message ?? "");
      if (!m.isStyleLoaded() && msg.match(/style|40[13]/i)) setFailed(true);
      if ((e as { tile?: unknown }).tile || msg.match(/40[13]|forbidden|failed to fetch|ajax/i)) {
        tileErrors += 1;
        if (!tileLoaded && tileErrors >= 3) setFailed(true);
      }
    });
    const watchdog = window.setTimeout(() => {
      if (!tileLoaded) setFailed(true);
    }, 15000);
    m.once("remove", () => window.clearTimeout(watchdog));
    m.on("load", () => {
      m.addSource("dots", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({
        id: "dots",
        type: "circle",
        source: "dots",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 4, 13, 8],
          "circle-color": ["match", ["get", "kind"], "a", COLORS.a, "b", "#ffffff", "c", "#ffffff", "x", COLORS.x, "#999"],
          "circle-stroke-color": ["match", ["get", "kind"], "a", "#ffffff", "b", COLORS.b, "c", COLORS.c, "x", "#ffffff", "#999"],
          "circle-stroke-width": ["match", ["get", "kind"], "b", 2.5, "c", 2, 1.5],
        },
      });
      m.on("click", "dots", (e) => {
        const f = e.features?.[0];
        if (f) handlers.current.onDot?.(String(f.properties?.id));
      });
      m.on("mouseenter", "dots", () => (m.getCanvas().style.cursor = "pointer"));
      m.on("mouseleave", "dots", () => (m.getCanvas().style.cursor = ""));
      m.on("click", (e) => {
        const hit = m.queryRenderedFeatures(e.point, { layers: ["dots"] });
        if (!hit.length) handlers.current.onClick?.(e.lngLat.lat, e.lngLat.lng);
      });
      setReady(true);
    });
    return () => {
      m.remove();
      map.current = null;
    };
  }, [zoom]);

  // dots
  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    (m.getSource("dots") as GeoJSONSource).setData({
      type: "FeatureCollection",
      features: (dots ?? []).map((d) => ({ type: "Feature", geometry: { type: "Point", coordinates: [d.lng, d.lat] }, properties: { id: d.id, kind: d.kind, label: d.label } })),
    });
    if (dots?.length && !fitted.current) {
      fitted.current = true;
      const b = dots.reduce((acc, d) => acc.extend([d.lng, d.lat]), new maplibregl.LngLatBounds([dots[0].lng, dots[0].lat], [dots[0].lng, dots[0].lat]));
      m.resize();
      m.fitBounds(b, { padding: 30, duration: 0 });
    }
  }, [ready, dots]);

  // numbered markers + pickup
  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    markers.current.forEach((mk) => mk.remove());
    markers.current = [];
    const pts: [number, number][] = [];
    if (pickup) {
      const e = document.createElement("div");
      e.className = "marker-pickup";
      e.setAttribute("role", "img");
      e.setAttribute("aria-label", "Pickup point");
      markers.current.push(new maplibregl.Marker({ element: e }).setLngLat([pickup.lng, pickup.lat]).addTo(m));
      pts.push([pickup.lng, pickup.lat]);
    }
    for (const n of numbered ?? []) {
      const e = document.createElement("button");
      e.className = `marker-n ${n.pick ? "pick" : ""}`;
      e.textContent = String(n.n);
      e.setAttribute("aria-label", `Option ${n.n}: ${n.label}`);
      e.onclick = (ev) => {
        ev.stopPropagation();
        handlers.current.onNumbered?.(n.id);
      };
      markers.current.push(new maplibregl.Marker({ element: e }).setLngLat([n.lng, n.lat]).addTo(m));
      pts.push([n.lng, n.lat]);
    }
    m.resize();
    if (fit && pts.length > 1) {
      const b = pts.reduce((acc, p) => acc.extend(p), new maplibregl.LngLatBounds(pts[0], pts[0]));
      m.fitBounds(b, { padding: 60, maxZoom: 14, duration: 600 });
    } else if (fit && pts.length === 1) {
      m.easeTo({ center: pts[0], zoom: Math.max(m.getZoom(), 12.5), duration: 600 });
    }
  }, [ready, numbered, pickup, fit]);

  if (failed) {
    return (
      <div className="map" role="img" aria-label={`${label} (map unavailable)`}>
        <div className="state">
          <p>
            <b>Map unavailable in this browser.</b> Map tiles were blocked or didn't arrive (privacy settings that hide the
            page address can cause this). Every shelter is still in the list, and nothing else on this page needs the map.
          </p>
        </div>
      </div>
    );
  }
  return (
    <div className="map" aria-label={label} role="region">
      <div ref={el} className="ml" />
    </div>
  );
}
