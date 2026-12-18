import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, currentWorkspace } from "../api";
import { Empty, ErrorState, Loading } from "../components/ui";
import { categoryName, countdown, dateTime, shortName } from "../format";
import type { Referral } from "../types";
import { usePolling } from "../polling";

const LABEL: Record<string, string> = {
  REQUESTED: "Waiting for reply",
  HELD: "Place held",
  ARRIVED: "Arrived",
  DECLINED: "Declined",
  EXPIRED: "Expired",
  CANCELLED: "Cancelled",
};

export default function ReferralsPage() {
  const [list, setList] = useState<Referral[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const hasWs = !!currentWorkspace();
  const [cursor, setCursor] = useState<string>();
  const [nextCursor, setNextCursor] = useState<string>();

  const load = usePolling(async (signal) => {
    try {
      const x = await api.referrals(cursor, signal);
      if (!signal.aborted) {
        setList(x.referrals);
        setNextCursor(x.next_cursor);
        setErr(null);
      }
      return x.referrals.some((r) => r.state === "REQUESTED" || r.state === "HELD") ? 10000 : 60000;
    } catch (e) {
      if (!signal.aborted) setErr(e instanceof ApiError ? e.message : "Couldn't load referrals.");
      throw e;
    }
  }, hasWs, cursor);

  if (err && !list) return <ErrorState message={err} onRetry={load} />;
  if (!list && hasWs) return <Loading label="Loading your referrals…" />;

  return (
    <div className="l-page">
      <div>
        <h1 className="t">My referrals</h1>
        <p className="sub">Referrals in this browser's demo workspace. Other people can't see them.</p>
      </div>
      {err && list && <p className="warnbox" role="status">{err} Showing the last loaded referrals.</p>}
      {!list?.length ? (
        <div className="card">
          <Empty title="No referrals yet" action={<Link className="btn btn-primary" to="/new">Start a referral</Link>}>
            When you request a place at a shelter, it shows up here with its live status.
          </Empty>
        </div>
      ) : (
        <div className="card pad" style={{ paddingTop: 8, paddingBottom: 8 }}>
          {list.map((r) => (
            <Link key={r.id} to={`/referrals/${r.id}`} className="li" style={{ textDecoration: "none", color: "inherit", padding: "14px 0" }}>
              <span style={{ display: "grid", gap: 2, minWidth: 0 }}>
                <b style={{ color: "var(--navy)", fontWeight: 600 }}>{shortName(r.current.name)}</b>
                <span className="small muted">
                  {r.places === 1 ? "1 person" : `${r.places} people`} ({r.intake.people.map((p) => categoryName[p.category]).join(", ")}) · {dateTime(r.created_at)}
                </span>
              </span>
              <span className="n row" style={{ gap: 8, flexWrap: "nowrap" }}>
                {r.seconds_left !== undefined && <span className="small">{countdown(r.seconds_left)}</span>}
                <span className={`pill ${r.state}`}>{LABEL[r.state]}</span>
              </span>
            </Link>
          ))}
        </div>
      )}
      <div className="row">
        {cursor && <button className="btn btn-quiet" onClick={() => setCursor(undefined)}>First page</button>}
        {nextCursor && <button className="btn btn-quiet" onClick={() => setCursor(nextCursor)}>Next page</button>}
      </div>
    </div>
  );
}
