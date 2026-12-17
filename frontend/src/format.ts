import type { Category, ShelterType, Tier } from "./types";

const IST = "Asia/Kolkata";

export const typeName: Record<ShelterType, string> = {
  rcc: "Building",
  porta_cabin: "Porta cabin",
  tent: "Tent",
  special_drive: "Special drive",
  temporary: "Temporary building",
  summer: "Summer shelter",
};

export const categoryName: Record<Category, string> = {
  woman: "Woman",
  man: "Man",
  transgender: "Transgender person",
  girl: "Girl (under 18)",
  boy: "Boy (under 18)",
  child: "Child (gender not disclosed)",
  not_disclosed: "Adult (gender not disclosed)",
};

export const tierLabel: Record<Tier, string> = {
  A: "Reported last night",
  B: "Earlier report only",
  C: "No recent report",
};

export function dayName(isoDate: string): string {
  const d = new Date(isoDate + "T12:00:00+05:30");
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: IST });
}

export function clock(iso: string | number): string {
  const d = typeof iso === "number" ? new Date(iso * 1000) : new Date(iso);
  return d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", timeZone: IST });
}

export function dateTime(iso: string | number): string {
  const d = typeof iso === "number" ? new Date(iso * 1000) : new Date(iso);
  return d.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: IST });
}

/** "3 h ago", "2 days ago" relative to now. */
export function ago(iso: string | number | null, now = Date.now()): string {
  if (iso === null) return "never";
  const t = typeof iso === "number" ? iso * 1000 : new Date(iso).getTime();
  const mins = Math.max(0, Math.round((now - t) / 60000));
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  if (h < 36) return `${h} h ago`;
  return `${Math.round(h / 24)} days ago`;
}

export function minutes(seconds: number): string {
  const m = Math.max(1, Math.round(seconds / 60));
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

export function km(meters: number): string {
  return meters < 1000 ? `${Math.round(meters / 10) * 10} m` : `${(meters / 1000).toFixed(1)} km`;
}

export function countdown(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, "0")}`;
}

export function pct(part: number, whole: number): number {
  return whole > 0 ? Math.round((part / whole) * 1000) / 10 : 0;
}

/** Shorten DUSIB names that carry long trailing notes, for map labels and lists. */
export function shortName(name: string): string {
  return name.replace(/\s*\((?:Open on|New Open|Adjoining|Rangshala)[^)]*\)/gi, "").trim();
}
