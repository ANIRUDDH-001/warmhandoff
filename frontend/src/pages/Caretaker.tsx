import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, currentWorkspace } from "../api";
import { Empty, ErrorState, Icon, Loading, SimTag } from "../components/ui";
import { categoryName, clock, countdown, shortName } from "../format";
import type { Pool, Referral } from "../types";

const REASONS: [code: string, label: string][] = [
  ["full", "Full tonight"],
  ["cannot_take_group", "Can't take this group"],
  ["needs_not_met", "Can't meet this group's needs"],
  ["closed", "Closed tonight"],
];

export default function CaretakerPage() {
  const [list, setList] = useState<Referral[] | null>(null);
  const [pools, setPools] = useState<Record<string, Pool>>({});
  const [err, setErr] = useState<string | null>(null);
  const hasWs = !!currentWorkspace();

  const load = useCallback(
    () =>
      api.caretaker.list().then(
        (x) => {
          setList(x.referrals.filter((r) => r.state === "REQUESTED" || r.state === "HELD"));
          setPools(Object.fromEntries((x.pools ?? []).map((p) => [p.code, p])));
          setErr(null);
        },
        (e) => setErr(e instanceof ApiError ? e.message : "Couldn't load requests."),
      ),
    [],
  );

  useEffect(() => {
    if (!hasWs) {
      setList([]);
      return;
    }
    load();
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [hasWs, load]);

  return (
    <div className="l-page">
      <div className="ct-banner" role="note">
        <Icon name="sim" size={20} />
        <div>
          <b>Simulated shelter view.</b> WarmHandoff has no authorised link to real caretakers yet, so in this demo you play the caretaker.
          Your answers go through the same backend as a real reply (holds, place counts, timeouts and audit), and every one is marked as simulated.
        </div>
      </div>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1 className="t">Incoming requests <SimTag /></h1>
      </div>

      {err && !list && <ErrorState message={err} onRetry={load} />}
      {!list && !err && <Loading label="Loading requests…" />}
      {list && list.length === 0 && (
        <div className="card">
          <Empty title="No open requests" action={<Link className="btn btn-quiet" to="/new">Make a referral first</Link>}>
            Requests from this browser's demo workspace appear here.
          </Empty>
        </div>
      )}
      {list?.map((r) => <RequestCard key={r.id + r.version} r={r} pool={pools[r.current.code] ?? null} onChange={load} />)}
    </div>
  );
}

function RequestCard({ r, pool, onChange }: { r: Referral; pool: Pool | null; onChange: () => void }) {
  const [draft, setDraft] = useState<string | null>(null); // null: show the server's number
  const [base, setBase] = useState<number | null>(null); // pool version when editing began
  const free = draft ?? String(pool ? pool.free : r.places);
  const [minutes, setMinutes] = useState(30);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [left, setLeft] = useState(r.seconds_left ?? 0);

  useEffect(() => {
    const start = Date.now();
    const base = r.seconds_left ?? 0;
    const t = setInterval(() => setLeft(Math.max(0, base - (Date.now() - start) / 1000)), 1000);
    return () => clearInterval(t);
  }, [r.seconds_left]);

  const run = async (name: string, fn: () => Promise<unknown>) => {
    setBusy(name);
    setMsg(null);
    try {
      await fn();
      onChange();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Couldn't reach the server.");
    } finally {
      setBusy(null);
    }
  };

  const savePlaces = () => {
    const n = Number(free);
    if (!Number.isInteger(n) || n < 0 || n > 500) return setMsg("Enter a whole number from 0 to 500.");
    run("places", async () => {
      try {
        await api.caretaker.places(r.current.code, n, base ?? (pool ? pool.version : 0));
      } finally {
        setDraft(null); // show what the server now says, whether or not the save went through
        setBase(null);
      }
    });
  };
  const enough = !!pool && pool.available >= r.places;

  return (
    <article className="card pad ct-card rise" aria-labelledby={`ct-${r.id}`}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 id={`ct-${r.id}`} className="sec" style={{ margin: 0 }}>{shortName(r.current.name)} · code {r.current.code}</h2>
        <span className={`pill ${r.state}`}>{r.state === "HELD" ? `Held until ${clock(r.expires_at)}` : `Reply within ${countdown(left)}`}</span>
      </div>
      <p style={{ marginTop: 8 }}>
        <b>{r.places === 1 ? "1 person" : `${r.places} people`}</b>: {r.intake.people.map((p) => categoryName[p.category]).join(", ")}
        {r.current.eta_s !== null && <> · about {Math.round(r.current.eta_s / 60)} min away</>}
      </p>
      {r.intake.people.some((p) => p.wheelchair === "yes") && <p className="small">Someone uses a wheelchair or can't use stairs.</p>}
      {r.intake.people.some((p) => p.unwell === "yes") && <p className="small">Someone is unwell.</p>}
      {r.current.suitability_confirmed && (
        <p className="small"><Icon name="check" size={13} /> The volunteer says they called and you confirmed this shelter takes everyone in the group.</p>
      )}

      {r.state === "REQUESTED" && (
        <div className="stack" style={{ marginTop: 14 }}>
          <div className="row">
            <label htmlFor={`free-${r.id}`} className="lbl">Empty beds right now</label>
            <input id={`free-${r.id}`} className="textarea" style={{ minHeight: 40, width: 90 }} inputMode="numeric" value={free} onChange={(e) => { if (draft === null) setBase(pool ? pool.version : 0); setDraft(e.target.value); }} />
            <button className="btn btn-quiet btn-sm" disabled={!!busy || draft === null && !!pool} onClick={savePlaces}>{busy === "places" ? "Saving…" : "Save"}</button>
          </div>
          <p className="small muted" aria-live="polite">
            {pool
              ? `${pool.free} empty · ${pool.held} held for WarmHandoff · ${pool.available} can be held. Count beds you're already holding as empty.`
              : "Save how many beds are empty before you hold any."}
          </p>
          <div className="row">
            <label htmlFor={`min-${r.id}`} className="lbl">Hold for</label>
            <select id={`min-${r.id}`} className="textarea" style={{ minHeight: 40, width: 130 }} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
              {[5, 15, 30, 45, 60].map((m) => <option key={m} value={m}>{m} minutes</option>)}
            </select>
            <button
              className="btn btn-sim"
              disabled={!!busy || !enough}
              title={!pool ? "Save the number of empty beds first" : !enough ? "Not enough empty beds to hold for this group" : undefined}
              onClick={() => run("confirm", () => api.caretaker.act(r.id, "confirm", { hold_minutes: minutes }))}
            >
              {busy === "confirm" ? "Holding…" : `Hold ${r.places} place${r.places === 1 ? "" : "s"}`}
            </button>
          </div>
          <div className="row">
            <span className="lbl">Or decline:</span>
            {REASONS.map(([reason, label]) => (
              <button key={reason} className="chip" disabled={!!busy} onClick={() => run("decline", () => api.caretaker.act(r.id, "decline", { reason }))}>{label}</button>
            ))}
          </div>
        </div>
      )}

      {r.state === "HELD" && (
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn btn-sim" disabled={!!busy} onClick={() => run("arrived", () => api.caretaker.act(r.id, "arrived"))}>{busy === "arrived" ? "Saving…" : "Mark as arrived"}</button>
          {r.extension === "requested" && (
            <button className="btn btn-quiet" disabled={!!busy} onClick={() => run("extend", () => api.caretaker.act(r.id, "extend"))}>Give 15 more minutes</button>
          )}
          {r.extension === "granted" && <span className="small muted">Extension given</span>}
        </div>
      )}
      {msg && <p className="errbox" role="alert" style={{ marginTop: 10 }}>{msg}</p>}
    </article>
  );
}
