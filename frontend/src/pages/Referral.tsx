import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, confirmBody } from "../api";
import MapView from "../components/Map";
import { ErrorState, Icon, Loading, Ring, SimTag } from "../components/ui";
import { categoryName, clock, countdown, minutes, shortName } from "../format";
import type { RefEvent, Referral } from "../types";
import { DRAFT } from "./Intake";
import { usePolling } from "../polling";

const REPLY_S = 180;
const POLL_MS = 4000;

/** Seconds left on the server clock, ticking locally between polls. */
function useCountdown(r: Referral | null, receivedAt: number) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  if (!r || r.seconds_left === undefined) return null;
  return Math.max(0, r.seconds_left - (now - receivedAt) / 1000);
}

export default function ReferralPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const [r, setR] = useState<Referral | null>(null);
  const [receivedAt, setReceivedAt] = useState(Date.now());
  const [err, setErr] = useState<ApiError | null>(null);
  const [offline, setOffline] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [nextConfirmed, setNextConfirmed] = useState(false);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const [uncertain, setUncertain] = useState(false);
  const [searchRequired, setSearchRequired] = useState(false);
  const latest = useRef<Referral | null>(null);

  useEffect(() => {
    const disconnected = () => setOffline(true);
    if (!navigator.onLine) disconnected();
    window.addEventListener("offline", disconnected);
    return () => window.removeEventListener("offline", disconnected);
  }, []);

  const apply = (x: Referral) => {
    if (latest.current?.id === x.id && (latest.current.version > x.version ||
      (latest.current.version === x.version && latest.current.server_time > x.server_time))) return;
    latest.current = x;
    setR(x);
    setReceivedAt(Date.now());
    setOffline(false);
  };

  const load = usePolling(async (signal) => {
    try {
      const x = await api.referral(id, signal);
      if (!signal.aborted) {
        apply(x);
        setErr(null);
        setUncertain(false);
      }
      return x.state === "REQUESTED" || x.state === "HELD" ? POLL_MS : 60000;
    } catch (e) {
      if (!signal.aborted) {
        if (e instanceof ApiError && e.status !== 0 && e.status < 500 && e.status !== 429) setErr(e);
        else setOffline(true);
      }
      throw e;
    }
  }, true, id);

  const left = useCountdown(r, receivedAt);
  // When the clock runs out, ask the server: it expires the referral on read.
  const expiredLocally = left !== null && left <= 0;
  useEffect(() => {
    if (expiredLocally) load();
  }, [expiredLocally, load]);

  const act = async (action: "cancel" | "fallback" | "extend") => {
    if (busy || uncertain) return;
    setBusy(action);
    setActionErr(null);
    try {
      apply(await api.act(id, action, action === "fallback" && next
        ? confirmBody({ code: next.code, suitability: !!next.needs_confirmation && nextConfirmed,
                        capacity: next.needs_capacity_confirmation !== false && nextConfirmed })
        : {}));
      if (action === "fallback") setNextConfirmed(false);
    } catch (e) {
      setActionErr(e instanceof ApiError ? e.message : "Couldn't reach the server. Try again.");
      if (e instanceof ApiError && e.code === "options_stale") setSearchRequired(true);
      if (!(e instanceof ApiError) || e.status === 0 || e.status >= 500) setUncertain(true);
      load();
    } finally {
      setBusy(null);
    }
  };

  if (err) {
    return err.status === 404 ? (
      <ErrorState title="Referral not found" message="It may belong to another demo workspace, or it was cleaned up after 3 days." />
    ) : (
      <ErrorState message={err.message} onRetry={() => { setErr(null); load(); }} />
    );
  }
  if (!r) return <Loading label="Loading referral…" />;

  const cur = r.current;
  const next = r.options[r.attempt + 1];
  const nextNeeds = !!next && (!!next.needs_confirmation || next.needs_capacity_confirmation !== false);
  const canFallback = ["DECLINED", "EXPIRED", "CANCELLED"].includes(r.state) && !!next && !searchRequired;
  const searchAgain = () => {
    const people = r.intake.people.map(({ category, wheelchair, deaddiction, unwell }) => ({
      category, needs: { wheelchair, deaddiction, unwell },
    }));
    sessionStorage.setItem(DRAFT, JSON.stringify({ people, pickup: r.intake.pickup, after_referral: r.id }));
    nav("/new", { state: { afterReferral: r.id } });
  };
  const total = r.state === "HELD" && r.held_at ? r.expires_at - r.held_at : REPLY_S;

  return (
    <div className="l-ref">
      <section className="list" aria-labelledby="ref-h">
        <div>
          <p className="small muted">Referral {r.id.slice(4, 10)} · option {r.attempt + 1} of {r.options.length}</p>
          <h1 id="ref-h" className="t">{shortName(cur.name)}</h1>
          <SimTag>Simulated referral</SimTag>
          <p className="sub">
            {r.places === 1 ? "1 person" : `${r.places} people`}: {r.intake.people.map((p) => categoryName[p.category]).join(", ")}
            {cur.eta_s !== null && <> · about {minutes(cur.eta_s)} away</>}
            {cur.approx_location && <> · location approximate</>}
          </p>
        </div>

        {offline && <p className="warnbox" role="status"><Icon name="warn" />Can't reach the server. Retrying; the timer below keeps running on the last known deadline.</p>}

        <StatusCard r={r} left={left} total={total} />

        {r.state === "HELD" && r.arrival_after_hold && (
          <div className="warnbox" role="alert">
            <Icon name="clock" />
            <div>
              <b>They won't arrive before the hold ends.</b> The trip takes about {minutes(cur.eta_s ?? 0)}; the place is held for {countdown(left ?? 0)} more.
              {!r.extension && (
                <div style={{ marginTop: 8 }}>
                  <button className="btn btn-primary btn-sm" disabled={!!busy || uncertain} onClick={() => act("extend")}>{busy === "extend" ? "Asking…" : "Ask for 15 more minutes"}</button>
                </div>
              )}
              {r.extension === "requested" && <p style={{ marginTop: 6 }}>Extension requested. Waiting for demo response.</p>}
            </div>
          </div>
        )}
        {r.state === "HELD" && !r.arrival_after_hold && !r.extension && (
          <button className="btn btn-quiet" disabled={!!busy || uncertain} onClick={() => act("extend")}>{busy === "extend" ? "Asking…" : "Running late? Ask for 15 more minutes"}</button>
        )}
        {r.state === "HELD" && r.extension === "requested" && !r.arrival_after_hold && <p className="infobox">Extension requested. Waiting for demo response.</p>}

        {actionErr && <p className="errbox" role="alert">{actionErr}</p>}

        <div className="row">
          {(r.state === "REQUESTED" || r.state === "HELD") && (
            <button className="btn btn-danger" disabled={!!busy || uncertain} onClick={() => confirm("Cancel this referral? A held place will be released.") && act("cancel")}>
              {busy === "cancel" ? "Cancelling…" : "Cancel referral"}
            </button>
          )}
          {canFallback && nextNeeds && (
            <div className="warnbox confirmbox" style={{ flexBasis: "100%" }}>
              <Icon name="warn" />
              <div>
                <b>Check with {shortName(next.name)} first.</b> Not shown by the records:
                <ul>
                  {next.needs_capacity_confirmation !== false && <li>Space for this group tonight</li>}
                  {(next.to_confirm ?? []).map((t) => <li key={t}>{t}</li>)}
                </ul>
                <label className="check">
                  <input type="checkbox" checked={nextConfirmed} onChange={(e) => setNextConfirmed(e.target.checked)} />
                  <span>Simulated confirmation: record that {shortName(next.name)} confirmed these points. In this demo no shelter is contacted.</span>
                </label>
              </div>
            </div>
          )}
          {canFallback && (
            <button className="btn btn-primary" disabled={!!busy || uncertain || (nextNeeds && !nextConfirmed)} onClick={() => act("fallback")}>
              {busy === "fallback" ? "Requesting…" : `Try option ${r.attempt + 2}: ${shortName(next.name)}`}
            </button>
          )}
          {["DECLINED", "EXPIRED", "CANCELLED"].includes(r.state) && (!next || searchRequired) && (
            <>
              <p className="small muted" style={{ flexBasis: "100%" }}>{searchRequired ? "These options are out of date." : "No more options from this search."}</p>
              <button className="btn btn-primary" onClick={searchAgain}>Search again</button>
            </>
          )}
          {(r.state === "REQUESTED" || r.state === "HELD") && (
            <Link className="btn btn-quiet" to="/caretaker">Open shelter view <SimTag /></Link>
          )}
        </div>

        <section className="card pad" aria-labelledby="j-h">
          <h2 id="j-h" className="sec">What happened</h2>
          <Journey r={r} />
          <p className="small muted" style={{ marginTop: 6 }}>Every step is stored as an audit event. Shelter actions marked <SimTag /> came from the simulated shelter view.</p>
        </section>

      </section>

      <MapView
        numbered={cur.lat !== null && cur.lng !== null ? [{ id: cur.code, lat: cur.lat, lng: cur.lng, n: r.attempt + 1, pick: true, label: cur.name }] : []}
        pickup={r.intake.pickup}
        label="Map of the pickup point and the shelter"
      />
    </div>
  );
}

