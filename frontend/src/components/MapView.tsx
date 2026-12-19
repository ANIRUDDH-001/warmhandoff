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
  kind: "a" | "b" | "c" | "x" | "u";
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

const COLORS = { a: "#1d7a52", b: "#9a600e", c: "#5e625d", x: "#b42318", u: "#6d4984" };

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
    // The Amazon Location style asks for a globe. A city map gains nothing from it, and on some GPUs the globe
    // path (constant pixel readbacks) left parts of the canvas unpainted after scrolling, showing the bare
    // container. Pin the flat projection every time a style loads.
    m.on("style.load", () => m.setProjection({ type: "mercator" }));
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
      m.addSource("dots", { type: "geojson", data: { type: "FeatureCollection", features: [] },
        cluster: true, clusterRadius: 38, clusterMaxZoom: 14,
        clusterProperties: {
          reported: ["+", ["case", ["==", ["get", "kind"], "a"], 1, 0]],
          over: ["+", ["case", ["==", ["get", "kind"], "x"], 1, 0]],
          earlier: ["+", ["case", ["==", ["get", "kind"], "b"], 1, 0]],
          missing: ["+", ["case", ["==", ["get", "kind"], "c"], 1, 0]],
          uncertain: ["+", ["case", ["==", ["get", "kind"], "u"], 1, 0]],
        },
      });
      const clusterMarkers = new Map<number, maplibregl.Marker>();
      const updateClusters = () => {
        const visible = new Set<number>();
        for (const f of m.querySourceFeatures("dots")) {
          if (!f.properties?.cluster || f.geometry.type !== "Point") continue;
          const id = Number(f.properties.cluster_id);
          visible.add(id);
          if (clusterMarkers.has(id)) continue;
          const counts = [f.properties.reported, f.properties.over, f.properties.earlier, f.properties.missing, f.properties.uncertain].map(Number);
          const total = Number(f.properties.point_count);
          const colors = [COLORS.a, COLORS.x, COLORS.b, COLORS.c, COLORS.u];
          let offset = 0;
          const stops = counts.map((n, i) => {
            const start = offset;
            offset += n / total * 100;
            return `${colors[i]} ${start}% ${offset}%`;
          });
          const el = document.createElement("button");
          el.className = "map-cluster";
          el.style.background = `conic-gradient(${stops.join(",")})`;
          el.setAttribute("aria-label", `${total} shelters: ${counts[0]} within capacity, ${counts[1]} over, ${counts[2]} earlier, ${counts[3]} missing, ${counts[4]} counts need context. Explore cluster.`);
          el.title = el.getAttribute("aria-label")!;
          const count = document.createElement("span");
          count.textContent = String(total);
          el.append(count);
          const center = f.geometry.coordinates as [number, number];
          el.onclick = async event => {
            event.stopPropagation();
            const source = m.getSource("dots") as GeoJSONSource;
            try {
              const leaves = await source.getClusterLeaves(id, total, 0);
              // Identical coordinates never separate by zoom. Open the directory's
              // co-located shelter choices directly instead of zooming indefinitely.
              const first = leaves[0];
              if (first?.geometry.type === "Point" && leaves.every(leaf =>
                leaf.geometry.type === "Point" && leaf.geometry.coordinates[0] === first.geometry.coordinates[0] &&
                leaf.geometry.coordinates[1] === first.geometry.coordinates[1])) {
                handlers.current.onDot?.(String(first.properties?.id));
                return;
              }
              const zoom = await source.getClusterExpansionZoom(id);
              m.easeTo({center, zoom, duration: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 300});
            } catch {
              // A filter can replace the source while expansion is being resolved.
              // The directory stays usable and a new cluster can be selected.
            }
          };
          const marker = new maplibregl.Marker({element: el}).setLngLat(center).addTo(m);
          clusterMarkers.set(id, marker);
        }
        for (const [id, marker] of clusterMarkers) {
          if (!visible.has(id)) { marker.remove(); clusterMarkers.delete(id); }
        }
      };
      m.on("moveend", updateClusters);
      m.on("sourcedata", e => {
        if (e.sourceId !== "dots" || !e.isSourceLoaded) return;
        for (const marker of clusterMarkers.values()) marker.remove();
        clusterMarkers.clear();
        updateClusters();
      });
      m.once("remove", () => clusterMarkers.forEach(marker => marker.remove()));
      m.addLayer({
        id: "dots",
        type: "circle",
        source: "dots",
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 4, 13, 8],
          "circle-color": ["match", ["get", "kind"], "a", COLORS.a, "b", "#ffffff", "c", "#ffffff", "x", COLORS.x, "u", COLORS.u, "#999"],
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
    if (fit && dots?.length && !fitted.current) {
      fitted.current = true;
      const b = dots.reduce((acc, d) => acc.extend([d.lng, d.lat]), new maplibregl.LngLatBounds([dots[0].lng, dots[0].lat], [dots[0].lng, dots[0].lat]));
      m.resize();
      m.fitBounds(b, { padding: 30, duration: 0 });
    }
  }, [ready, dots, fit]);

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
      <div className="map map-unavailable" role="img" aria-label={`${label} (map unavailable)`}>
        <div className="state">
          <p>
            <b>Map unavailable in this browser.</b> Map tiles could not load. Continue using the shelter list or a known pickup landmark.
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
