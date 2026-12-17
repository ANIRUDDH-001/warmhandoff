import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useCity } from "../App";
import { api } from "../api";
import MapView from "../components/Map";
import type { Dot } from "../components/MapView";
import { ErrorState, Evidence, Icon, Loading, RealTag } from "../components/ui";
import { ago, dateTime, dayName, pct, shortName, typeName } from "../format";
import type { CityShelter, ShelterDetail } from "../types";

function kind(s: CityShelter): Dot["kind"] {
  if (s.last_night_count !== null) return s.last_night_count > s.capacity ? "x" : "a";
  return s.last.count !== null ? "b" : "c";
}

export default function CityPage() {
  const { city, error, reload } = useCity();
  const [sel, setSel] = useState<string | null>(null);
  const [q, setQ] = useState("");

  const dots = useMemo<Dot[]>(
    () => (city?.shelters ?? []).filter((s) => s.lat !== null && s.lng !== null).map((s) => ({ id: s.code, lat: s.lat!, lng: s.lng!, kind: kind(s), label: s.name })),
    [city],
  );

  if (error && !city) return <ErrorState title="Can't load the DUSIB report" message={error} onRetry={reload} />;
  if (!city) return <Loading label="Loading the latest DUSIB report…" />;

  const s = city.summary;
  const occPct = pct(s.occupied, s.reporting_capacity);
  const unknownPlaces = s.capacity - s.reporting_capacity;
  const matches = q.trim().length >= 2 ? city.shelters.filter((x) => x.name.toLowerCase().includes(q.toLowerCase()) || x.code === q.trim()).slice(0, 8) : [];

  return (
    <div className="l-city">
      <div style={{ position: "relative" }}>
        <MapView dots={dots} onDot={setSel} label="Map of Delhi night shelters coloured by their latest report" fit={false} />
        <div className="legend" aria-label="Map legend">
          <span className="ev a"><i />Reported for {dayName(city.last_night)}</span>
          <span className="ev x"><i />Over capacity</span>
          <span className="ev b"><i />Earlier report only</span>
          <span className="ev c"><i />No report this week</span>
        </div>
      </div>

      <aside className="l-side" aria-label="City overview">
        <div>
          <h1 className="t">Tonight in Delhi</h1>
          <p className="sub">What DUSIB's public occupancy report says, and what it can't tell you.</p>
        </div>

        {sel && <ShelterPanel code={sel} onClose={() => setSel(null)} />}

        <section className="card stat rise" aria-labelledby="occ-h">
          <h2 id="occ-h" className="sec">Occupancy among shelters that reported</h2>
          <div className="big">{occPct}%</div>
          <p>
            {s.occupied.toLocaleString("en-IN")} people in {s.reporting_capacity.toLocaleString("en-IN")} places, counting only the{" "}
            <b>{s.reporting} shelters that reported</b> for the night of {dayName(city.last_night)}.
          </p>
          <div className="cov" role="img" aria-label={`${pct(s.reporting_capacity, s.capacity)}% of places are covered by a report; the rest are unknown`}>
            <span style={{ width: `${pct(s.reporting_capacity, s.capacity)}%`, background: "var(--navy-3)" }} />
            <span className="hatch" style={{ flex: 1 }} />
          </div>
          <p className="small">
            {s.shelters - s.reporting} shelters ({unknownPlaces.toLocaleString("en-IN")} places) did not report. Their occupancy is <b>unknown, not empty</b>.
          </p>
        </section>

        <div className="statrow">
          <div className="card stat">
            <div className="big" style={{ color: "var(--over)" }}>{s.over_capacity_last_night}</div>
            <p>shelters reported more people than places</p>
          </div>
          <div className="card stat">
            <div className="big" style={{ color: "var(--unk)" }}>{s.silent_all_week}</div>
            <p>shelters sent no night report all week</p>
          </div>
        </div>

        <section className="card stat" aria-labelledby="type-h">
          <h2 id="type-h" className="sec">By shelter type (reporting shelters only)</h2>
          {s.by_type.filter((t) => t.reporting > 0).map((t) => {
            const p = pct(t.occupied, t.reporting_capacity);
            return (
              <div className="trow" key={t.type}>
                <span>{typeName[t.type]}</span>
                <span className="track"><span className={p >= 90 ? "hot" : ""} style={{ width: `${Math.min(100, p)}%` }} /></span>
                <b>{p}%</b>
              </div>
            );
          })}
          <p className="small muted" style={{ marginTop: 8 }}>
            {s.by_type.filter((t) => t.reporting === 0).map((t) => `${typeName[t.type]}s: ${t.locations} listed, none reported.`).join(" ")}
          </p>
        </section>

        <section className="card stat" aria-labelledby="times-h">
          <h2 id="times-h" className="sec">Four different times</h2>
          <dl className="times">
            <dt>Night described</dt><dd>{dayName(city.last_night)}</dd>
            <dt>Shelters file counts</dt><dd>Next morning, shelter by shelter (shown on each one)</dd>
            <dt>DUSIB page built</dt><dd>{dateTime(city.page_generated_at)} (built on request)</dd>
            <dt>We fetched it</dt><dd>{dateTime(city.fetched_at)} · {ago(city.fetched_at)}</dd>
          </dl>
        </section>

        <section className="card stat" aria-labelledby="find-h">
          <h2 id="find-h" className="sec">Find a shelter</h2>
          <input className="textarea" style={{ minHeight: 44 }} placeholder="Name, area or code, e.g. Munirka" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search shelters" />
          {matches.map((m) => (
            <button key={m.code} className="li" style={{ width: "100%", textAlign: "left", background: "none", border: 0, borderTop: "1px solid var(--line-2)", cursor: "pointer" }} onClick={() => setSel(m.code)}>
              <span>{shortName(m.name)}</span>
              <span className="n">{m.last_night_count !== null ? `${m.last_night_count}/${m.capacity}` : "no report"}</span>
            </button>
          ))}
        </section>

        <Link to="/new" className="btn btn-primary full">Start a referral</Link>
        <p className="small muted">
          <RealTag>Real DUSIB data</RealTag> Source: <a href={city.source} target="_blank" rel="noreferrer">delhishelterboard.in</a>. Contact details are removed before anything is stored.{" "}
          <Link to="/about">How this works</Link>
        </p>
      </aside>
    </div>
  );
}

