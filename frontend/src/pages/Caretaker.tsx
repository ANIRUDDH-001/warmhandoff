import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, currentWorkspace } from "../api";
import { Empty, ErrorState, Icon, Loading, SimTag } from "../components/ui";
import { categoryName, clock, countdown, shortName } from "../format";
import type { Pool, Referral } from "../types";
import { usePolling } from "../polling";
import { useCity } from "../App";

const REASONS: [code: string, label: string][] = [
  ["full", "Full tonight"],
  ["cannot_take_group", "Can't take this group"],
  ["needs_not_met", "Can't meet this group's needs"],
  ["closed", "Closed tonight"],
];

export default function CaretakerPage() {
  const {city} = useCity();
  const [list, setList] = useState<Referral[] | null>(null);
  const [pools, setPools] = useState<Record<string, Pool>>({});
  const [err, setErr] = useState<string | null>(null);
  const hasWs = !!currentWorkspace();
  const [cursor, setCursor] = useState<string>();
  const [nextCursor, setNextCursor] = useState<string>();

  const load = usePolling(async (signal) => {
      try {
        const x = await api.caretaker.list(cursor, signal);
        if (!signal.aborted) {
          setList(x.referrals);
          setPools(Object.fromEntries((x.pools ?? []).map((p) => [p.code, p])));
          setNextCursor(x.next_cursor);
          setErr(null);
        }
        return x.referrals.some((r) => r.state === "REQUESTED" || r.state === "HELD") ? 4000 : 12000;
      } catch (e) {
        if (!signal.aborted) setErr(e instanceof ApiError ? e.message : "Couldn't load requests.");
        throw e;
      }
  }, hasWs, cursor);

  const active = list?.filter(r => r.state === "REQUESTED" || r.state === "HELD") ?? [];
  const closed = list?.filter(r => r.state !== "REQUESTED" && r.state !== "HELD") ?? [];
  return (
    <div className="l-page">
      <div className="ct-banner" role="note">
        <Icon name="sim" size={20} />
        <div>
          <b>Simulated shelter view.</b> Manage fictional requests and places in your demo workspace. Every response is recorded as simulated.
        </div>
      </div>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1 className="t">Incoming requests <SimTag /></h1>
      </div>

      {err && !list && <ErrorState message={err} onRetry={load} />}
      {err && list && <p className="warnbox" role="status">{err} Showing the last loaded requests and counts.</p>}
      {!list && !err && hasWs && <Loading label="Loading requests…" />}
      {(!hasWs || (list && active.length === 0)) && (
        <div className="card">
          <Empty title="No open requests" action={<Link className="btn btn-quiet" to="/new">Make a referral first</Link>}>
            Requests from this browser's demo workspace appear here.
          </Empty>
        </div>
      )}
      {active.map((r) => <RequestCard key={r.id + ":" + r.attempt} r={r} capacity={city?.shelters.find(s=>s.code===r.current.code)?.capacity ?? undefined} pool={pools[r.current.code] ?? null} onChange={load} />)}
      {!!closed.length && <section className="card pad"><h2 className="sec">Completed requests</h2>{closed.map(r => <Link className="shelter-row" key={r.id} to={`/referrals/${r.id}`}><span><strong>{shortName(r.current.name)}</strong><small className="muted">{r.places} {r.places === 1 ? "person" : "people"} · simulated</small>{pools[r.current.code] && <small className="muted" style={{display:"block"}}>{pools[r.current.code].free} empty · {pools[r.current.code].held} held · {pools[r.current.code].available} unreserved</small>}</span><span className={`pill ${r.state}`}>{r.state === "ARRIVED" ? "Arrived" : r.state === "EXPIRED" ? "Expired" : r.state === "CANCELLED" ? "Cancelled" : "Declined"}</span></Link>)}</section>}
      <div className="row">
        {cursor && <button className="btn btn-quiet" onClick={() => setCursor(undefined)}>First page</button>}
        {nextCursor && <button className="btn btn-quiet" onClick={() => setCursor(nextCursor)}>Next page</button>}
      </div>
    </div>
  );
}

