import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useCity } from "../App";
import { api } from "../api";
import MapView from "../components/Map";
import type { Dot } from "../components/MapView";
import { ErrorState, Evidence, Icon, Loading } from "../components/ui";
import { ago, dateTime, dayName, pct, shortName, typeName } from "../format";
import type { CityShelter, ShelterDetail } from "../types";

const status = { a: "Reported within capacity", x: "Over capacity", b: "Earlier report only", c: "No report in seven nights" };
function kind(s: CityShelter): Dot["kind"] {
  if (s.last_night_count !== null) return s.last_night_count > s.capacity ? "x" : "a";
  return s.last.count !== null ? "b" : "c";
}

function Metric({ label, value, text, proportion }: { label: string; value: string; text: string; proportion: number }) {
  return <section className="city-metric">
    <h2 className="sec">{label}</h2>
    <div className="big">{value}</div>
    <div className="cov" aria-hidden="true"><span style={{ width: `${Math.min(100, proportion)}%`, background: "var(--forest-3)" }} /><span className={label === "Historical occupancy" ? "" : "hatch"} style={{ flex: 1 }} /></div>
    <p>{text}</p>
  </section>;
}

export default function CityPage() {
  const { city, error, reload } = useCity();
  const [sel, setSel] = useState<string | null>(null);
  const [coLocated, setCoLocated] = useState<string[]>([]);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("all");
  const [view, setView] = useState<"map" | "list">("map");
  const trigger = useRef<HTMLElement | null>(null);
  const matches = useMemo(() => (city?.shelters ?? []).filter(s =>
    (s.name.toLowerCase().includes(q.trim().toLowerCase()) || s.code.includes(q.trim())) &&
    (filter === "all" || filter === kind(s) || (filter === "unlocated" && (s.lat === null || s.lng === null)))), [city, q, filter]);
  const dots = useMemo<Dot[]>(() => matches.filter(s => s.lat !== null && s.lng !== null).map(s =>
    ({ id: s.code, lat: s.lat!, lng: s.lng!, kind: kind(s), label: s.name })), [matches]);

  if (error && !city) return <ErrorState title="Can't load the DUSIB report" message={error} onRetry={reload} />;
  if (!city) return <Loading label="Loading the latest DUSIB report…" />;
  const s = city.summary;
  const occupancy = pct(s.occupied, s.reporting_capacity);
  const reportCoverage = pct(s.reporting, s.shelters);
  const capacityCoverage = pct(s.reporting_capacity, s.capacity);
  const open = (code: string) => {
    trigger.current = document.activeElement as HTMLElement;
    setSel(code);
    setCoLocated([]);
  };
  const onMapDot = (code: string) => {
    const dot = dots.find(d => d.id === code);
    const nearby = dot ? dots.filter(d => d.lat === dot.lat && d.lng === dot.lng) : [];
    if (nearby.length > 1) { setCoLocated(nearby.map(d => d.id)); setSel(null); }
    else open(code);
  };
  const close = () => {
    const code = sel;
    setSel(null);
    requestAnimationFrame(() => {
      if (trigger.current?.isConnected) { trigger.current.focus(); return; }
      if (code) document.querySelector<HTMLElement>(`[data-shelter-code="${CSS.escape(code)}"]`)?.focus();
    });
  };

  function shelterRow(m: CityShelter) {
    return <button key={m.code} className="shelter-row" data-shelter-code={m.code} onClick={() => open(m.code)}>
      <span><strong>{shortName(m.name)}</strong><span className="small muted">Code {m.code} · {typeName[m.type]}{m.lat === null || m.lng === null ? " · No map location" : ""}</span>
        <span className={`ev ${kind(m)}`}><i />{status[kind(m)]}</span></span>
      <span className="evidence-value">{m.last_night_count !== null ? `${m.last_night_count}/${m.capacity}` : "—"}<span className="small muted">{m.last_night_count !== null ? dayName(city!.last_night) : "No report"}</span></span>
    </button>;
  }

  return <div className={`city-wrap ${sel ? "shelter-open" : ""}`}>
    <header className="city-head">
      <div><h1 className="t">Tonight in Delhi</h1><p className="sub">Shelter reporting for the night of {dayName(city.last_night)}. Confirm space with the shelter before travelling.</p></div>
      <Link to="/new" className="btn btn-primary"><Icon name="plus" />Start a referral</Link>
    </header>
    <div className="city-metrics">
      <Metric label="Historical occupancy" value={s.reporting_capacity ? `${occupancy}%` : "Unknown"} proportion={occupancy} text={`${s.occupied.toLocaleString("en-IN")} people across ${s.reporting_capacity.toLocaleString("en-IN")} places in reporting shelters`} />
      <Metric label="Shelter reporting" value={`${reportCoverage}%`} proportion={reportCoverage} text={`${s.reporting} of ${s.shelters} shelters reported`} />
      <Metric label="Capacity coverage" value={`${capacityCoverage}%`} proportion={capacityCoverage} text={`${(s.capacity - s.reporting_capacity).toLocaleString("en-IN")} listed places have unknown occupancy`} />
    </div>
    <div className="city-grid" style={view === "list" ? { gridTemplateColumns: "minmax(0,1fr)" } : undefined}>
      {view === "map" && <section className="city-map" aria-label="Shelter map">
        <MapView dots={dots} onDot={onMapDot} label="Map of Delhi night shelters coloured by their latest report" fit={false} />
        <div className="legend" aria-label="Map legend">{Object.entries(status).map(([key, label]) => <span key={key} className={`ev ${key}`}><i />{label}</span>)}<span className="small muted" style={{gridColumn:"1/-1"}}>Cluster rings show the share of each reporting status. Select a cluster to zoom or open co-located shelters.</span></div>
      </section>}
      <section className="city-directory" aria-label="Shelter directory">
        <div className="directory-controls">
          <div className="row" style={{ justifyContent: "space-between" }}><h2 className="sec">Find a shelter</h2><div className="seg" aria-label="View">
            <button className="chip" aria-pressed={view === "map"} onClick={() => setView("map")}>Map</button>
            <button className="chip" aria-pressed={view === "list"} onClick={() => setView("list")}>List</button>
          </div></div>
          <input className="textarea" style={{ minHeight: 44 }} placeholder="Name, area or shelter code" value={q} onChange={e => {setQ(e.target.value); setCoLocated([]);}} aria-label="Search shelters" />
          <label className="row"><span className="small">Reporting status</span><select className="textarea" style={{ minHeight: 44 }} value={filter} onChange={e => {setFilter(e.target.value); setCoLocated([]);}}>
            <option value="all">All shelters</option>{Object.entries(status).map(([key, label]) => <option key={key} value={key}>{label}</option>)}<option value="unlocated">Without map coordinates</option>
          </select></label>
          <p className="small muted" role="status">{matches.length} shelters · {s.shelters - s.with_location} without map coordinates</p>
        </div>
        {sel ? <ShelterPanel code={sel} onClose={close} /> : <div className="directory-list">
          {coLocated.length > 1 && <div className="pad"><h3 className="sec">{coLocated.length} shelters at this location</h3><button className="link" onClick={() => setCoLocated([])}>Show all results</button></div>}
          {(coLocated.length ? matches.filter(m => coLocated.includes(m.code)) : matches).map(shelterRow)}
          {!matches.length && <p className="state">No matching shelters. Try a different search or status.</p>}
        </div>}
      </section>
    </div>
    <div className="city-bottom">
      <section className="card stat"><h2 className="sec">Reporting gaps and pressure</h2>
        <div className="li"><strong className="big" style={{color:"var(--over)"}}>{s.over_capacity_last_night}</strong><span>shelters reported over capacity</span></div>
        <div className="li"><strong className="big">{s.silent_all_week}</strong><span>shelters with no count in seven nights</span></div>
        <p>Missing reports represent unknown occupancy.</p>
      </section>
      <section className="card stat"><h2 className="sec">Occupancy by shelter type</h2>
        {s.by_type.map(t => <div className="trow" key={t.type}><span>{typeName[t.type]}</span><span className="track"><span style={{width:`${Math.min(100,pct(t.occupied,t.reporting_capacity))}%`}} /></span><b>{t.reporting ? `${pct(t.occupied,t.reporting_capacity)}%` : "Unknown"}</b></div>)}
        <p>Reporting shelters only.</p>
      </section>
    </div>
    <section className="city-source small">
      <h2 className="sec">About the evidence</h2><dl className="times">
        <dt>Night described</dt><dd>{dayName(city.last_night)}</dd>
        <dt>Shelter filing</dt><dd>Varies by shelter; see individual reports.</dd>
        <dt>DUSIB page built</dt><dd>{dateTime(city.page_generated_at)}</dd>
        <dt>Fetched</dt><dd>{dateTime(city.fetched_at)} ({ago(city.fetched_at)})</dd>
      </dl><p>Source <a href={city.source} target="_blank" rel="noreferrer">DUSIB public shelter report</a> · <Link to="/about">How WarmHandoff works</Link></p>
    </section>
  </div>;
}

