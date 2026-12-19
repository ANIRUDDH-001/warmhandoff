import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { useCity } from "../App";
import { example, scenarios, type Assessment, type Block, type Calculation, type ExploreRequest,
  type GroupInput, type Objective, type Plan } from "../allocation";
import { categoryName, dateTime, dayName, shortName } from "../format";
import { blankPerson, CATS, NEEDS, PRESETS, TRI } from "../intakeFields";
import type { PersonIn } from "../types";
import "./Allocation.css";

const blockLabels: Record<Block, string> = {
  incompatible: "Incompatible with the listing",
  needs_confirmation: "Suitability needs simulation confirmation",
  outside_radius: "Outside the 12 km limit",
  missing_coordinates: "Missing usable coordinates",
  insufficient_capacity: "Too few simulated places for the whole group",
};
const groupName = (id: string) => "Group " + id.slice(1);
const distance = (m: number) => `${(m / 1000).toFixed(2)} km`;
const objectiveName = { groups: "Groups first", people: "People first" };
const newGroup = (id: number): GroupInput => ({ id: `g${id}`, landmark: "kashmere", people: [blankPerson()] });

function GroupEditor({ group, i, change, remove, move }: {
  group: GroupInput; i: number; change: (group: GroupInput) => void; remove?: () => void; move?: () => void;
}) {
  const changePerson = (index: number, person: PersonIn) => change({
    ...group, people: group.people.map((current, j) => index === j ? person : current),
  });
  return <div className="allocation-item">
    <div className="allocation-row">
      <h3>{groupName(group.id)} <small>· order {i + 1}</small></h3>
      <div className="allocation-actions">
        {move && <button type="button" className="link" aria-label={`Move ${groupName(group.id)} earlier`} onClick={move}>Move earlier</button>}
        {remove && <button type="button" className="link" aria-label={`Remove ${groupName(group.id)}`} onClick={remove}>Remove</button>}
      </div>
    </div>
    <div className="allocation-fields">
      <label>People in {groupName(group.id)}
        <select value={group.people.length} onChange={e => change({ ...group,
          people: Array.from({ length: Number(e.target.value) }, (_, j) => group.people[j] ?? blankPerson()),
        })}>
          {Array.from({ length: 8 }, (_, j) => <option key={j + 1}>{j + 1}</option>)}
        </select>
      </label>
      <label>Pickup for {groupName(group.id)}
        <select value={group.landmark} onChange={e => change({ ...group, landmark: e.target.value })}>
          {PRESETS.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </label>
    </div>
    <details>
      <summary className="link">Composition and needs</summary>
      {group.people.map((person, j) => <fieldset className="allocation-person" key={j}>
        <legend>Person {j + 1}</legend>
        <label>Composition
          <select value={person.category} onChange={e => changePerson(j, { ...person, category: e.target.value as PersonIn["category"] })}>
            {CATS.map(c => <option key={c} value={c}>{categoryName[c]}</option>)}
          </select>
        </label>
        {NEEDS.map(n => <label key={n.key}>{n.label}
          <select value={person.needs[n.key]} onChange={e => changePerson(j, { ...person,
            needs: { ...person.needs, [n.key]: e.target.value },
          })}>
            {TRI.map(t => <option key={t.v} value={t.v}>{t.label}</option>)}
          </select>
        </label>)}
      </fieldset>)}
    </details>
  </div>;
}

function PlanCard({ title, subtitle, plan, candidates }: {
  title: string; subtitle: string; plan: Plan; candidates: Assessment["candidates"];
}) {
  const name = (code: string) => shortName(candidates.find(c => c.code === code)?.name ?? code);
  return <article className="card pad allocation-plan">
    <h3>{title}</h3>
    <p className="small muted">{subtitle}</p>
    <dl className="allocation-metrics">
      <div><dt>Groups allocated</dt><dd>{plan.groups}</dd></div>
      <div><dt>People allocated</dt><dd>{plan.people}</dd></div>
      <div><dt>Total straight-line travel</dt><dd>{distance(plan.distance_m)}</dd></div>
    </dl>
    <p>{plan.unallocated_groups} {plan.unallocated_groups === 1 ? "group" : "groups"} · {plan.unallocated_people} {plan.unallocated_people === 1 ? "person" : "people"} unallocated</p>
    <ul className="allocation-list">
      {plan.assignments.map(a => <li key={a.group_id}>
        <strong>{groupName(a.group_id)} <span className="muted">· {a.people} {a.people === 1 ? "person" : "people"}</span></strong>
        {a.code !== null
          ? <><span>{name(a.code)} · #{a.code} · {distance(a.distance_m)}</span>
            {a.nearer_full.length > 0 && <small>Other assignments leave too few simulated places at the nearer {a.nearer_full.length === 1 ? "shelter" : "shelters"} {a.nearer_full.map(code => `#${code}`).join(", ")}.</small>}</>
          : <><span>Unallocated</span><small>{a.reason === "capacity_used"
            ? "Other allocated groups used the simulated places needed for this whole group."
            : a.blocks.map(b => blockLabels[b]).join(" · ")}</small></>}
      </li>)}
    </ul>
    <h4>Remaining simulated places</h4>
    <ul className="allocation-list allocation-capacity">
      {candidates.map(c => <li key={c.code}>
        <span>#{c.code} · {name(c.code)}</span>
        <strong>{plan.remaining[c.code]} of {c.simulated_places} remaining</strong>
        <div className="allocation-track" aria-hidden="true"><span style={{
          width: `${c.simulated_places ? 100 * (c.simulated_places - plan.remaining[c.code]) / c.simulated_places : 0}%`,
        }} /></div>
      </li>)}
    </ul>
  </article>;
}

export default function AllocationPage() {
  const { city, error: cityError, reload } = useCity();
  const [groups, setGroups] = useState<GroupInput[]>(() => [newGroup(1), newGroup(2)]);
  const [candidates, setCandidates] = useState<{ code: string; places: string }[]>([]);
  const [preset, setPreset] = useState("competition");
  const [selection, setSelection] = useState("");
  const [query, setQuery] = useState("");
  const [objective, setObjective] = useState<Objective>("groups");
  const [preview, setPreview] = useState<Assessment | null>(null);
  const [result, setResult] = useState<Calculation | null>(null);
  const [confirmed, setConfirmed] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const nextId = useRef(3);
  const reviewHeading = useRef<HTMLHeadingElement>(null);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const shelters = city?.shelters ?? [];
  const names = new Map(shelters.map(s => [s.code, s.name]));
  const numPeople = groups.reduce((sum, g) => sum + g.people.length, 0);
  const options = shelters.filter(s => !candidates.some(c => c.code === s.code) &&
    `${s.code} ${s.name}`.toLowerCase().includes(query.trim().toLowerCase()));
  const canReview = candidates.length > 0 && candidates.every(c => /^\d+$/.test(c.places) && Number(c.places) <= 500);

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => { if (preview) reviewHeading.current?.focus(); }, [preview]);
  useEffect(() => { if (result) resultHeading.current?.focus(); }, [result]);

  function invalidate(clearPreview = true) {
    request.current?.abort();
    setBusy(false);
    setError("");
    setResult(null);
    if (clearPreview) {
      setPreview(null);
      setConfirmed([]);
    }
  }

  function setExample() {
    invalidate();
    const data = example(preset);
    setGroups(data.groups);
    nextId.current = data.groups.length + 1;
    setCandidates(data.candidates.map(c => ({ ...c, places: String(c.places) })));
    setObjective("groups");
    setSelection("");
    setQuery("");
  }

  async function submit(mode: ExploreRequest["mode"]) {
    if (!canReview || (mode === "calculate" && !preview)) return;
    invalidate(mode === "assess");
    const controller = new AbortController();
    request.current = controller;
    const scenario = { groups, candidates: candidates.map(c => ({ ...c, places: Number(c.places) })) };
    const body: ExploreRequest = mode === "assess" ? { ...scenario, mode }
      : { ...scenario, mode, objective, confirmations: confirmed, snapshot_id: preview!.snapshot.snapshot_id };
    setBusy(true);
    try {
      const response = await api.allocation(body, controller.signal);
      if (controller.signal.aborted) return;
      if (response.schema_version !== 1 || response.simulation !== true || response.mode !== mode) {
        setError("The allocation explorer response is unavailable or unsupported. Try again later.");
      } else if (response.mode === "calculate") {
        setResult(response as Calculation);
      } else {
        setPreview(response);
      }
    } catch (e) {
      if (controller.signal.aborted) return;
      if (e instanceof ApiError && e.status === 409) {
        setPreview(null);
        setConfirmed([]);
      }
      setError(e instanceof ApiError && e.status !== 404 ? e.message
        : "The allocation explorer is unavailable. You can still use Shelter intelligence and referrals.");
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const evidence = result ?? preview;
  return <div className="l-page allocation-page">
    <Link to="/insights" className="link">← Shelter intelligence</Link>
    <header>
      <span className="badge sim">Planning simulation</span>
      <h1 className="t">Allocation explorer</h1>
      <p className="sub">Compare placing fictional groups one at a time with planning for all of them together. Each group stays whole.</p>
    </header>
    <div className="allocation-example card pad">
      <label>Example scenario
        <select value={preset} onChange={e => setPreset(e.target.value)}>
          {scenarios.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
        </select>
      </label>
      <button type="button" className="btn btn-quiet" onClick={setExample}>Load example</button>
    </div>
    <div className="allocation-columns">
      <section className="card pad allocation-stage" aria-labelledby="allocation-groups">
        <h2 id="allocation-groups">Fictional groups</h2>
        <p className="small muted">{groups.length} groups · {numPeople} people. The sequential baseline follows the displayed order.</p>
        {groups.map((group, i) => <GroupEditor key={group.id} group={group} i={i}
          change={next => { invalidate(); setGroups(groups.map(g => g.id === next.id ? next : g)); }}
          remove={groups.length > 2 ? () => { invalidate(); setGroups(groups.filter(g => g.id !== group.id)); } : undefined}
          move={i > 0 ? () => {
            invalidate();
            const reordered = [...groups];
            [reordered[i - 1], reordered[i]] = [reordered[i], reordered[i - 1]];
            setGroups(reordered);
          } : undefined}
        />)}
        <button type="button" className="btn btn-quiet" disabled={groups.length >= 5} onClick={() => {
          invalidate(); setGroups([...groups, newGroup(nextId.current++)]);
        }}>Add group</button>
      </section>
      <section className="card pad allocation-stage" aria-labelledby="allocation-candidates">
        <h2 id="allocation-candidates">Candidate shelters</h2>
        <p className="small muted">{candidates.length} of 8 selected. Enter simulated confirmed places for each shelter.</p>
        {cityError && <p role="status">The shelter directory could not refresh. <button type="button" className="link" onClick={reload}>Retry directory</button></p>}
        {candidates.map(c => {
          const shelter = shelters.find(s => s.code === c.code);
          const assessed = evidence?.candidates.find(s => s.code === c.code);
          const observed = assessed?.latest_observation;
          const latestNight = observed?.night ?? city?.last_night;
          const count = observed ? observed.count : shelter?.last_night_count;
          const filing = observed ? observed.reported_at : shelter?.last_night_reported_at;
          const listed = assessed ? assessed.listed_capacity : shelter?.capacity;
          return <div className="allocation-item" key={c.code}>
            <div className="allocation-row">
              <h3>{shortName(assessed?.name ?? shelter?.name ?? `Shelter ${c.code}`)} <small>#{c.code}</small></h3>
              <button type="button" className="link" aria-label={`Remove shelter ${c.code}`} onClick={() => {
                invalidate(); setCandidates(candidates.filter(x => x.code !== c.code));
              }}>Remove</button>
            </div>
            <p className="small muted">DUSIB listing · {listed ?? "Unknown"} listed places<br />
              {latestNight && `${dayName(latestNight)} · `}{count == null ? "Occupancy unreported" : `${count} historical occupants${filing ? "" : " · filing time unverified"}`}
            </p>
            <label>Simulated confirmed places for #{c.code}
              <input type="number" inputMode="numeric" min={0} max={500} step={1} value={c.places} onChange={e => {
                invalidate(); setCandidates(candidates.map(x => x.code === c.code ? { ...x, places: e.target.value } : x));
              }} />
            </label>
          </div>;
        })}
        <div className="allocation-fields">
          <label>Search by shelter name or code
            <input type="search" value={query} onChange={e => { setQuery(e.target.value); setSelection(""); }} />
          </label>
          <label>Select a shelter
            <select value={selection} onChange={e => setSelection(e.target.value)}>
              <option value="">{options.length ? "Choose a shelter" : "No matching shelters"}</option>
              {options.map(s => <option key={s.code} value={s.code}>#{s.code} · {s.name}</option>)}
            </select>
          </label>
        </div>
        <button type="button" className="btn btn-quiet" disabled={!selection || candidates.length >= 8}
          onClick={() => { invalidate(); setCandidates([...candidates, { code: selection, places: "" }]); setSelection(""); }}>
          Add shelter
        </button>
      </section>
    </div>
    <section className="card pad allocation-stage" aria-labelledby="allocation-review">
      <h2 id="allocation-review" tabIndex={-1} ref={reviewHeading}>Review feasibility</h2>
      <p className="small muted">A shelter must have usable coordinates within 12 km of the pickup. The simulation uses straight-line distance and the places you entered.</p>
      {!canReview && <p className="small">Add a shelter and enter a whole number from 0 to 500 for each candidate.</p>}
      <button type="button" className="btn btn-quiet" disabled={!canReview || busy} onClick={() => void submit("assess")}>Check feasibility</button>
      {preview && <div className="allocation-review">
        <p className="small muted">DUSIB snapshot {preview.snapshot.snapshot_id} · {dateTime(preview.snapshot.fetched_at)}</p>
        <p className="small">Only tick a box to assume the listed unknown requirements are met for that specific fictional group and shelter.</p>
        {groups.map(group => <section className="allocation-item" key={group.id} aria-label={`Feasibility for ${groupName(group.id)}`}>
          <h3>{groupName(group.id)}</h3>
          <ul className="allocation-list allocation-edges">
            {preview.matrix.filter(e => e.group_id === group.id).map(edge => {
              const checked = edge.confirmation !== null && confirmed.includes(edge.confirmation);
              const blocks = checked ? edge.blocks.filter(b => b !== "needs_confirmation") : edge.blocks;
              const name = preview.candidates.find(c => c.code === edge.code)?.name ?? names.get(edge.code) ?? edge.code;
              return <li key={edge.code}>
                <strong>#{edge.code} · {shortName(name)}</strong>
                <span>{blocks.length ? blocks.map(b => blockLabels[b]).join(" · ")
                  : checked ? "Eligible with simulated confirmation" : "Eligible by documented suitability"}
                  {edge.distance_m != null && ` · ${distance(edge.distance_m)}`}</span>
                <details>
                  <summary className="link">Suitability evidence</summary>
                  <ul>{edge.checks.map(check => <li key={check.subject}>{check.reason}</li>)}</ul>
                </details>
                {edge.confirmation && <label className="check">
                  <input type="checkbox" checked={checked} onChange={e => {
                    invalidate(false);
                    setConfirmed(e.target.checked ? [...confirmed, edge.confirmation!] : confirmed.filter(id => id !== edge.confirmation));
                  }} />
                  Simulate suitability confirmation for {groupName(group.id)} at #{edge.code}
                </label>}
              </li>;
            })}
          </ul>
        </section>)}
        <label>Allocation objective
          <select value={objective} onChange={e => { invalidate(false); setObjective(e.target.value as Objective); }}>
            <option value="groups">Groups first</option>
            <option value="people">People first</option>
          </select>
        </label>
        <p className="small muted">{objective === "groups"
          ? "Maximise complete groups, then people, then minimise travel. This can favour smaller groups."
          : "Maximise people, then complete groups, then minimise travel."} Both objectives use composition and needs only to check suitability.</p>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void submit("calculate")}>Calculate allocations</button>
      </div>}
      {busy && <p role="status">Checking the simulation…</p>}
      {error && <p className="errbox" role="alert">{error}</p>}
    </section>
    {result && <section className="allocation-stage" aria-labelledby="allocation-results">
      <h2 id="allocation-results" tabIndex={-1} ref={resultHeading}>Simulated allocation results</h2>
      <p className="small muted">Fictional places and assignments. No admission or hold is created.</p>
      <div className="allocation-columns">
        <PlanCard title="Sequential baseline" subtitle="Nearest feasible shelter in displayed group order" plan={result.greedy} candidates={result.candidates} />
        <PlanCard title="Exact allocation" subtitle={objectiveName[result.objective]} plan={result.exact[result.objective]} candidates={result.candidates} />
      </div>
      <div className="card pad allocation-trade">
        <h3>Objective trade-offs</h3>
        <ul className="allocation-list">
          {(Object.keys(objectiveName) as Objective[]).map(mode => <li key={mode}>
            <strong>{objectiveName[mode]}</strong>
            <span>{result.exact[mode].groups} groups · {result.exact[mode].people} people · {distance(result.exact[mode].distance_m)}</span>
          </li>)}
        </ul>
        <details>
          <summary className="link">How sequential outcomes change with order</summary>
          <ul className="allocation-list">
            {result.order_sensitivity.map(outcome => <li key={`${outcome.groups}-${outcome.people}`}>
              <span>{outcome.orders} {outcome.orders === 1 ? "order" : "orders"} · {outcome.groups} groups · {outcome.people} people</span>
              <small>{distance(outcome.min_distance_m)}{outcome.min_distance_m !== outcome.max_distance_m ? ` to ${distance(outcome.max_distance_m)}` : ""}</small>
            </li>)}
          </ul>
        </details>
      </div>
    </section>}
  </div>;
}
