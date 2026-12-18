import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError, newIdemKey, type Confirm } from "../api";
import MapView from "../components/Map";
import type { Numbered } from "../components/MapView";
import { Empty, Evidence, Fact, Icon } from "../components/ui";
import { categoryName, dateTime, dayName, km, minutes, shortName, typeName } from "../format";
import type { Decision, IntakeIn, Option } from "../types";
import { DECISION, DRAFT } from "./Intake";

const USUAL_HOLD_S = 30 * 60;
const PENDING = "wh.pendingReferral";
type Pending = { decisionId: string; choice: number; conf: Confirm; key: string };

function load<T>(key: string): T | null {
  try {
    const v = sessionStorage.getItem(key);
    return v ? (JSON.parse(v) as T) : null;
  } catch {
    return null;
  }
}

export default function OptionsPage() {
  const nav = useNavigate();
  const [d, setD] = useState(() => load<Decision>(DECISION));
  const intake = useMemo(() => load<IntakeIn>(DRAFT), []);
  const [pending, setPending] = useState(() => {
    const p = load<Pending>(PENDING);
    return p?.decisionId === d?.decision_id ? p : null;
  });
  const [pick, setPick] = useState(pending?.choice ?? 0);
  const [confirmed, setConfirmed] = useState(!!pending);
  const [stale, setStale] = useState(false);

  // Mark the search stale when its 15 minutes run out. The window is measured on this browser's clock from
  // when the decision arrived, so a phone clock that is off can't make a fresh search look expired.
  // The server stays the authority: an expired decision_id is refused with decision_expired.
  useEffect(() => {
    if (!d?.received_at) return;
    const windowMs = (d.decision_expires_at - Date.parse(d.decision_time) / 1000) * 1000;
    const left = d.received_at + (Number.isFinite(windowMs) ? windowMs : 15 * 60 * 1000) - Date.now();
    if (left <= 0) {
      setStale(true);
      return;
    }
    const t = window.setTimeout(() => setStale(true), left);
    return () => window.clearTimeout(t);
  }, [d]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const submitting = useRef(false);
  const cards = useRef<Record<string, HTMLElement | null>>({});

  if (!d || !intake) {
    return (
      <div className="l-page">
        <Empty title="No search yet" action={<Link className="btn btn-primary" to="/new">Start a referral</Link>}>
          Describe the group and pickup point first.
        </Empty>
      </div>
    );
  }

  const opts = d.options;
  const chosen: Option | undefined = opts[pick];
  const numbered: Numbered[] = opts.map((o, i) => ({ id: o.code, lat: o.lat, lng: o.lng, n: o.rank, pick: i === pick, label: o.name }));

  const needsSuit = chosen?.suitability.verdict === "unknown";
  const needsRoom = !!chosen && chosen.needs_capacity_confirmation !== false;
  const needsConfirm = needsSuit || needsRoom;
  const expired = stale || !d.decision_id;

  const searchAgain = async () => {
    setBusy(true);
    setErr(null);
    try {
      const fresh = await api.options(intake);
      const stamped = { ...fresh, received_at: Date.now() };
      sessionStorage.setItem(DECISION, JSON.stringify(stamped));
      setD(stamped);
      setPick(0);
      setConfirmed(false);
      setStale(false);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Couldn't search again. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const request = async () => {
    if (!chosen || submitting.current) return;
    if (expired && !pending) return searchAgain();
    if (!pending && needsConfirm && !confirmed) {
      setErr("Tick the box to record what the shelter confirmed (simulated in this demo).");
      const box = document.getElementById("confirm-group");
      box?.scrollIntoView({ behavior: "smooth", block: "center" });
      box?.focus({ preventScroll: true });
      return;
    }
    submitting.current = true;
    setBusy(true);
    setErr(null);
    try {
      const operation = pending ?? { decisionId: d.decision_id, choice: pick,
        conf: { code: chosen.code, suitability: needsSuit && confirmed, capacity: needsRoom && confirmed }, key: newIdemKey() };
      sessionStorage.setItem(PENDING, JSON.stringify(operation));
      setPending(operation);
      const r = await api.createReferral(operation.decisionId, operation.choice, operation.conf, operation.key);
      sessionStorage.removeItem(PENDING);
      sessionStorage.removeItem(DECISION);
      sessionStorage.setItem(DRAFT, JSON.stringify({ ...intake, after_referral: undefined }));
      nav(`/referrals/${r.id}`);
    } catch (e) {
      if (e instanceof ApiError && (e.code === "decision_expired" || e.code === "decision_unknown")) setStale(true);
      setErr(e instanceof ApiError ? e.message : "Couldn't send the request. Try again.");
      if (!(e instanceof ApiError) || e.status >= 500 || [0, 401, 429].includes(e.status)) return;
      sessionStorage.removeItem(PENDING);
      setPending(null);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  };

  const select = (i: number) => {
    if (pending || submitting.current) return;
    if (i !== pick) setConfirmed(false);
    setPick(i);
    cards.current[opts[i].code]?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  const ctaLabel = !chosen
    ? ""
    : pending
      ? "Retry the same request"
      : expired
      ? "Search again with the latest data"
      : d.outcome === "abstain"
        ? `Ask ${shortName(chosen.name)} to confirm`
        : `Request a place at #${chosen.rank}`;
  const blocked = busy;

  return (
    <div className="l-options">
      <section className="list" aria-labelledby="opt-h">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h1 id="opt-h" className="t">Where to take them</h1>
          {!pending && <Link to="/new" state={{ afterReferral: intake.after_referral }} className="btn btn-quiet btn-sm">Edit details</Link>}
        </div>
        <p className="sub">
          {d.intake.group_size === 1 ? "1 person" : `${d.intake.group_size} people`}:{" "}
          {d.intake.people.map((p) => categoryName[p.category]).join(", ")}. Counts from the night of{" "}
          {d.latest_night ? dayName(d.latest_night) : "—"}; worked out {dateTime(d.decision_time)}.
        </p>

        <Verdict d={d} />

        {d.notes.length > 0 && (
          <div className="infobox" style={{ marginBottom: 14, display: "grid", gap: 4 }}>
            {d.notes.map((n) => (
              <span key={n} className="row" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}><Icon name="info" />{n}</span>
            ))}
          </div>
        )}

        {opts.length === 0 ? (
          <Empty title="No shelter within reach suits this group" action={<Link className="btn btn-quiet" to="/new" state={{ afterReferral: intake.after_referral }}>Change the details</Link>}>
            Nothing within 12 km fits everyone together. Try splitting the group, or call DUSIB's control room.
          </Empty>
        ) : (
          <>
            {d.outcome === "abstain" && <h2 className="sec">Shelters worth a call to check</h2>}
            <div
              role="radiogroup"
              aria-label="Shelter options"
              onKeyDown={(ev) => {
                const step = ev.key === "ArrowDown" || ev.key === "ArrowRight" ? 1 : ev.key === "ArrowUp" || ev.key === "ArrowLeft" ? -1 : 0;
                if (!step) return;
                ev.preventDefault();
                const i = (pick + step + opts.length) % opts.length;
                select(i);
                cards.current[opts[i].code]?.focus();
              }}
            >
              {opts.map((o, i) => (
                <OptionCard key={o.code} o={o} picked={i === pick} onPick={() => select(i)} cardRef={(el) => (cards.current[o.code] = el)} groupSize={d.intake.group_size} />
              ))}
            </div>
          </>
        )}

        <SetAside d={d} />
        <p className="small muted" style={{ marginTop: 12 }}>
          Travel times: {d.routing === "road" ? "road routes from Amazon Location" : d.routing === "mixed" ? "road routes where available, otherwise straight-line estimates" : "straight-line estimates (road routing unavailable)"}.
        </p>

        {chosen && expired && !pending && (
          <p className="warnbox" style={{ marginTop: 12 }}>
            <Icon name="warn" />
            This search is more than 15 minutes old. Search again so the request uses the latest report and travel times.
          </p>
        )}
        {pending && <p className="warnbox" role="status">The previous request may have reached the server. Retry the same request to recover its result.</p>}
        {chosen && needsConfirm && !expired && (
          <div className="warnbox confirmbox" style={{ marginTop: 12 }}>
            <Icon name="warn" />
            <div>
              <b>Check with {shortName(chosen.name)} before requesting.</b> Not shown by the records:
              <ul>
                {needsRoom && <li>Space for {d.intake.group_size} tonight: last night's report doesn't show it.</li>}
                {chosen.suitability.checks.filter((c) => c.verdict === "unknown").map((c) => (
                  <li key={c.subject}>{c.reason}</li>
                ))}
              </ul>
              <label className="check">
                <input id="confirm-group" type="checkbox" checked={confirmed} disabled={!!pending || busy} onChange={(e) => { setConfirmed(e.target.checked); if (e.target.checked) setErr(null); }} />
                <span>Simulated confirmation: record that {shortName(chosen.name)} confirmed the points above for this group ({d.intake.group_size} {d.intake.group_size === 1 ? "person" : "people"}). In this demo no shelter is contacted.</span>
              </label>
            </div>
          </div>
        )}
        {err && <p className="errbox" role="alert" style={{ marginTop: 12 }}>{err}</p>}
        {chosen && (
          <div className="desk-only" style={{ marginTop: 14 }}>
            <button className="btn btn-primary full" disabled={blocked} onClick={request}>{busy ? "Sending request…" : ctaLabel}</button>
            <p className="small muted" style={{ marginTop: 6 }}>The shelter gets 3 minutes to reply. If it can't take them, you can move to the next option.</p>
          </div>
        )}
      </section>

      <MapView numbered={numbered} pickup={d.intake.pickup} onNumbered={(code) => select(opts.findIndex((o) => o.code === code))} label="Map of the options and pickup point" />

      {chosen && (
        <div className="cta-bar">
          <button className="btn btn-primary" disabled={blocked} onClick={request}>{busy ? "Sending…" : ctaLabel}</button>
        </div>
      )}
    </div>
  );
}

function Verdict({ d }: { d: Decision }) {
  const top = d.options[0];
  if (d.outcome === "abstain") {
    return (
      <div className="verdict abst" role="status">
        <Icon name="info" color="var(--unk)" size={18} />
        <div>
          <b>We can't recommend a shelter for this group.</b> No suitable shelter near the pickup point reported room for them on the latest night.
          {d.options.length > 0 ? "These shelters are worth a phone call, but the data can't say whether they have space." : "Call DUSIB's control room for help finding a place."}
        </div>
      </div>
    );
  }
  if (d.outcome === "confirm_first") {
    return (
      <div className="verdict confirm" role="status">
        <Icon name="ask" color="var(--amber-deep)" size={18} />
        <div>
          <b>Call #1 first, and confirm it suits this group.</b> It reported room last night, but its listing doesn't say whether it takes{" "}
          {top?.suitability.checks.filter((c) => c.verdict === "unknown").map((c) => c.subject.toLowerCase()).join(" and ") || "everyone in this group"}.
        </div>
      </div>
    );
  }
  return (
    <div className="verdict" role="status">
      <Icon name="check" color="var(--ok)" size={18} />
      <div>
        <b>Start with #1.</b> It suits this group and reported room for them last night. Call to confirm: counts describe last night, not tonight.
      </div>
    </div>
  );
}

function OptionCard({ o, picked, onPick, cardRef, groupSize }: { o: Option; picked: boolean; onPick: () => void; cardRef: (el: HTMLElement | null) => void; groupSize: number }) {
  const e = o.evidence;
  const occ = e.last_count !== null ? Math.min(100, (e.last_count / Math.max(1, o.capacity)) * 100) : 0;
  const longTrip = o.travel.seconds > USUAL_HOLD_S;
  return (
    <article
      ref={cardRef}
      className={`card opt ${picked ? "pick" : ""}`}
      role="radio"
      aria-checked={picked}
      tabIndex={picked ? 0 : -1}
      onClick={onPick}
      onKeyDown={(ev) => {
        if (ev.key === " " || ev.key === "Enter") {
          ev.preventDefault();
          onPick();
        }
      }}
    >
      <span className="rank" aria-hidden="true">{o.rank}</span>
      <div className="eta">
        {minutes(o.travel.seconds)}
        <small>{km(o.travel.meters)}{o.travel.source === "estimate" || o.approx_location ? " · est." : ""}</small>
      </div>
      <Evidence tier={e.tier} />
      <h3>{shortName(o.name)}</h3>
      <p className="meta">
        {typeName[o.type]} · <strong>{o.capacity}</strong> places · code {o.code}
        {o.approx_location && <> · <span title="DUSIB has no coordinates for this shelter; we looked up its address.">location approximate</span></>}
      </p>
      <div className="occ">
        {e.last_count !== null ? (
          <>
            <span className="tr" aria-hidden="true"><span className={e.last_count >= o.capacity ? "hot" : ""} style={{ width: `${occ}%` }} /></span>
            <span>
              {e.last_count} of {o.capacity} used on {dayName(e.last_night!)}
              {e.had_room === true ? `, room for ${groupSize}` : e.had_room === false ? `, not enough room for ${groupSize}` : ""}
            </span>
          </>
        ) : (
          <span>No count this week: occupancy unknown, not empty.</span>
        )}
      </div>
      <div className="facts">
        {o.suitability.checks.map((c, i) => (
          <Fact key={i} verdict={c.verdict}>
            {c.reason}
          </Fact>
        ))}
        {e.over_capacity_recently && (
          <div className="fact"><Icon name="warn" color="var(--over)" /><span>Reported more people than places on a recent night. It may fill up.</span></div>
        )}
        {longTrip && (
          <div className="fact confirm"><Icon name="clock" color="var(--amber-deep)" /><span>The trip takes longer than a usual 30-minute hold. Ask for a longer hold when you call.</span></div>
        )}
      </div>
    </article>
  );
}

function SetAside({ d }: { d: Decision }) {
  const [open, setOpen] = useState(false);
  if (d.set_aside_count === 0 && d.no_location_count === 0) return null;
  return (
    <div className="setaside" style={{ marginTop: 6 }}>
      {d.set_aside_count > 0 && (
        <>
          <button className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide" : "Show"} {d.set_aside_count} nearby shelters set aside
          </button>{" "}
          because they don't suit this group.
        </>
      )}
      {d.no_location_count > 0 && <p style={{ marginTop: d.set_aside_count ? 4 : 0 }}>{d.no_location_count} shelters have no location on file and can't be ranked by distance.</p>}
      {open && (
        <ul>
          {d.set_aside.map((s) => (
            <li key={s.code}>{shortName(s.name)}: {s.reason}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