function ShelterPanel({ code, onClose }: { code: string; onClose: () => void }) {
  const [d, setD] = useState<ShelterDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    let live = true;
    setD(null); setErr(null);
    title.current?.focus({preventScroll:true});
    title.current?.scrollIntoView({block:"nearest"});
    api.shelter(code).then(x => live && setD(x), (e: Error) => live && setErr(e.message));
    return () => { live = false; };
  }, [code]);
  const max = d ? Math.max(1, d.shelter.capacity, ...d.shelter.nights.map(n => n.count ?? 0)) : 1;
  return <section className="shelter-detail" aria-labelledby="sh-h" onKeyDown={e => {if (e.key === "Escape") onClose();}}>
    <div className="row" style={{justifyContent:"space-between"}}><span className="small muted">Shelter {code}</span><button className="btn btn-quiet btn-sm" onClick={onClose}><Icon name="x" /> Close</button></div>
    <h2 id="sh-h" ref={title} tabIndex={-1}>{d ? shortName(d.shelter.name) : `Shelter ${code}`}</h2>
    {err && <p className="errbox">{err}</p>}
    {!d && !err && <Loading label="Loading shelter details…" />}
    {d && <>
      <p className="sub">{typeName[d.shelter.type]} · {d.shelter.capacity} listed places · Code {code}</p>
      <div style={{margin:"12px 0"}}>{d.last.count !== null ? <Evidence tier={d.last.night === d.last_night ? "A" : "B"} over={d.last.count > d.shelter.capacity} /> : <Evidence tier="C" />}</div>
      <p>{d.last.count !== null ? `${d.last.count} of ${d.shelter.capacity} places used on ${dayName(d.last.night!)}.` : "No count filed this week. Occupancy is unknown."}</p>
      {d.last.reported_at && <p className="small muted">Filed {dateTime(d.last.reported_at)}</p>}
      <h3 className="sec" style={{marginTop:20}}>Seven-night history</h3>
      <div className="chart" aria-hidden="true">
        <div className="capacity-line" style={{bottom:`${d.shelter.capacity / max * 100}%`}} />
        {d.shelter.nights.map(n => <div className="bar" key={n.night}>{n.count === null ? <i className="na" /> : <i className={n.count > d.shelter.capacity ? "hot" : ""} style={{height:`${n.count/max*100}%`}}><span>{n.count}</span></i>}</div>)}
      </div>
      <div className="row small muted" style={{justifyContent:"space-between"}}>{d.shelter.nights.map(n => <span key={n.night}>{dayName(n.night).split(" ")[0]}</span>)}</div>
      <p className="small muted">Dashed line: listed capacity ({d.shelter.capacity}). Hatched bars: no report.</p>
      <details style={{marginTop:12}}><summary className="link">View report data</summary><table className="detail-table"><caption className="sr-only">Seven-night occupancy and filing times</caption><thead><tr><th>Night</th><th>Count</th><th>Filed</th></tr></thead><tbody>{d.shelter.nights.map(n => <tr key={n.night}><td>{dayName(n.night)}</td><td>{n.count ?? "No report"}</td><td>{n.reported_at ? dateTime(n.reported_at) : "—"}</td></tr>)}</tbody></table></details>
      <h3 className="sec" style={{marginTop:20}}>Location and suitability</h3>
      <p className="small">{d.shelter.lat === null ? "No usable coordinates on file." : d.shelter.coord_source === "geocoded" ? "Approximate address-derived map location." : "Coordinates supplied in the shelter record."}</p>
      <p className="small muted">DUSIB listing labels: {Object.entries(d.shelter.labels ?? {}).filter(([,v])=>v).map(([k])=>k.replaceAll("_"," ")).join(", ") || "None recorded"}. Suitability and step-free access require confirmation where unknown.</p>
      <Link to="/new" className="btn btn-primary full" style={{marginTop:18}}>Start a referral</Link>
    </>}
  </section>;
}
