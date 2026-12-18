import type { LastReport, ShelterType, SnapshotMeta, Verdict } from "./types";

export interface Coverage {
  shelters: number;
  shelter_nights: number;
  reported_shelter_nights: number;
  timestamped_shelter_nights: number;
  reporting_completeness: number | null;
  timestamped_completeness: number | null;
  all_nights: number;
  intermittent: number;
  silent: number;
  missing_latest: number;
  without_coordinates: number;
  zero_capacity: number;
  unknown_capacity: number;
  comparable_shelter_nights: number;
  exceedance_shelter_nights: number;
  exact_capacity_shelter_nights: number;
  repeat_exceedance_shelters: number;
}

export interface InsightNight {
  night: string;
  locations: number;
  capacity: number;
  capacity_known_shelters: number;
  reporting: number;
  timestamped_reporting: number;
  uncertain_reporting: number;
  comparable_reporting: number;
  reporting_capacity: number;
  occupied: number;
  comparable_occupied: number;
  occupied_without_capacity: number;
  over_capacity: number;
  at_capacity: number;
  reported_zero_capacity: number;
  reported_unknown_capacity: number;
  reporting_coverage: number | null;
  known_capacity_coverage: number | null;
  comparable_occupancy: number | null;
  filing_delay: {
    samples: number;
    before_reference: number;
    median_hours: number | null;
    max_hours: number | null;
    latest_filed_at: string | null;
  };
  cohort: { shelters: number; capacity: number; occupied: number; occupancy: number | null };
}

export type ObservationStatus = "missing" | "uncertain" | "no_capacity" | "over" | "at" | "within";

export interface InsightShelter {
  code: string;
  name: string;
  type: ShelterType;
  capacity: number | null;
  located: boolean;
  reported_nights: number;
  timestamped_nights: number;
  comparable_nights: number;
  exceedance_nights: number;
  exact_capacity_nights: number;
  peak_count: number | null;
  peak_ratio: number | null;
  max_exceedance: number | null;
  night_counts: (number | null)[];
  night_status: ObservationStatus[];
}

export interface InsightCandidate {
  code: string;
  name: string;
  straight_m: number;
  verdict: Verdict;
  last_report: LastReport;
  notes: string[];
}

export interface Comparison {
  scenario: string;
  landmark: string;
  within_scope: number;
  verdict_counts: Record<Verdict, number>;
  nearest: InsightCandidate | null;
  nearest_not_ruled_out: InsightCandidate | null;
  nearest_supported: InsightCandidate | null;
  documented_distance_gap_m: number | null;
  recent_supported: number;
  recent_unknown: number;
  clarification: InsightCandidate[];
}

export interface Insights extends SnapshotMeta {
  schema_version: 1;
  stale: boolean;
  ingest: { ok: boolean; at: number; message: string } | null;
  window: string[];
  latest_timestamped_night: string | null;
  summary: Coverage;
  nightly: InsightNight[];
  by_type: (Coverage & { type: ShelterType })[];
  directory_truncated: boolean;
  directory: InsightShelter[];
  proximity: {
    radius_m: number;
    recent_evidence_night: string | null;
    scenarios: { id: string; label: string }[];
    landmarks: { id: string; label: string }[];
    comparisons: Comparison[];
  };
}