function StatusCard({ r, left, total }: { r: Referral; left: number | null; total: number }) {
  const s = r.state;
  if (s === "REQUESTED" || s === "HELD") {
    const l = left ?? 0;
    return (
      <div className="card hold" role="timer" aria-live="off" aria-label={`${s === "HELD" ? "Hold ends in" : "Reply due in"} ${Math.ceil(l / 60)} minutes`}>
        <Ring left={l} total={total} />
        <div>
          <span className={`pill ${s}`}>{s === "HELD" ? "Place held" : "Waiting for demo response"}</span>
          <b style={{ marginTop: 6 }}>{countdown(l)}</b>
          <span>
            {s === "HELD"
              ? `Held until ${clock(r.expires_at)}${r.extension === "granted" ? " (extended)" : ""}. Simulated hold.`
              : `The shelter has until ${clock(r.expires_at)} to reply, then the request lapses.`}
          </span>
        </div>
      </div>
    );
  }
  const copy: Record<string, [string, string]> = {
    ARRIVED: ["Arrived", "The demo caretaker recorded arrival. This simulated referral is closed."],
    DECLINED: ["Declined", "The simulated caretaker declined the request."],
    EXPIRED: ["Expired", "Time ran out before anyone confirmed. Any held places were released."],
    CANCELLED: ["Cancelled", "You cancelled this referral. Any held places were released."],
  };
  const [label, text] = copy[s];
  return (
    <div className="card hold rise" role="status">
      <Icon name={s === "ARRIVED" ? "check" : "x"} size={28} color={s === "ARRIVED" ? "var(--ok)" : "var(--over)"} />
      <div>
        <span className={`pill ${s}`}>{label}</span>
        <p style={{ marginTop: 6 }}>{text}</p>
      </div>
    </div>
  );
}

