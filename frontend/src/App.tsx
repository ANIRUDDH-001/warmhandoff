import { createContext, lazy, Suspense, useContext, useEffect, useState, type ReactNode } from "react";
import { NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { api, currentWorkspace, resetWorkspace } from "./api";
import type { City } from "./types";
import { ago, dateTime, dayName } from "./format";
import { Icon, Loading, Logo } from "./components/ui";
import CityPage from "./pages/City";
import IntakePage from "./pages/Intake";
import OptionsPage from "./pages/Options";
import ReferralPage from "./pages/Referral";
import ReferralsPage from "./pages/Referrals";
import CaretakerPage from "./pages/Caretaker";
import AboutPage from "./pages/About";
import { usePolling } from "./polling";

const InsightsPage = lazy(() => import("./pages/Insights"));
const AllocationPage = lazy(() => import("./pages/Allocation"));

interface CityState {
  city: City | null;
  error: string | null;
  reload: () => void;
}
const CityCtx = createContext<CityState>({ city: null, error: null, reload: () => {} });
export const useCity = () => useContext(CityCtx);

function CityProvider({ children }: { children: ReactNode }) {
  const [city, setCity] = useState<City | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = usePolling(async (signal) => {
    setError(null);
    try {
      const fresh = await api.city(signal);
      if (!signal.aborted) setCity(fresh);
      return 5 * 60 * 1000;
    } catch (e) {
      if (!signal.aborted) setError((e as Error).message);
      throw e;
    }
  });
  return <CityCtx.Provider value={{ city, error, reload: load }}>{children}</CityCtx.Provider>;
}

const TABS = [
  { to: "/", label: "Tonight in Delhi", icon: "city", end: true },
  { to: "/new", label: "New referral", icon: "plus", end: false },
  { to: "/referrals", label: "My referrals", icon: "list", end: false },
  { to: "/caretaker", label: "Shelter demo", icon: "sim", end: false },
];

function Nav() {
  const nav = useNavigate();
  const ws = currentWorkspace();
  return (
    <header className="nav">
      <a className="skip" href="#main">Skip to content</a>
      <NavLink to="/" className="brand" aria-label="WarmHandoff home">
        <Logo />
        WarmHandoff
      </NavLink>
      <nav className="tabs" aria-label="Main">
        {TABS.map((t) => (
          <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => `tab ${isActive ? "active" : ""}`}>
            <Icon name={t.icon} />
            {t.label}
          </NavLink>
        ))}
      </nav>
      <div className="navr">
        <SourceBadge />
        <button
          className="badge sim demo-reset"
          title="Referrals, holds and caretaker replies in this workspace are a private demo. Click to start a fresh one."
          onClick={() => {
            if (confirm("Start a fresh demo workspace? Referrals in the current one will no longer be visible here.")) {
              resetWorkspace();
              nav("/new");
            }
          }}
        >
          <span className="desk-only">Demo workspace{ws ? ` · ${ws.slice(3, 9)}` : ""}</span><span className="mob-only">Demo</span>
        </button>
      </div>
    </header>
  );
}

function SourceBadge() {
  const { city } = useCity();
  const stale = city?.ingest && !city.ingest.ok;
  return <span className={`badge live ${stale ? "stale" : ""}`}>Latest DUSIB report</span>;
}

function SubBar() {
  const { city, error } = useCity();
  if (error && !city) return <div className="sub-bar" role="status">DUSIB report unavailable: {error}</div>;
  if (!city) return <div className="sub-bar" aria-hidden="true">Loading the latest DUSIB report…</div>;
  const s = city.summary;
  return (
    <div className="sub-bar" role="status">
      <span>Historical report · night of <b>{dayName(city.last_night)}</b></span>
      <span className="sep" />
      <span><b>{s.reporting}</b> of {s.shelters} shelters reported</span>
      <span className="sep" />
      <span className="hide-m">Fetched from DUSIB <b>{ago(city.fetched_at)}</b> ({dateTime(city.fetched_at)})</span>
      {city.ingest && !city.ingest.ok && (
        <span style={{ color: "var(--earlier)", fontWeight: 600 }}>The last fetch failed; showing the previous report.</span>
      )}
    </div>
  );
}

function MobileTabs() {
  return (
    <nav className="ptabs" aria-label="Main">
      {TABS.map((t) => (
        <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => `ptab ${isActive ? "active" : ""}`}>
          <Icon name={t.icon} size={20} />
          {t.label}
        </NavLink>
      ))}
    </nav>
  );
}

export default function App() {
  const loc = useLocation();
  const hasCta = loc.pathname === "/new" || loc.pathname === "/new/options";
  useEffect(() => {
    document.getElementById("main")?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [loc.pathname]);
  return (
    <CityProvider>
      <div className={`app ${hasCta ? "has-cta" : ""}`}>
        <Nav />
        <SubBar />
        <main id="main" className="main" tabIndex={-1}>
          <Routes>
            <Route path="/" element={<CityPage />} />
            <Route path="/insights" element={<Suspense fallback={<Loading label="Opening shelter intelligence…" />}><InsightsPage /></Suspense>} />
            <Route path="/allocation" element={<Suspense fallback={<Loading label="Opening allocation explorer…" />}><AllocationPage /></Suspense>} />
            <Route path="/new" element={<IntakePage />} />
            <Route path="/new/options" element={<OptionsPage />} />
            <Route path="/referrals" element={<ReferralsPage />} />
            <Route path="/referrals/:id" element={<ReferralPage />} />
            <Route path="/caretaker" element={<CaretakerPage />} />
            <Route path="/about" element={<AboutPage />} />
            <Route path="*" element={<div className="l-page"><h1 className="t">Page not found</h1><NavLink to="/">Go to Tonight in Delhi</NavLink></div>} />
          </Routes>
        </main>
        <MobileTabs />
      </div>
    </CityProvider>
  );
}