function RequestCard({ r, pool, capacity, onChange }: { r: Referral; pool: Pool | null; capacity?: number; onChange: () => void }) {
  const [draft, setDraft] = useState<string | null>(null); // null: show the server's number
  const [base, setBase] = useState<number | null>(null); // pool version when editing began
  const free = draft ?? String(pool ? pool.free : r.places);
  const [minutes, setMinutes] = useState(30);
  const [busy, setBusy] = useState<string | null>(null);
  const running = useRef(false);
  const [uncertain, setUncertain] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [left, setLeft] = useState(r.seconds_left ?? 0);

  useEffect(() => {
    setUncertain(false);
  }, [r.server_time, pool?.version]);

  useEffect(() => {
    const start = Date.now();
    const base = r.seconds_left ?? 0;
    const t = setInterval(() => setLeft(Math.max(0, base - (Date.now() - start) / 1000)), 1000);
    return () => clearInterval(t);
  }, [r.seconds_left]);

  const run = async (name: string, fn: () => Promise<unknown>) => {
    if (running.current || uncertain) return;
    running.current = true;
    setBusy(name);
    setMsg(null);
    try {
      await fn();
      onChange();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Couldn't reach the server.");
      if (!(e instanceof ApiError) || e.status === 0 || e.status >= 500) setUncertain(true);
      onChange();
    } finally {
      running.current = false;
      setBusy(null);
    }
  };

  const savePlaces = () => {
    const n = Number(free);
    if (!Number.isInteger(n) || n < 0 || n > 500) return setMsg("Enter a whole number from 0 to 500.");
    run("places", async () => {
      try {
        await api.caretaker.places(r.current.code, n, base ?? (pool ? pool.version : 0));
              setDraft(null);
        setBase(null);
      } catch (error) {
        if (error instanceof ApiError && error.code === "pool_changed") {
          setBase(null); // retain draft; retry against refreshed pool version
        }
        throw error;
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
        <p className="small"><Icon name="check" size={13} /> The volunteer recorded simulated suitability confirmation for this group.</p>
      )}

      <dl className="pool-metrics">
        <div><dt>Listed capacity</dt><dd>{capacity ?? "—"}</dd></div>
        <div><dt>Empty (simulated)</dt><dd>{pool?.free ?? "—"}</dd></div>
        <div><dt>Held</dt><dd>{pool?.held ?? "—"}</dd></div>
        <div><dt>Unreserved</dt><dd>{pool?.available ?? "—"}</dd></div>
      </dl>
      {r.state === "REQUESTED" && (
        <div className="stack" style={{ marginTop: 14 }}>
          <div className="row">
            <label htmlFor={`free-${r.id}`} className="lbl">Empty beds right now</label>
            <input id={`free-${r.id}`} className="textarea" style={{ minHeight: 40, width: 90 }} inputMode="numeric" value={free} onChange={(e) => { if (draft === null) setBase(pool ? pool.version : 0); setDraft(e.target.value); }} />
            <button className="btn btn-quiet btn-sm" disabled={!!busy || uncertain || draft === null && !!pool} onClick={savePlaces}>{busy === "places" ? "Saving…" : "Save"}</button>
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
              disabled={!!busy || uncertain || !enough}
              title={!pool ? "Save the number of empty beds first" : !enough ? "Not enough empty beds to hold for this group" : undefined}
              onClick={() => run("confirm", () => api.caretaker.act(r.id, "confirm", { hold_minutes: minutes }))}
            >
              {busy === "confirm" ? "Holding…" : `Hold ${r.places} place${r.places === 1 ? "" : "s"}`}
            </button>
          </div>
          {!enough && <p className="small muted">{pool ? "Not enough unreserved places to hold for this group." : "Save the empty-place count before holding places."}</p>}
          <div className="row">
            <span className="lbl">Or decline:</span>
            {REASONS.map(([reason, label]) => (
              <button key={reason} className="chip" disabled={!!busy || uncertain} onClick={() => run("decline", () => api.caretaker.act(r.id, "decline", { reason }))}>{label}</button>
            ))}
          </div>
        </div>
      )}

      {r.state === "HELD" && (
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn btn-sim" disabled={!!busy || uncertain} onClick={() => run("arrived", () => api.caretaker.act(r.id, "arrived"))}>{busy === "arrived" ? "Saving…" : "Mark as arrived"}</button>
          {r.extension === "requested" && (
            <button className="btn btn-quiet" disabled={!!busy || uncertain} onClick={() => run("extend", () => api.caretaker.act(r.id, "extend"))}>Give 15 more minutes</button>
          )}
          {r.extension === "granted" && <span className="small muted">Extension given</span>}
          <Link className="btn btn-quiet" to={`/referrals/${r.id}`}>Open referral to release hold</Link>
        </div>
      )}
      {msg && <p className="errbox" role="alert" style={{ marginTop: 10 }}>{msg}</p>}
    </article>
  );
}
