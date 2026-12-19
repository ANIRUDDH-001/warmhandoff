import type { LastReport, PersonIn, SnapshotMeta, Verdict } from "./types";

export interface GroupInput { id: string; landmark: string; people: PersonIn[] }
export interface CandidateInput { code: string; places: number }
export type Objective = "groups" | "people";
export interface Scenario { groups: GroupInput[]; candidates: CandidateInput[] }
export type ExploreRequest = Scenario & (
  { mode: "assess" } |
  { mode: "calculate"; objective: Objective; snapshot_id: string; confirmations: string[] }
);

export type Block = "incompatible" | "needs_confirmation" | "outside_radius" | "missing_coordinates" | "insufficient_capacity";
export interface Edge {
  group_id: string;
  code: string;
  verdict: Verdict;
  checks: { subject: string; verdict: Verdict; reason: string }[];
  distance_m: number | null;
  blocks: Block[];
  confirmation: string | null;
  simulated_confirmation: boolean;
}
export interface Assessment {
  mode: "assess" | "calculate";
  schema_version: 1;
  simulation: true;
  snapshot: SnapshotMeta;
  radius_m: number;
  candidates: {
    code: string;
    name: string;
    listed_capacity: number | null;
    simulated_places: number;
    latest_observation: LastReport | null;
    last_validated_report: LastReport;
  }[];
  matrix: Edge[];
}
export interface Plan {
  groups: number;
  people: number;
  distance_m: number;
  unallocated_groups: number;
  unallocated_people: number;
  remaining: Record<string, number>;
  assignments: ({
    group_id: string;
    people: number;
  } & (
    { code: string; distance_m: number; reason: "nearer_capacity_used" | "feasible_assignment"; nearer_full: string[] } |
    { code: null; distance_m: null; reason: "no_eligible_shelter" | "capacity_used"; blocks: Block[] }
  ))[];
}
export interface Calculation extends Assessment {
  mode: "calculate";
  objective: Objective;
  greedy: Plan;
  exact: Record<Objective, Plan>;
  order_sensitivity: { groups: number; people: number; orders: number; min_distance_m: number; max_distance_m: number }[];
}

export const scenarios = [
  { id: "competition", label: "Capacity competition" },
  { id: "tie", label: "Greedy already optimal" },
  { id: "shortage", label: "Some groups must wait" },
  { id: "wheelchair", label: "Step-free access needs confirmation" },
  { id: "excluded", label: "All candidates excluded" },
  { id: "tradeoff", label: "Groups-first or people-first" },
] as const;

export function example(id: string): Scenario {
  const group = (n: number, size: number): GroupInput => ({
    id: "g" + n, landmark: "kashmere",
    people: Array.from({ length: size }, (_, i) => ({
      category: id === "excluded" ? "man" : "woman",
      needs: { wheelchair: id === "wheelchair" && n === 1 && i === 0 ? "yes" : "no", deaddiction: "no", unwell: "no" },
    })),
  });
  const groups = id === "tradeoff" ? [group(1, 1), group(2, 1), group(3, 3)]
    : id === "tie" ? [group(1, 3), group(2, 2)] : [group(1, 2), group(2, 3)];
  const candidates = id === "tradeoff" || id === "shortage" ? [{ code: "191", places: 3 }]
    : [{ code: "191", places: 3 }, { code: "202", places: 2 }];
  return { groups, candidates };
}
