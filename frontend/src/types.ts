// Shapes returned by the WarmHandoff API (backend/src/warmhandoff/api.py).

export type ShelterType = "rcc" | "porta_cabin" | "tent" | "special_drive" | "temporary" | "summer";

export interface SnapshotMeta {
  snapshot_id: string;
  page_generated_at: string;
  fetched_at: string;
  last_night: string;
  source: string;
}

export interface LastReport {
  count: number | null;
  night: string | null;
  reported_at: string | null;
}

export interface CityShelter {
  code: string;
  name: string;
  type: ShelterType;
  capacity: number | null;
  lat: number | null;
  lng: number | null;
  labels: Record<string, boolean>;
  last: LastReport;
  last_night_count: number | null;
  last_night_reported_at?: string | null;
  observed_nights?: number;
}

export interface TypeSummary {
  type: ShelterType;
  locations: number;
  capacity: number;
  reporting: number;
  reporting_capacity: number;
  occupied: number;
  comparable_occupied?: number;
}

export interface City extends SnapshotMeta {
  summary: {
    shelters: number;
    capacity: number;
    reporting: number;
    reporting_capacity: number;
    occupied: number;
    comparable_occupied?: number;
    comparable_reporting?: number;
    occupied_without_capacity?: number;
    uncertain_reporting?: number;
    silent_all_week: number;
    over_capacity_last_night: number;
    with_location: number;
    by_type: TypeSummary[];
  };
  ingest: { ok: boolean; at: number; message: string } | null;
  shelters: CityShelter[];
}

export interface ShelterDetail extends SnapshotMeta {
  shelter: {
    code: string;
    name: string;
    type: ShelterType;
    capacity: number | null;
    lat: number | null;
    lng: number | null;
    coord_source: string;
    labels: Record<string, boolean>;
    nights: { night: string; count: number | null; reported_at: string | null }[];
  };
  last: LastReport;
}

export type Category = "woman" | "man" | "transgender" | "girl" | "boy" | "child" | "not_disclosed";
export type Tri = "yes" | "no" | "unknown";
export interface PersonIn {
  category: Category;
  needs: { wheelchair: Tri; deaddiction: Tri; unwell: Tri };
}
export interface IntakeIn {
  people: PersonIn[];
  pickup: { lat: number; lng: number } | null;
  after_referral?: string;
}

export type Verdict = "yes" | "unknown" | "no";
export type Tier = "A" | "B" | "C";

export interface Option {
  rank: number;
  evidence_group?: number;
  needs_capacity_confirmation?: boolean;
  code: string;
  name: string;
  type: ShelterType;
  capacity: number;
  lat: number;
  lng: number;
  suitability: { verdict: Verdict; checks: { subject: string; verdict: Verdict; reason: string }[] };
  evidence: {
    tier: Tier;
    last_count: number | null;
    last_night: string | null;
    last_reported_at: string | null;
    over_capacity_recently: boolean;
    had_room: boolean | null;
  };
  travel: { meters: number; seconds: number; source: "road" | "estimate" };
  approx_location: boolean;
}

export interface Decision extends SnapshotMeta {
  intake: {
    people: { category: Category; wheelchair: Tri; deaddiction: Tri; unwell: Tri }[];
    group_size: number;
    pickup: { lat: number; lng: number };
  };
  decision_id: string;
  decision_expires_at: number;
  /** Browser clock when the decision arrived; expiry is measured from here so a wrong phone clock can't block requests. */
  received_at?: number;
  outcome: "recommend" | "confirm_first" | "abstain";
  decision_time: string;
  latest_night: string | null;
  routing: "road" | "estimate" | "mixed";
  notes: string[];
  options: Option[];
  unverified_nearby?: { code: string; name: string; suitability: Verdict; evidence: Option["evidence"]; straight_m: number }[];
  set_aside: { code: string; name: string; reason: string }[];
  set_aside_count: number;
  no_location_count: number;
}

export type RefState = "REQUESTED" | "HELD" | "ARRIVED" | "DECLINED" | "EXPIRED" | "CANCELLED";

export interface RefOption {
  code: string;
  name: string;
  lat: number | null;
  lng: number | null;
  eta_s: number | null;
  evidence_tier: string | null;
  suitability: string | null;
  approx_location?: boolean;
  needs_confirmation?: boolean;
  needs_capacity_confirmation?: boolean;
  to_confirm?: string[];
  confirmation?: { code: string; suitability: boolean; capacity: boolean; simulated: boolean } | null;
  suitability_confirmed?: boolean;
}

export interface Pool {
  code: string;
  free: number;
  held: number;
  available: number;
  version: number;
  updated_at: number;
}

export interface RefEvent {
  type: string;
  at: number;
  actor: "volunteer" | "caretaker" | "system";
  detail: Record<string, unknown>;
  simulated: boolean;
}

export interface Referral {
  id: string;
  state: RefState;
  version: number;
  attempt: number;
  created_at: number;
  updated_at: number;
  expires_at: number;
  held_at?: number;
  extension?: "requested" | "granted";
  places: number;
  intake: Decision["intake"];
  options: RefOption[];
  current: RefOption;
  events?: RefEvent[];
  server_time: number;
  seconds_left?: number;
  arrival_after_hold?: boolean;
}
