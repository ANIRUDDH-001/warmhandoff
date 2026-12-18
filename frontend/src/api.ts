import type { City, Decision, IntakeIn, Pool, Referral, ShelterDetail } from "./types";

const BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";
const VOL = "wh.volunteer";
const CT = "wh.caretaker";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

interface Session {
  token: string;
  workspace: string;
}

function read(key: string): Session | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}

async function request<T>(method: string, path: string, opts: { body?: unknown; token?: string; idem?: string; signal?: AbortSignal } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (opts.body !== undefined) headers["content-type"] = "application/json";
  if (opts.token) headers.authorization = `Bearer ${opts.token}`;
  if (opts.idem) headers["idempotency-key"] = opts.idem;
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      method,
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: opts.signal ?? AbortSignal.timeout(20000),
    });
  } catch (e) {
    if ((e as Error).name === "AbortError" && opts.signal?.aborted) throw e;
    throw new ApiError(0, "network", "Can't reach WarmHandoff. Check your connection and try again.");
  }
  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    /* non-JSON error */
  }
  if (!res.ok) {
    const err = (data as { error?: { code: string; message: string } })?.error;
    throw new ApiError(res.status, err?.code ?? "http", err?.message ?? `Request failed (${res.status}).`);
  }
  return data as T;
}

/** Volunteer session for this browser; created on first use (a fresh, isolated demo workspace). */
export async function volunteer(): Promise<Session> {
  const s = read(VOL);
  if (s) return s;
  const fresh = await request<Session & { role: string }>("POST", "/sessions");
  localStorage.setItem(VOL, JSON.stringify({ token: fresh.token, workspace: fresh.workspace }));
  localStorage.removeItem(CT);
  return { token: fresh.token, workspace: fresh.workspace };
}

export function currentWorkspace(): string | null {
  return read(VOL)?.workspace ?? null;
}

export function resetWorkspace() {
  localStorage.removeItem(VOL);
  localStorage.removeItem(CT);
  sessionStorage.clear();
}

async function caretaker(): Promise<Session> {
  const s = read(CT);
  const v = await volunteer();
  if (s && s.workspace === v.workspace) return s;
  const fresh = await request<Session>("POST", "/sessions/caretaker", { token: v.token });
  localStorage.setItem(CT, JSON.stringify({ token: fresh.token, workspace: fresh.workspace }));
  return fresh;
}

/** Retry once with a new session when the stored one has expired. */
async function withVolunteer<T>(fn: (token: string) => Promise<T>): Promise<T> {
  try {
    return await fn((await volunteer()).token);
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      resetWorkspace();
      return fn((await volunteer()).token);
    }
    throw e;
  }
}

export const api = {
  city: (signal?: AbortSignal) => request<City>("GET", "/city", { signal }),
  shelter: (code: string) => request<ShelterDetail>("GET", `/shelters/${encodeURIComponent(code)}`),
  options: (intake: IntakeIn) =>
    withVolunteer((token) =>
      request<Decision>("POST", "/options", {
        token,
        body: { people: intake.people, pickup: intake.pickup },
      }),
    ),
  createReferral: (decisionId: string, choice: number, conf: Confirm, idem: string) =>
    withVolunteer((token) =>
      request<Referral>("POST", "/referrals", {
        token,
        idem,
        body: { decision_id: decisionId, choice, ...confirmBody(conf) },
      }),
    ),
  referrals: () => withVolunteer((token) => request<{ referrals: Referral[]; server_time: number }>("GET", "/referrals", { token })),
  referral: (id: string) => withVolunteer((token) => request<Referral>("GET", `/referrals/${id}`, { token })),
  act: (id: string, action: "cancel" | "fallback" | "extend", body: object = {}) =>
    withVolunteer((token) => request<Referral>("POST", `/referrals/${id}/${action}`, { token, body })),
  caretaker: {
    list: async () =>
      request<{ referrals: Referral[]; pools: Pool[]; server_time: number }>("GET", "/caretaker/referrals", { token: (await caretaker()).token }),
    /** `version` is the pool version the caretaker started editing from (0 when there was no pool yet). */
    places: async (code: string, free: number, version: number) =>
      request<{ pool: Pool }>("PUT", `/caretaker/places/${code}`, { token: (await caretaker()).token, body: { free, version } }),
    act: async (id: string, action: "confirm" | "decline" | "arrived" | "extend", body: object = {}) =>
      request<Referral>("POST", `/caretaker/referrals/${id}/${action}`, { token: (await caretaker()).token, body }),
  },
};

/** What the volunteer says they confirmed with one named shelter. Simulated in this demo: no shelter is contacted. */
export interface Confirm {
  code: string;
  suitability: boolean;
  capacity: boolean;
}

export function confirmBody(c: Confirm | null) {
  return c ? { confirm_code: c.code, confirmed_suitability: c.suitability, confirmed_capacity: c.capacity } : {};
}

export function newIdemKey(): string {
  return crypto.randomUUID().replace(/-/g, "");
}
