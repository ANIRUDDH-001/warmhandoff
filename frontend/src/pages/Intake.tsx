import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api";
import MapView from "../components/Map";
import { Icon } from "../components/ui";
import { categoryName } from "../format";
import type { Category, IntakeIn, PersonIn, Tri } from "../types";

export const DRAFT = "wh.intake";
export const DECISION = "wh.decision";

const CATS: Category[] = ["woman", "man", "transgender", "girl", "boy", "child", "not_disclosed"];
const NEEDS: { key: keyof PersonIn["needs"]; label: string; hint: string }[] = [
  { key: "wheelchair", label: "Uses a wheelchair or can't use stairs", hint: "Floor level on a shelter's name is never treated as step-free access." },
  { key: "deaddiction", label: "Wants de-addiction support", hint: "Some shelters are for de-addiction only." },
  { key: "unwell", label: "Unwell or just left hospital", hint: "For an emergency, call 112 first." },
];
const TRI: { v: Tri; label: string }[] = [
  { v: "no", label: "No" },
  { v: "yes", label: "Yes" },
  { v: "unknown", label: "Don't know" },
];
const PRESETS = [
  { name: "Kashmere Gate ISBT", lat: 28.6676, lng: 77.2283 },
  { name: "New Delhi Railway Station", lat: 28.643, lng: 77.2194 },
  { name: "Jama Masjid", lat: 28.6507, lng: 77.2334 },
  { name: "AIIMS", lat: 28.5672, lng: 77.21 },
  { name: "Nizamuddin Station", lat: 28.5888, lng: 77.2536 },
];

const blank = (): PersonIn => ({ category: "not_disclosed", needs: { wheelchair: "unknown", deaddiction: "unknown", unwell: "unknown" } });

function loadDraft(lineage?: string): IntakeIn {
  try {
    const d = sessionStorage.getItem(DRAFT);
    if (d) {
      const { people, pickup, after_referral } = JSON.parse(d) as IntakeIn;
      return { people, pickup, after_referral: after_referral === lineage ? after_referral : undefined };
    }
  } catch {
    /* ignore */
  }
  return { people: [blank()], pickup: null };
}

const round3 = (x: number) => Math.round(x * 1000) / 1000;

