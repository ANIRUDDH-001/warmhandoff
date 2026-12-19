import type { Category, PersonIn, Tri } from "./types";

export const CATS: Category[] = ["woman", "man", "transgender", "girl", "boy", "child", "not_disclosed"];
export const NEEDS: { key: keyof PersonIn["needs"]; label: string; hint: string }[] = [
  { key: "wheelchair", label: "Uses a wheelchair or can't use stairs", hint: "Floor level on a shelter's name is never treated as step-free access." },
  { key: "deaddiction", label: "Wants de-addiction support", hint: "Some shelters are for de-addiction only." },
  { key: "unwell", label: "Unwell or just left hospital", hint: "For an emergency, call 112 first." },
];
export const TRI: { v: Tri; label: string }[] = [
  { v: "no", label: "No" },
  { v: "yes", label: "Yes" },
  { v: "unknown", label: "Don't know" },
];
export const PRESETS = [
  { id: "kashmere", name: "Kashmere Gate ISBT", lat: 28.6676, lng: 77.2283 },
  { id: "new-delhi", name: "New Delhi Railway Station", lat: 28.643, lng: 77.2194 },
  { id: "jama-masjid", name: "Jama Masjid", lat: 28.6507, lng: 77.2334 },
  { id: "aiims", name: "AIIMS", lat: 28.5672, lng: 77.21 },
  { id: "nizamuddin", name: "Nizamuddin Station", lat: 28.5888, lng: 77.2536 },
];

export const blankPerson = (): PersonIn => ({
  category: "not_disclosed", needs: { wheelchair: "unknown", deaddiction: "unknown", unwell: "unknown" },
});
