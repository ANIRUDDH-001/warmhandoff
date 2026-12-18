import type { City, Decision, IntakeIn, Pool, Referral, ShelterDetail } from "./types";
import type { Insights } from "./insights";
import type { Assessment, Calculation, ExploreRequest } from "./allocation";

const BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";
const VOL = "wh.volunteer";
const CT = "wh.caretaker";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public retryAfter?: number) {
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
  const deadline = AbortSignal.timeout(20000);
  const signal = opts.signal ? AbortSignal.any([opts.signal, deadline]) : deadline;
  const safe = method === "GET" || !!opts.idem;
  for (let attempt = 0; ; attempt++) {
    try {
      return await send();
    } catch (e) {
      if (!safe || attempt >= 2 || signal.aborted || !(e instanceof ApiError) || ![0, 429, 503].includes(e.status)) throw e;
      const delay = Math.max(e.retryAfter ?? 0, 250 * 2 ** attempt + Math.random() * 250);
      if (delay > 5000) throw e;
      await new Promise<void>((resolve, reject) => {
        const abort = () => { clearTimeout(timer); reject(signal.reason); };
        const timer = setTimeout(() => { signal.removeEventListener("abort", abort); resolve(); }, delay);
        signal.addEventListener("abort", abort, { once: true });
        if (signal.aborted) abort();
      });
    }
  }

  async function send(): Promise<T> {
    let res: Response;
    try {
      res = await fetch(BASE + path, {
        method,
        headers,
        body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
        signal,
      });
    } catch (e) {
      if (opts.signal?.aborted) throw e;
      throw new ApiError(0, "network", "Can't reach WarmHandoff. Check your connection and try again.");
    }
    let data: unknown = null;
    try {
      data = await res.json();
    } catch {
      if (res.ok) throw new ApiError(0, "network", "The response was interrupted. Try again.");
    }
    if (!res.ok) {
      const err = (data as { error?: { code: string; message: string } })?.error;
      const retry = res.headers.get("Retry-After");
      const wait = retry ? (Number.isFinite(Number(retry)) ? Number(retry) * 1000 : Date.parse(retry) - Date.now()) : undefined;
      throw new ApiError(res.status, err?.code ?? "http", err?.message ?? `Request failed (${res.status}).`, Number.isFinite(wait) ? wait : undefined);
    }
    return data as T;
  }
}

/** Volunteer session for this browser; created on first use (a fresh, isolated demo workspace). */
export async function volunteer(): Promise<Session> {
  const s = read(VOL);
  if (s) return s;
  if (!initializing) {
    const generation = sessionGeneration;
    const promise = request<Session>("POST", "/sessions").then((fresh) => {
      if (generation !== sessionGeneration) throw new ApiError(409, "workspace_changed", "The workspace was reset. Try again.");
      localStorage.setItem(VOL, JSON.stringify({ token: fresh.token, workspace: fresh.workspace }));
      localStorage.removeItem(CT);
      return fresh;
    }).finally(() => { if (initializing === promise) initializing = null; });
    initializing = promise;
  }
  return initializing;
}

let initializing: Promise<Session> | null = null;
let sessionGeneration = 0;

export function currentWorkspace(): string | null {
  return read(VOL)?.workspace ?? null;
}

export function resetWorkspace() {
  sessionGeneration++;
  initializing = null;
  localStorage.removeItem(VOL);
  localStorage.removeItem(CT);
  sessionStorage.clear();
}

async function caretaker(): Promise<Session> {
  const s = read(CT);
  const v = await volunteer();
  if (s && s.workspace === v.workspace) return s;
  const fresh = await request<Session>("POST", "/sessions/caretaker", { token: v.token });
  if (currentWorkspace() !== v.workspace) throw new ApiError(409, "workspace_changed", "The workspace was reset. Try again.");
  localStorage.setItem(CT, JSON.stringify({ token: fresh.token, workspace: fresh.workspace }));
  return fresh;
}

/** A session expiry requires an explicit new workspace from the user. */
async function withVolunteer<T>(fn: (token: string) => Promise<T>): Promise<T> {
  try {
    return await fn((await volunteer()).token);
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      throw new ApiError(401, "session_expired", "Your workspace session expired. Start a new demo workspace to continue.");
    }
    throw e;
  }
}

export const api = {
  city: (signal?: AbortSignal) => request<City>("GET", "/city", { signal }),
  insights: (signal?: AbortSignal) => request<Insights>("GET", "/insights", { signal }),
  allocation: (body: ExploreRequest, signal?: AbortSignal) =>
    withVolunteer(token => request<Assessment | Calculation>("POST", "/allocation/explore", { body, token, signal })),
  shelter: (code: string, signal?: AbortSignal) => request<ShelterDetail>("GET", `/shelters/${encodeURIComponent(code)}`, { signal }),
  options: (intake: IntakeIn) =>
    withVolunteer((token) =>
      request<Decision>("POST", "/options", {
        token,
        body: { people: intake.people, pickup: intake.pickup, after_referral: intake.after_referral },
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
  referrals: (cursor?: string, signal?: AbortSignal) => withVolunteer((token) => request<{ referrals: Referral[]; server_time: number; next_cursor?: string }>("GET", `/referrals${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`, { token, signal })),
  referral: (id: string, signal?: AbortSignal) => withVolunteer((token) => request<Referral>("GET", `/referrals/${id}`, { token, signal })),
  act: (id: string, action: "cancel" | "fallback" | "extend", body: object = {}) =>
    withVolunteer((token) => request<Referral>("POST", `/referrals/${id}/${action}`, { token, body })),
  caretaker: {
    list: async (cursor?: string, signal?: AbortSignal) =>
      request<{ referrals: Referral[]; pools: Pool[]; server_time: number; next_cursor?: string }>("GET", `/caretaker/referrals${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`, { token: (await caretaker()).token, signal }),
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
