import type { ReactNode } from "react";
import type { Tier, Verdict } from "../types";
import { tierLabel } from "../format";

export function Icon({ name, size = 16, color = "currentColor" }: { name: string; size?: number; color?: string }) {
  const p = { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: color, strokeWidth: 2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };
  switch (name) {
    case "check":
      return <svg {...p}><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>;
    case "x":
      return <svg {...p}><path d="M6 6l12 12M18 6L6 18" /></svg>;
    case "ask":
      return <svg {...p}><circle cx="12" cy="12" r="9" /><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17.2v.1" /></svg>;
    case "info":
      return <svg {...p}><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 7.8v.1" /></svg>;
    case "warn":
      return <svg {...p}><path d="M12 3l10 18H2z" /><path d="M12 10v4M12 17.5v.1" /></svg>;
    case "phone":
      return <svg {...p}><path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z" /></svg>;
    case "plus":
      return <svg {...p}><path d="M12 5v14M5 12h14" /></svg>;
    case "list":
      return <svg {...p}><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01" /></svg>;
    case "city":
      return <svg {...p}><path d="M3 21h18M5 21V8l5-3v16M14 21V10l5 2v9" /></svg>;
    case "map":
      return <svg {...p}><path d="m3 5 6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16M15 5v16" /></svg>;
    case "pin":
      return <svg {...p}><path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z" /><circle cx="12" cy="9.5" r="2.5" /></svg>;
    case "clock":
      return <svg {...p}><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></svg>;
    case "sim":
      return <svg {...p} strokeDasharray="3 3"><rect x="4" y="4" width="16" height="16" rx="3" /></svg>;
    default:
      return null;
  }
}

export function Logo() {
  return (
    <svg width="28" height="28" viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="7" fill="#e8b65f" />
      <path d="M5 15l11-9 11 9M9 13v13h14V13" fill="none" stroke="#173d32" strokeWidth="2.3" strokeLinejoin="round" strokeLinecap="round" />
      <path d="M12 22c-2-4 3-7 4-10 1 4 6 6 4 10-2 3-6 3-8 0Z" fill="#173d32" />
    </svg>
  );
}

export function Evidence({ tier, over }: { tier: Tier; over?: boolean }) {
  if (over) return <span className="ev x"><i />Over capacity on last report</span>;
  const cls = tier === "A" ? "a" : tier === "B" ? "b" : "c";
  return <span className={`ev ${cls}`}><i />{tierLabel[tier]}</span>;
}

export function Fact({ verdict, children }: { verdict: Verdict; children: ReactNode }) {
  const icon = verdict === "yes" ? <Icon name="check" color="var(--ok)" /> : verdict === "no" ? <Icon name="x" color="var(--over)" /> : <Icon name="ask" color="var(--amber-deep)" />;
  return <div className={`fact ${verdict === "unknown" ? "confirm" : ""}`}>{icon}<span>{children}</span></div>;
}

export function SimTag({ children = "Simulated" }: { children?: ReactNode }) {
  return <span className="sim-tag"><Icon name="sim" size={12} />{children}</span>;
}

export function RealTag({ children }: { children: ReactNode }) {
  return <span className="real-tag"><Icon name="check" size={12} />{children}</span>;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="state" role="status" aria-live="polite">
      <div className="spinner" />
      <p>{label}</p>
    </div>
  );
}

export function ErrorState({ title = "Something went wrong", message, onRetry }: { title?: string; message: string; onRetry?: () => void }) {
  return (
    <div className="state" role="alert">
      <Icon name="warn" size={28} color="var(--over)" />
      <h2>{title}</h2>
      <p>{message}</p>
      {onRetry && <button className="btn btn-quiet" onClick={onRetry}>Try again</button>}
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="state">
      <h2>{title}</h2>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function Ring({ left, total }: { left: number; total: number }) {
  const C = 2 * Math.PI * 26;
  const frac = total > 0 ? Math.max(0, Math.min(1, left / total)) : 0;
  return (
    <svg className="ring" viewBox="0 0 64 64" aria-hidden="true">
      <circle className="bg" cx="32" cy="32" r="26" />
      <circle className={`fg ${frac < 0.2 ? "low" : ""}`} cx="32" cy="32" r="26" strokeDasharray={C} strokeDashoffset={C * (1 - frac)} />
    </svg>
  );
}
