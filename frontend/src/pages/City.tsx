import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useCity } from "../App";
import { api } from "../api";
import MapView from "../components/Map";
import type { Dot } from "../components/MapView";
import { ErrorState, Icon, Loading } from "../components/ui";
import { ago, dateTime, dayName, pct, shortName, typeName } from "../format";
import type { CityShelter, ShelterDetail } from "../types";

const status = { a: "Reported within capacity", x: "Over capacity", u: "Count needs context", b: "Earlier count only", c: "No count in the window" };
function kind(s: CityShelter, latest: string): Dot["kind"] {
  if (s.last_night_count !== null) {
    const filed = s.last_night_reported_at ?? (s.last_night_reported_at === undefined && s.last.night === latest ? s.last.reported_at : null);
    if (!filed || !s.capacity || s.capacity < 0) return "u";
    return s.last_night_count > s.capacity ? "x" : "a";
  }
  return s.observed_nights || s.last.count !== null ? "b" : "c";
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
    (filter === "all" || filter === kind(s, city!.last_night) || (filter === "unlocated" && (s.lat === null || s.lng === null)))), [city, q, filter]);
  const dots = useMemo<Dot[]>(() => matches.filter(s => s.lat !== null && s.lng !== null).map(s =>
    ({ id: s.code, lat: s.lat!, lng: s.lng!, kind: kind(s, city!.last_night), label: s.name })), [city, matches]);

  if (error && !city) return <ErrorState title="Can't load the DUSIB report" message={error} onRetry={reload} />;
  if (!city) return <Loading label="Loading the latest DUSIB report…" />;
  const s = city.summary;
  const comparable = city.shelters.filter(row => row.capacity && row.capacity > 0 && row.last_night_count !== null);
  const comparableOccupied = s.comparable_occupied ?? comparable.reduce((sum, row) => sum + row.last_night_count!, 0);
  const occupancy = pct(comparableOccupied, s.reporting_capacity);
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
    const classification = kind(m, city!.last_night);
    return <button key={m.code} className="shelter-row" data-shelter-code={m.code} onClick={() => open(m.code)}>
      <span><strong>{shortName(m.name)}</strong><span className="small muted">Code {m.code} · {typeName[m.type]}{m.lat === null || m.lng === null ? " · No map location" : ""}</span>
        <span className={`ev ${classification}`}><i />{status[classification]}</span></span>
      <span className="evidence-value">{m.last_night_count !== null ? (m.capacity && m.capacity > 0 ? `${m.last_night_count}/${m.capacity}` : m.last_night_count) : "—"}<span className="small muted">{m.last_night_count !== null ? dayName(city!.last_night) : "No count"}</span></span>
    </button>;
  }

  return <div className={`city-wrap ${sel ? "shelter-open" : ""}`}>
    <header className="city-head">
      <div><h1 className="t">Tonight in Delhi</h1><p className="sub">Shelter reporting for the night of {dayName(city.last_night)}. Confirm space with the shelter before travelling.</p></div>
      <div className="row city-actions">
        <Link to="/insights" className="btn btn-quiet">Shelter intelligence</Link>
        <Link to="/new" className="btn btn-primary"><Icon name="plus" />Start a referral</Link>
      </div>
    </header>
    {error && <p className="errbox" role="status">Refresh failed. Showing the previously loaded historical report. <button type="button" className="link" onClick={reload}>Retry</button></p>}
    <div className="city-metrics">
      <Metric label="Historical occupancy" value={s.reporting_capacity ? `${occupancy}%` : "Unknown"} proportion={occupancy} text={`${comparableOccupied.toLocaleString("en-IN")} occupants across ${s.reporting_capacity.toLocaleString("en-IN")} listed places at ${s.comparable_reporting ?? comparable.length} shelters with counts and positive capacity`} />
      <Metric label="Shelter reporting" value={s.shelters ? `${reportCoverage}%` : "Unknown"} proportion={reportCoverage} text={`${s.reporting} of ${s.shelters} shelters have counts · ${s.occupied.toLocaleString("en-IN")} occupants reported`} />
      <Metric label="Capacity coverage" value={s.capacity ? `${capacityCoverage}%` : "Unknown"} proportion={capacityCoverage} text={`${s.reporting_capacity.toLocaleString("en-IN")} of ${s.capacity.toLocaleString("en-IN")} known listed places represented`} />
    </div>
    {(s.occupied > comparableOccupied || !!s.uncertain_reporting) && <p className="small muted">
      {s.occupied > comparableOccupied && `${(s.occupied - comparableOccupied).toLocaleString("en-IN")} reported occupants have no usable listed capacity for comparison. `}
      {!!s.uncertain_reporting && `${s.uncertain_reporting} shelter counts have an unverified filing time.`}
    </p>}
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
        <div className="li"><strong className="big" style={{color:"var(--over)"}}>{s.comparable_occupied === undefined ? comparable.filter(m => m.last_night_count! > m.capacity!).length : s.over_capacity_last_night}</strong><span>shelters with counts over listed capacity</span></div>
        <div className="li"><strong className="big">{s.silent_all_week}</strong><span>shelters with no count in seven nights</span></div>
        <p>Missing reports represent unknown occupancy.</p>
      </section>
      <section className="card stat"><h2 className="sec">Occupancy by shelter type</h2>
        {s.by_type.map(t => {
          const occupants = t.comparable_occupied ?? comparable.filter(m => m.type === t.type).reduce((sum, m) => sum + m.last_night_count!, 0);
          const value = pct(occupants, t.reporting_capacity);
          return <div className="trow" key={t.type}><span>{typeName[t.type]}</span><span className="track" aria-hidden="true"><span style={{width:`${Math.min(100,value)}%`}} /></span><b>{t.reporting_capacity ? `${value}%` : "Unknown"}</b></div>;
        })}
        <p>Shelters with numerical counts and positive listed capacity.</p>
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

