import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, volunteer, resetWorkspace } from "./api";

function storage() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
    removeItem: (key: string) => values.delete(key),
    clear: () => values.clear(),
  };
}

const session = { token: "fake-token", workspace: "ws_test" };
const conf = { code: "018", suitability: true, capacity: true };

describe("session and mutation retries", () => {
  beforeEach(() => {
    vi.stubGlobal("localStorage", storage());
    vi.stubGlobal("sessionStorage", storage());
    resetWorkspace();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("coalesces simultaneous volunteer initialization", async () => {
    const fetcher = vi.fn().mockResolvedValue(Response.json(session));
    vi.stubGlobal("fetch", fetcher);
    expect(await Promise.all([volunteer(), volunteer(), volunteer()])).toEqual([session, session, session]);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("does not create a new workspace after a mutation receives 401", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(Response.json(session))
      .mockResolvedValueOnce(Response.json({ error: { code: "unauthorised", message: "expired" } }, { status: 401 }));
    vi.stubGlobal("fetch", fetcher);
    await expect(api.createReferral("dec_test", 0, conf, "fixed-key")).rejects.toMatchObject({ code: "session_expired" });
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("retries referral creation using the identical key and payload", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(Response.json(session))
      .mockRejectedValueOnce(new TypeError("network"))
      .mockResolvedValueOnce(Response.json({ id: "ref_test" }, { status: 201 }));
    vi.stubGlobal("fetch", fetcher);
    await expect(api.createReferral("dec_test", 0, conf, "fixed-key")).resolves.toMatchObject({ id: "ref_test" });
    expect(fetcher.mock.calls[1][1].headers).toEqual(fetcher.mock.calls[2][1].headers);
    expect(fetcher.mock.calls[1][1].body).toEqual(fetcher.mock.calls[2][1].body);
  });

  it("does not automatically retry an uncertain fallback mutation", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(Response.json(session)).mockRejectedValueOnce(new TypeError("network"));
    vi.stubGlobal("fetch", fetcher);
    await expect(api.act("ref_test", "fallback")).rejects.toMatchObject({ code: "network" });
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
});
