import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { ErrorState, Icon, Loading } from "../components/ui";
import { dateTime, dayName, km, shortName, typeName } from "../format";
import type { InsightCandidate, InsightNight, InsightShelter, Insights, ObservationStatus } from "../insights";
import { ShelterPanel } from "./City";
import "./Insights.css";

const number = new Intl.NumberFormat("en-IN");
const percent = (ratio: number | null) => ratio === null ? "Unknown" : `${(ratio * 100).toFixed(1)}%`;
const pair = (part: number, whole: number) => `${number.format(part)} of ${number.format(whole)}`;
const PAGE_SIZE = 12;

const observations: Record<ObservationStatus, string> = {
  missing: "Missing count", uncertain: "Unverified filing time", no_capacity: "Unusable listed capacity",
  over: "Above capacity", at: "At capacity", within: "Below capacity",
};

const filters = {
  repeated: { label: "Repeated exceedance", matches: (r: InsightShelter) => r.exceedance_nights >= 2 },
  silent: { label: "No counts in the window", matches: (r: InsightShelter) => r.reported_nights === 0 },
  intermittent: { label: "Intermittent counts", matches: (r: InsightShelter, days: number) => r.reported_nights > 0 && r.reported_nights < days },
  latest: { label: "Missing latest count", matches: (r: InsightShelter) => r.night_counts.at(-1) === null },
  unlocated: { label: "Without map coordinates", matches: (r: InsightShelter) => !r.located },
  uncertain: { label: "Filing time unverified", matches: (r: InsightShelter) => r.timestamped_nights < r.reported_nights },
  all: { label: "All shelters", matches: () => true },
};
type Filter = keyof typeof filters;