export function ShelterPanel({ code, onClose, snapshotId }: { code: string; onClose: () => void; snapshotId?: string }) {
  const [d, setD] = useState<ShelterDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    setD(null); setErr(null);
    title.current?.focus({preventScroll:true});
    title.current?.scrollIntoView({block:"nearest"});
    api.shelter(code, controller.signal).then(
      x => !controller.signal.aborted && setD(x),
      (e: Error) => !controller.signal.aborted && setErr(e.message),
    );
    return () => controller.abort();
  }, [code]);
  const capacity = Math.max(0, d?.shelter.capacity ?? 0);
  const max = Math.max(1, capacity, ...(d?.shelter.nights.map(n => n.count ?? 0) ?? []));
  const latest = d?.shelter.nights.filter(n => n.count !== null).at(-1);
  return <section className="shelter-detail" aria-labelledby="sh-h" onKeyDown={e => {if (e.key === "Escape") onClose();}}>
    <div className="row" style={{justifyContent:"space-between"}}><span className="small muted">Shelter {code}</span><button className="btn btn-quiet btn-sm" onClick={onClose}><Icon name="x" /> Close</button></div>
    <h2 id="sh-h" ref={title} tabIndex={-1}>{d ? shortName(d.shelter.name) : `Shelter ${code}`}</h2>
    {err && <p className="errbox">{err}</p>}
    {!d && !err && <Loading label="Loading shelter details…" />}
    {d && <>
      {snapshotId && d.snapshot_id !== snapshotId && <p className="infobox" role="status">The shelter detail comes from a newer or different snapshot. Refresh intelligence to compare the same publication.</p>}
      <p className="sub">{typeName[d.shelter.type]} · {capacity ? `${capacity} listed places` : d.shelter.capacity === 0 ? "Listed capacity is zero" : "Listed capacity unknown"} · Code {code}</p>
      <p>{latest ? `${latest.count} occupants recorded on ${dayName(latest.night)}${capacity ? ` against ${capacity} listed places` : ""}.` : "No count in this observation window. Occupancy is unknown."}</p>
      {latest && <p className="small muted">{latest.reported_at ? `Filed ${dateTime(latest.reported_at)}` : "Filing time unverified."}</p>}
      <h3 className="sec" style={{marginTop:20}}>Shelter reporting history</h3>
      <div className="chart" aria-hidden="true">
        {capacity > 0 && <div className="capacity-line" style={{bottom:`${capacity / max * 100}%`}} />}
        {d.shelter.nights.map(n => <div className="bar" key={n.night}>{n.count === null ? <i className="na" /> : <i className={!n.reported_at ? "uncertain" : capacity > 0 && n.count > capacity ? "hot" : ""} style={{height:`max(3px, ${n.count/max*100}%)`}}><span>{n.count}{!n.reported_at && "*"}</span></i>}</div>)}
      </div>
      <div className="row small muted" style={{justifyContent:"space-between"}}>{d.shelter.nights.map(n => <span key={n.night}>{dayName(n.night).split(" ")[0]}</span>)}</div>
      <p className="small muted">{capacity > 0 && `The dashed line marks ${capacity} listed places. `}Hatched bars indicate missing counts. {d.shelter.nights.some(n => n.count !== null && !n.reported_at) && "* Filing time unverified."}</p>
      <details style={{marginTop:12}}><summary className="link">View report data</summary><table className="detail-table"><caption className="sr-only">Shelter counts and filing times</caption><thead><tr><th>Night</th><th>Count</th><th>Filed</th></tr></thead><tbody>{d.shelter.nights.map(n => <tr key={n.night}><td>{dayName(n.night)}</td><td>{n.count ?? "No report"}</td><td>{n.reported_at ? dateTime(n.reported_at) : n.count === null ? "—" : "Unverified"}</td></tr>)}</tbody></table></details>
      <h3 className="sec" style={{marginTop:20}}>Location and suitability</h3>
      <p className="small">{d.shelter.lat === null ? "No usable coordinates on file." : d.shelter.coord_source === "geocoded" ? "Approximate address-derived map location." : "Coordinates supplied in the shelter record."}</p>
      <p className="small muted">DUSIB listing labels: {Object.entries(d.shelter.labels ?? {}).filter(([,v])=>v).map(([k])=>k.replaceAll("_"," ")).join(", ") || "None recorded"}. Suitability and step-free access require confirmation where unknown.</p>
      <Link to="/new" className="btn btn-primary full" style={{marginTop:18}}>Start a referral</Link>
    </>}
  </section>;
}
