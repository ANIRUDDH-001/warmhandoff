import { Link } from "react-router-dom";
import { Evidence, RealTag, SimTag } from "../components/ui";

export default function AboutPage() {
  return (
    <div className="l-page" style={{ maxWidth: 760 }}>
      <div>
        <h1 className="t">How WarmHandoff works</h1>
        <p className="sub">A decision aid for rescue teams and volunteers choosing which Delhi night shelter to take someone to.</p>
      </div>

      <section className="card pad stack">
        <h2 className="sec">Where the numbers come from</h2>
        <p>
          The Delhi Urban Shelter Improvement Board (DUSIB) publishes a public occupancy report: each shelter's day and night count for the last seven nights.
          WarmHandoff fetches it at most every three hours, removes all names and phone numbers, checks every total against the page, and only then publishes it.
          If a fetch fails, the previous report stays in use and the app says so.
        </p>
        <p>
          A missing count means <b>unknown occupancy</b>. Every count describes a specific past night. Confirm current space by phone before travelling.
        </p>
      </section>

      <section className="card pad stack">
        <h2 className="sec">How options are chosen</h2>
        <p>Plain rules decide everything; no AI ranks or judges suitability.</p>
        <ul style={{ display: "grid", gap: 8, paddingLeft: 18 }}>
          <li>A shelter is only "yes" for a group when DUSIB's own label says so (for example "Women" or "Family"). A missing label means "ask". A floor level is never read as step-free access.</li>
          <li>Historical reporting and evidence of space for the group come first: <Evidence tier="A" />, <Evidence tier="B" />, <Evidence tier="C" />. Within an evidence group, documented suitability comes before travel time. Shelter code breaks an exact tie. Rounded travel times can hide a difference in the underlying times.</li>
          <li>A recommendation needs a recent dated count that showed room for the group and a listing that supports its needs. When the evidence is weaker, the app explains what to confirm or lists shelters worth a call.</li>
        </ul>
      </section>

      <section className="card pad stack">
        <h2 className="sec">What is real and what is simulated</h2>
        <p><RealTag>Real</RealTag> DUSIB data, shelter locations, road travel times, referral records, holds, timeouts, place counts and the audit trail, all stored on AWS.</p>
        <p><SimTag /> Caretaker replies. There is no authorised channel to shelter staff yet, so the <Link to="/caretaker">shelter view</Link> lets you answer as a caretaker. Those answers run the real backend and are marked as simulated everywhere.</p>
        <p>Demo data is private to your browser's workspace and deleted after three days. Never enter names, phone numbers or other details about real people.</p>
      </section>

      <section className="card pad stack">
        <h2 className="sec">Locations</h2>
        <p>
          Shelter positions come from DUSIB's detail pages; many had swapped or missing coordinates, which we corrected. Where DUSIB had none, we looked the address up
          with Amazon Location and mark the position as approximate. Shelters without any location can't be ranked by distance and are counted separately.
        </p>
        <p className="small muted">
          Occupancy data: <a className="link" href="https://www.delhishelterboard.in/occupancy-report/" target="_blank" rel="noreferrer">DUSIB public shelter report</a>.
          Maps, geocodes and travel times: Amazon Location Service and its <a className="link" href="https://docs.aws.amazon.com/location/latest/developerguide/data-attribution.html" target="_blank" rel="noreferrer">data providers</a>.
        </p>
      </section>
    </div>
  );
}