export default function IntakePage() {
  const nav = useNavigate();
  const location = useLocation();
  const lineage = (location.state as { afterReferral?: string } | null)?.afterReferral;
  const [f, setF] = useState<IntakeIn>(() => loadDraft(lineage));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [geo, setGeo] = useState<string | null>(null);

  useEffect(() => sessionStorage.setItem(DRAFT, JSON.stringify(f)), [f]);
  useEffect(() => {
    if (!lineage) setF(current => current.after_referral ? { ...current, after_referral: undefined } : current);
  }, [lineage]);

  const setPerson = (i: number, p: PersonIn) => setF({ ...f, people: f.people.map((x, j) => (j === i ? p : x)) });
  const setPickup = (lat: number, lng: number) => setF({ ...f, pickup: { lat: round3(lat), lng: round3(lng) } });

  const locate = () => {
    if (!navigator.geolocation) return setGeo("Location isn't available in this browser. Tap the map instead.");
    setGeo("Finding your location…");
    navigator.geolocation.getCurrentPosition(
      (p) => {
        setPickup(p.coords.latitude, p.coords.longitude);
        setGeo(null);
      },
      () => setGeo("Couldn't get your location. Tap the map or pick a landmark."),
      { timeout: 10000, maximumAge: 60000 },
    );
  };

  const submit = async () => {
    if (!f.pickup) return setErr("Choose a pickup point: tap the map, use your location or pick a landmark.");
    setErr(null);
    setBusy(true);
    try {
      const d = await api.options(f);
      sessionStorage.setItem(DECISION, JSON.stringify({ ...d, received_at: Date.now() }));
      nav("/new/options");
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  };


  return (
    <div className="l-intake">
      <div>
        <h1 className="t">New referral</h1>
        <p className="sub">Who needs a place tonight, and where are they? No names or phone numbers.</p>

        <section className="field" style={{ marginTop: 18 }} aria-labelledby="ppl-h">
          <h2 id="ppl-h" className="lbl">People in this group ({f.people.length})</h2>
          <p className="hint">The group stays together, so every shelter must suit everyone.</p>
          {f.people.map((p, i) => (
            <div className="card person" key={i}>
              <div className="ph-head">
                <span className="avatar" aria-hidden="true">{i + 1}</span>
                <b style={{ color: "var(--navy)" }}>Person {i + 1}</b>
                {f.people.length > 1 && (
                  <button className="link" style={{ marginLeft: "auto" }} onClick={() => setF({ ...f, people: f.people.filter((_, j) => j !== i) })}>
                    Remove
                  </button>
                )}
              </div>
              <div className="seg" role="radiogroup" aria-label={`Person ${i + 1}: who`}>
                {CATS.map((c) => (
                  <button key={c} type="button" role="radio" aria-checked={p.category === c} className="chip" onClick={() => setPerson(i, { ...p, category: c })}>
                    {categoryName[c]}
                  </button>
                ))}
              </div>
              {NEEDS.map((n) => (
                <div className="needrow" key={n.key}>
                  <span title={n.hint}>{n.label}</span>
                  <div className="seg" role="radiogroup" aria-label={`Person ${i + 1}: ${n.label}`}>
                    {TRI.map((t) => (
                      <button key={t.v} type="button" role="radio" aria-checked={p.needs[n.key] === t.v} className="chip" onClick={() => setPerson(i, { ...p, needs: { ...p.needs, [n.key]: t.v } })}>
                        {t.label}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ))}
          {f.people.length < 8 && (
            <button className="addp" type="button" onClick={() => setF({ ...f, people: [...f.people, blank()] })}>
              <Icon name="plus" /> Add another person
            </button>
          )}
        </section>

        <section className="field" aria-labelledby="pick-h">
          <h2 id="pick-h" className="lbl">Pickup point</h2>
          <p className="hint">Tap the map. We keep it rounded to about 100 m.</p>
          <div className="pickmap" style={{ overflow: "hidden" }}>
            <MapView pickup={f.pickup} onClick={setPickup} label="Tap to set the pickup point" zoom={10.6} />
          </div>
          <div className="presets">
            <button type="button" className="chip" onClick={locate}><Icon name="pin" /> Use my location</button>
            {PRESETS.map((p) => (
              <button key={p.name} type="button" className="chip" aria-pressed={f.pickup?.lat === round3(p.lat) && f.pickup?.lng === round3(p.lng)} onClick={() => setPickup(p.lat, p.lng)}>
                {p.name}
              </button>
            ))}
          </div>
          {geo && <p className="hint" role="status">{geo}</p>}
          {f.pickup && <p className="hint">Pickup set near {f.pickup.lat.toFixed(3)}, {f.pickup.lng.toFixed(3)}.</p>}
        </section>

        <p className="hint">
          <Icon name="info" size={13} /> No names, phone numbers or descriptions. WarmHandoff only needs who is in the group and where to pick them up.
        </p>

        {err && <p className="errbox" role="alert">{err}</p>}
        <div className="desk-only" style={{ marginTop: 6 }}>
          <button className="btn btn-primary" disabled={busy} onClick={submit}>{busy ? "Checking shelters…" : "Find shelters"}</button>
        </div>
      </div>

      <aside className="card checks" aria-labelledby="chk-h" style={{ alignSelf: "start" }}>
        <h2 id="chk-h" className="sec">What we'll check</h2>
        <ul>
          <li><Icon name="check" color="var(--ok)" />Only explicit DUSIB labels such as "Women" or "Family" count. A missing label means "ask", never "yes".</li>
          <li><Icon name="clock" color="var(--navy-3)" />Whether each shelter reported last night, and whether it had room for the whole group.</li>
          <li><Icon name="map" color="var(--navy-3)" />Road travel time from the pickup point (Amazon Location).</li>
          <li><Icon name="phone" color="var(--amber-deep)" />Every option still needs a phone call: counts describe last night, not tonight.</li>
          <li><Icon name="info" color="var(--unk)" />If no shelter reported room last night, we say so instead of guessing.</li>
        </ul>
      </aside>

      <div className="cta-bar">
        <button className="btn btn-primary" disabled={busy} onClick={submit}>{busy ? "Checking shelters…" : "Find shelters"}</button>
      </div>
    </div>
  );
}