function ShelterPanel({ code, onClose }: { code: string; onClose: () => void }) {
  const [d, setD] = useState<ShelterDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setD(null);
    setErr(null);
    api.shelter(code).then((x) => live && setD(x), (e: Error) => live && setErr(e.message));
    return () => {
      live = false;
    };
  }, [code]);
  const max = d ? Math.max(d.shelter.capacity, ...d.shelter.nights.map((n) => n.count ?? 0)) : 1;
  return (
    <section className="card stat rise" aria-live="polite" aria-labelledby="sh-h">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 id="sh-h" className="sec" style={{ margin: 0 }}>Shelter {code}</h2>
        <button className="link" onClick={onClose}>Close</button>
      </div>
      {err && <p className="errbox">{err}</p>}
      {!d && !err && <div className="skel" style={{ height: 120, marginTop: 10 }} />}
      {d && (
        <>
          <h3 style={{ fontSize: 16, color: "var(--navy)", fontWeight: 600, margin: "6px 0 2px" }}>{shortName(d.shelter.name)}</h3>
          <p className="small muted">
            {typeName[d.shelter.type]} · {d.shelter.capacity} places
            {d.shelter.coord_source === "geocoded" ? " · map position approximate" : d.shelter.lat === null ? " · no location on file" : ""}
          </p>
          <div style={{ margin: "8px 0" }}>
            {d.last.count !== null ? <Evidence tier={d.last.night === d.last_night ? "A" : "B"} over={d.last.count > d.shelter.capacity} /> : <Evidence tier="C" />}
          </div>
          <p className="small">
            {d.last.count !== null ? (
              <>{d.last.count} of {d.shelter.capacity} places used on {dayName(d.last.night!)}, filed {dateTime(d.last.reported_at!)}. Last night, not tonight.</>
            ) : (
              <>No count filed this week. Unknown, not empty.</>
            )}
          </p>
          <div className="nights" role="img" aria-label="Night counts for the last seven nights">
            {d.shelter.nights.map((n) => (
              <div className="bar" key={n.night} title={n.count === null ? `${dayName(n.night)}: no report` : `${dayName(n.night)}: ${n.count} of ${d.shelter.capacity}`}>
                {n.count === null ? <i className="na" /> : <i className={n.count > d.shelter.capacity ? "hot" : ""} style={{ height: `${(n.count / max) * 100}%` }} />}
                <span>{dayName(n.night).split(" ")[0]}</span>
              </div>
            ))}
          </div>
          <p className="small muted" style={{ marginTop: 6 }}><Icon name="info" size={13} /> Hatched bars: no report that night.</p>
        </>
      )}
    </section>
  );
}