function NightPanel({ nights }: { nights: InsightNight[] }) {
  const [pressure, setPressure] = useState(false);
  const max = pressure ? Math.max(1, ...nights.map(n => n.comparable_occupancy ?? 0)) : 1;
  return <section className="card pad insight-panel" aria-labelledby="nightly">
    <div className="insight-card-head">
      <h2 id="nightly">Night by night</h2>
      <div className="seg" role="group" aria-label="Nightly chart">
        <button className="chip" aria-pressed={!pressure} onClick={() => setPressure(false)}>Reporting</button>
        <button className="chip" aria-pressed={pressure} onClick={() => setPressure(true)}>Pressure</button>
      </div>
    </div>
    <p className="small muted">{pressure
      ? "The shelters behind each nightly percentage can change. The fixed group in the table includes the same shelters each night."
      : "Numerical counts as a share of listed shelters. Filing timestamps determine how much of that evidence can be dated."}</p>
    <ul className="insight-bars">
      {nights.map(n => {
        const ratio = pressure ? n.comparable_occupancy : n.reporting_coverage;
        return <li key={n.night}>
          <time dateTime={n.night}>{dayName(n.night)}</time>
          <span className="insight-track" aria-hidden="true"><span style={{width: `${100 * (ratio ?? 0) / max}%`}} /></span>
          <strong>{percent(ratio)}</strong>
          <small>{pressure ? `${n.over_capacity} above / ${n.comparable_reporting} comparable` : `${pair(n.reporting, n.locations)} shelters`}</small>
        </li>;
      })}
    </ul>
    <details className="insight-details">
      <summary className="link">Nightly counts, denominators and filing times</summary>
      <div className="insight-table-scroll" tabIndex={0} role="region" aria-label="Scrollable nightly evidence">
        <table className="detail-table insight-data">
          <caption className="sr-only">Nightly coverage and historical capacity comparisons</caption>
          <thead><tr><th scope="col">Night</th><th scope="col">Dated counts</th><th scope="col">All occupants</th><th scope="col">Without capacity</th><th scope="col">Known places covered</th><th scope="col">Comparable occupancy</th><th scope="col">At capacity</th><th scope="col">Fixed group</th><th scope="col">Median filing offset</th></tr></thead>
          <tbody>{nights.map(n => <tr key={n.night}>
            <th scope="row">{dayName(n.night)}</th><td>{pair(n.timestamped_reporting, n.reporting)} counts</td>
            <td>{number.format(n.occupied)}</td>
            <td>{n.occupied_without_capacity} occupants · {n.reported_zero_capacity} zero / {n.reported_unknown_capacity} unknown listings</td>
            <td>{pair(n.reporting_capacity, n.capacity)} ({percent(n.known_capacity_coverage)})</td>
            <td>{pair(n.comparable_occupied, n.reporting_capacity)} ({percent(n.comparable_occupancy)})</td>
            <td>{n.at_capacity} / {n.comparable_reporting} shelters</td>
            <td>{percent(n.cohort.occupancy)} · {n.cohort.shelters} shelters, {number.format(n.cohort.capacity)} places</td>
            <td>{n.filing_delay.median_hours === null ? "Unknown" : `${n.filing_delay.median_hours} h · ${n.filing_delay.samples} filings`}{n.filing_delay.latest_filed_at && <small>Latest {dateTime(n.filing_delay.latest_filed_at)}</small>}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className="small muted">Filing offsets use midnight starting the next local date. The statistic uses timestamped filings at or after that reference.</p>
    </details>
  </section>;
}

function Proximity({ data, open }: { data: Insights; open: (code: string) => void }) {
  const p = data.proximity;
  const [scenario, setScenario] = useState("");
  const [landmark, setLandmark] = useState("");
  const scenarioId = p.scenarios.some(x => x.id === scenario) ? scenario : p.scenarios[0]?.id;
  const landmarkId = p.landmarks.some(x => x.id === landmark) ? landmark : p.landmarks[0]?.id;
  const result = p.comparisons.find(c => c.scenario === scenarioId && c.landmark === landmarkId);
  const candidate = (title: string, place: InsightCandidate | null, empty: string) => <div className="insight-distance">
    <dt>{title}</dt>
    <dd>{place ? <>
      <strong>{km(place.straight_m)}</strong>
      <button type="button" className="link" onClick={() => open(place.code)}>{shortName(place.name)}</button>
      <small>Code {place.code} · {place.verdict === "yes" ? "Listing supports scenario" : place.verdict === "no" ? "Explicitly incompatible" : "Clarification needed"}</small>
    </> : empty}</dd>
  </div>;
  return <section className="card pad insight-panel" aria-labelledby="proximity">
    <div className="insight-card-head"><h2 id="proximity">Proximity and suitability</h2></div>
    <p>Compare a predefined outreach scenario from a curated landmark. Distances are straight-line within {km(p.radius_m)}.</p>
    <div className="insight-controls">
      <label>Outreach scenario<select className="textarea" value={scenarioId ?? ""} onChange={e => setScenario(e.target.value)}>
        {p.scenarios.map(x => <option key={x.id} value={x.id}>{x.label}</option>)}
      </select></label>
      <label>Reference landmark<select className="textarea" value={landmarkId ?? ""} onChange={e => setLandmark(e.target.value)}>
        {p.landmarks.map(x => <option key={x.id} value={x.id}>{x.label}</option>)}
      </select></label>
    </div>
    {result && <>
      <p className="small muted" role="status">{result.within_scope === 0 ? "No geolocated shelter in range." :
        `${result.within_scope} in range · ${result.verdict_counts.yes} supported by listing · ${result.verdict_counts.unknown} need clarification · ${result.verdict_counts.no} explicitly incompatible`}</p>
      {!!result.within_scope && <dl className="insight-distances">
        {candidate("Nearest geolocated", result.nearest, "None in range")}
        {candidate("Nearest not ruled out", result.nearest_not_ruled_out, "All in range explicitly incompatible")}
        {candidate("Nearest documented match", result.nearest_supported, "No supported listing in range")}
      </dl>}
      {result.documented_distance_gap_m !== null && <p className="small">{result.documented_distance_gap_m > 0
        ? `The nearest documented match is ${km(result.documented_distance_gap_m)} farther than the nearest geolocated shelter.`
        : "The nearest documented match is at the same distance as the nearest geolocated shelter."}</p>}
      {result.verdict_counts.yes + result.verdict_counts.unknown > 0 && <p className="small">{p.recent_evidence_night
        ? `Timestamped counts on ${dayName(p.recent_evidence_night)}. ${result.verdict_counts.yes ? `${pair(result.recent_supported, result.verdict_counts.yes)} documented matches. ` : ""}${result.verdict_counts.unknown ? `${pair(result.recent_unknown, result.verdict_counts.unknown)} shelters needing clarification.` : ""}`
        : "This snapshot has no recent timestamped evidence."}</p>}
      {!!result.clarification.length && <details className="insight-details">
        <summary className="link">Nearest shelters to clarify</summary>
        <ul className="insight-clarify">{result.clarification.map(place => <li key={place.code}>
          <button type="button" className="link" onClick={() => open(place.code)}>{shortName(place.name)}</button>
          <span className="small muted"> · Code {place.code} · {km(place.straight_m)} straight-line · {place.last_report.night ? `last dated count ${dayName(place.last_report.night)}` : "no dated count"}</span>
          {place.notes.map(note => <p className="small" key={note}>{note}</p>)}
        </li>)}</ul>
      </details>}
    </>}
    <p className="small muted">Listings describe documented suitability. Confirm admission requirements and space with the shelter.</p>
  </section>;
}

export default function InsightsPage() {
  const [data, setData] = useState<Insights | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(true);
  const [revision, setRevision] = useState(0);
  const [type, setType] = useState("all");
  const [filter, setFilter] = useState<Filter>("repeated");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [selected, setSelected] = useState<string | null>(null);
  const trigger = useRef<HTMLElement | null>(null);
  const listTitle = useRef<HTMLHeadingElement>(null);
  const newRow = useRef<HTMLButtonElement>(null);
  const retry = () => setRevision(x => x + 1);
  useEffect(() => {
    const controller = new AbortController();
    setPending(true);
    api.insights(controller.signal).then(value => {
      if (controller.signal.aborted) return;
      if (value?.schema_version !== 1) throw new Error("Shelter intelligence is unavailable on this API.");
      setData(value);
      setError("");
    }).catch(e => {
      if (controller.signal.aborted) return;
      setError(e instanceof ApiError && e.status === 404 ? "This API does not serve shelter intelligence yet." : e.message);
    }).finally(() => {
      if (!controller.signal.aborted) setPending(false);
    });
    return () => controller.abort();
  }, [revision]);

  function open(code: string) {
    trigger.current = document.activeElement as HTMLElement;
    setSelected(code);
  }

  function close() {
    setSelected(null);
    requestAnimationFrame(() => {
      const panel = listTitle.current?.closest("section");
      const restored = selected && panel?.querySelector<HTMLElement>(`[data-insight-shelter="${CSS.escape(selected)}"]`);
      const target = trigger.current?.isConnected ? trigger.current : restored || listTitle.current;
      target?.focus();
    });
  }

  const totals = data?.summary;
  const latest = data?.nightly.at(-1);
  const shelters = data?.directory.filter(r => (type === "all" || r.type === type) &&
    filters[filter].matches(r, data.window.length)) ?? [];
  const showFilter = (value: Filter) => {
    setFilter(value);
    setType("all");
    setLimit(PAGE_SIZE);
    listTitle.current?.focus();
  };

  return <div className="l-page insight-page">
    <Link to="/" className="link insight-back">← Tonight in Delhi</Link>
    <header className="insight-hero">
      <div><h1 className="t">Shelter intelligence</h1>
        <p className="sub">See where shelter reporting drops away, where listed capacity has been exceeded and where listings leave access questions unanswered.</p>
      </div>
      {data && !!data.window.length && <div className="insight-window">
        <span>Observation window</span>
        <strong>{dayName(data.window[0])} – {dayName(data.window.at(-1)!)}</strong>
        <small>{data.window.length} nights · DUSIB</small>
      </div>}
    </header>
    <div className="card pad insight-card-head">
      <p className="small">Planning for several groups together?</p>
      <Link to="/allocation" className="btn btn-quiet">Open allocation explorer</Link>
    </div>
    {pending && !data && <Loading label="Loading shelter intelligence…" />}
    {error && !data && <ErrorState title="Shelter intelligence unavailable" message={error} onRetry={retry} />}
    {data && totals && <>
      {error && <p className="errbox" role="status">Refresh failed. Showing the previously loaded analysis. {error}</p>}
      {data.ingest?.ok === false && <p className="infobox" role="status">The last DUSIB fetch failed. Showing the previous published snapshot.</p>}
      {data.stale && <p className="infobox" role="status">{data.latest_timestamped_night
        ? `Latest timestamped evidence describes ${dayName(data.latest_timestamped_night)}. The snapshot is old.`
        : "No timestamped reports are available in this snapshot."}</p>}
      {!totals.shelter_nights && <p className="state">The published snapshot contains no observed shelter-nights.</p>}
      {!!totals.shelter_nights && <>
        <div className="insight-metrics">
          <div><span>Reporting completeness</span><strong>{percent(totals.reporting_completeness)}</strong><small>{pair(totals.reported_shelter_nights, totals.shelter_nights)} shelter-nights have counts</small></div>
          <button type="button" onClick={() => showFilter("silent")}><span>Persistent reporting gaps</span><strong>{totals.silent}</strong><small>of {totals.shelters} shelters · no counts in the window</small></button>
          <button type="button" onClick={() => showFilter("repeated")}><span>Repeated exceedance</span><strong>{totals.repeat_exceedance_shelters}</strong><small>of {totals.shelters} shelters · above listed capacity on 2+ nights</small></button>
          <button type="button" onClick={() => showFilter("unlocated")}><span>Without map coordinates</span><strong>{totals.without_coordinates}</strong><small>of {totals.shelters} shelters</small></button>
        </div>
        <p className="small muted insight-context">{pair(totals.timestamped_shelter_nights, totals.reported_shelter_nights)} recorded counts have a validated filing time.
          {latest && ` On ${dayName(latest.night)}, DUSIB recorded ${number.format(latest.occupied)} occupants, including ${number.format(latest.occupied_without_capacity)} without a usable capacity denominator.`}
          {" "}Blank counts mean unknown occupancy. Historical counts provide context for confirmation calls.</p>
        {totals.reported_shelter_nights === 0 && <p className="infobox" role="status">No numerical counts were recorded in this window. Occupancy and pressure are unknown.</p>}
      </>}
      <div className="insight-analysis">
        {!!totals.shelter_nights && <NightPanel nights={data.nightly} />}
        <Proximity data={data} open={open} />
      </div>
      {!!totals.shelter_nights && <>
        <section className="card pad insight-panel" aria-labelledby="investigate">
          <div className="insight-card-head"><h2 id="investigate" ref={listTitle} tabIndex={-1}>Investigate shelters</h2></div>
          <p>{totals.all_nights} reported every night · {totals.intermittent} reported intermittently · {totals.missing_latest} missing the latest count.</p>
          <p className="small muted">Reporting can be incomplete for many reasons. Pressure figures compare recorded counts with positive listed capacity.</p>
          <details className="insight-details">
            <summary className="link">Reporting gaps and pressure by shelter type</summary>
            <div className="insight-table-scroll" role="region" aria-label="Scrollable shelter type totals" tabIndex={0}>
              <table className="detail-table insight-data"><caption className="sr-only">Reporting gaps and pressure by shelter type</caption>
                <thead><tr><th scope="col">Type</th><th scope="col">Completeness</th><th scope="col">All-night silence</th><th scope="col">Missed latest</th><th scope="col">Repeated exceedance</th><th scope="col">Above capacity</th><th scope="col">At capacity</th></tr></thead>
                <tbody>{data.by_type.map(t => <tr key={t.type}><th scope="row">{typeName[t.type] ?? t.type}</th>
                  <td>{pair(t.reported_shelter_nights, t.shelter_nights)} shelter-nights</td>
                  <td>{pair(t.silent, t.shelters)}</td><td>{pair(t.missing_latest, t.shelters)}</td><td>{pair(t.repeat_exceedance_shelters, t.shelters)}</td>
                  <td>{pair(t.exceedance_shelter_nights, t.comparable_shelter_nights)} comparable nights</td><td>{pair(t.exact_capacity_shelter_nights, t.comparable_shelter_nights)}</td>
                </tr>)}</tbody>
              </table>
            </div>
          </details>
          <div className="insight-controls">
            <label>Shelter type<select className="textarea" value={type} onChange={e => { setType(e.target.value); setLimit(PAGE_SIZE); }}>
              <option value="all">All shelter types</option>
              {data.by_type.map(t => <option key={t.type} value={t.type}>{typeName[t.type] ?? t.type}</option>)}
            </select></label>
            <label>Reporting and pressure filter<select className="textarea" value={filter} onChange={e => { setFilter(e.target.value as Filter); setLimit(PAGE_SIZE); }}>
              {Object.entries(filters).map(([key, value]) => <option key={key} value={key}>{value.label}</option>)}
            </select></label>
          </div>
          <p className="small muted" role="status">{shelters.length} matching shelters{data.directory_truncated && " in the limited directory"}.</p>
          {selected ? <ShelterPanel key={selected} code={selected} onClose={close} snapshotId={data.snapshot_id} /> :
            <ul className="insight-directory">{shelters.slice(0, limit).map((r, i) => <li key={r.code}>
              <button className="link" type="button" data-insight-shelter={r.code} onClick={() => open(r.code)} ref={i === limit - PAGE_SIZE ? newRow : undefined}>{shortName(r.name)}</button>
              <p className="small muted">Code {r.code} · {typeName[r.type] ?? r.type}{!r.located && " · No map coordinates"}</p>
              <p className="small">{pair(r.reported_nights, data.window.length)} nights with counts · {pair(r.timestamped_nights, r.reported_nights)} counts dated
                {r.comparable_nights ? ` · ${r.exceedance_nights} above / ${r.comparable_nights} comparable nights` : ""}</p>
              {r.peak_count !== null && <p className="small muted">Peak {r.peak_count} occupants{r.peak_ratio !== null ? ` · ${percent(r.peak_ratio)} of listed capacity · max ${r.max_exceedance} above listed capacity` :
                r.capacity === 0 ? " · Listed capacity is zero" : " · Listed capacity unknown"}</p>}
              <ul className="insight-matrix" aria-label="Nightly counts">{r.night_status.map((status, j) => <li className={status} key={data.window[j]}>
                <small>{dayName(data.window[j])}</small><strong>{r.night_counts[j] ?? "—"}</strong><span className="sr-only">{observations[status]}</span>
              </li>)}</ul>
            </li>)}</ul>}
          {!selected && !shelters.length && <p className="state">No shelters match these filters.</p>}
          {!selected && shelters.length > limit && <button type="button" className="btn btn-quiet" onClick={() => {
            setLimit(limit + PAGE_SIZE);
            requestAnimationFrame(() => newRow.current?.focus());
          }}>Show more shelters</button>}
          <p className="small muted">Red cells mark dated counts above capacity. Amber outlines mark unverified filing times. The dash indicates a missing count.</p>
        </section>
      </>}
      {!totals.shelter_nights && selected && <ShelterPanel key={selected} code={selected} onClose={close} snapshotId={data.snapshot_id} />}
      <footer className="card pad insight-footer">
        <div><h2 className="sec">Evidence source</h2><p className="small muted">Snapshot {data.snapshot_id} · page generated {dateTime(data.page_generated_at)} · fetched {dateTime(data.fetched_at)} (Delhi time)</p>
          <a className="link" href={data.source} target="_blank" rel="noreferrer">DUSIB public shelter report</a></div>
        <button type="button" className="btn btn-quiet" disabled={pending} onClick={retry}>{pending ? "Refreshing…" : "Refresh evidence"}</button>
      </footer>
    </>}
    <div className="insight-referral">
      <div><h2 className="sec">Need to make a referral?</h2><p className="small muted">Use intake to describe the group and confirm the pickup area.</p></div>
      <Link to="/new" className="btn btn-primary"><Icon name="plus" />Start a referral</Link>
    </div>
  </div>;
}