function describe(e: RefEvent): string {
  const d = e.detail as Record<string, string | number>;
  switch (e.type) {
    case "requested":
      return `Requested a place (reply by ${clock(Number(d.reply_by))})`;
    case "fallback":
      return `Moved to the next option, ${d.shelter} (reply by ${clock(Number(d.reply_by))})`;
    case "held":
      return `Shelter held ${d.places} place${d.places === 1 ? "" : "s"} until ${clock(Number(d.until))}`;
    case "declined":
      return `Shelter declined: ${d.reason}`;
    case "extension_requested":
      return "Asked for 15 more minutes";
    case "extension_granted":
      return `Shelter extended the hold to ${clock(Number(d.until))}`;
    case "arrived":
      return "Shelter marked the group as arrived";
    case "cancelled":
      return "Referral cancelled";
    case "expired":
      return d.was === "held" ? "Hold ran out; places released" : "No reply in time";
    default:
      return e.type;
  }
}

function Journey({ r }: { r: Referral }) {
  const ev = [...(r.events ?? [])].sort((a, b) => a.at - b.at);
  const bad = new Set(["declined", "expired", "cancelled"]);
  const nextStep = r.state === "REQUESTED" ? "Shelter confirms and holds a place" : r.state === "HELD" ? "Group arrives at the shelter" : null;
  return (
    <ol className="journey">
      {ev.map((e, i) => (
        <li key={i} className={bad.has(e.type) ? "x" : i === ev.length - 1 && nextStep ? "now" : "ok"}>
          <span>{describe(e)} {e.simulated && <SimTag />}</span>
          <time dateTime={new Date(e.at * 1000).toISOString()}>{clock(e.at)} · {e.actor === "caretaker" ? "shelter" : e.actor}</time>
        </li>
      ))}
      {nextStep && <li className="next">{nextStep}</li>}
    </ol>
  );
}
