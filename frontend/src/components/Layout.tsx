import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  BrainCircuit,
  CalendarRange,
  Database,
  LayoutDashboard,
  Menu,
  SlidersHorizontal,
  Sparkles,
  TrendingUp,
  UserMinus,
  Users,
  X,
} from "lucide-react";
import Assistant from "./Assistant";

const NAV = [
  { to: "/", label: "Overview", short: "Overview", icon: LayoutDashboard, end: true },
  { to: "/forecast", label: "Demand Forecast", short: "Forecast", icon: TrendingUp },
  { to: "/segments", label: "Customer Segments", short: "Segments", icon: Users },
  { to: "/churn-clv", label: "Churn & CLV", short: "Churn & CLV", icon: UserMinus },
  { to: "/simulator", label: "Decision Simulator", short: "Simulator", icon: SlidersHorizontal },
  { to: "/insights", label: "Model Insights", short: "Insights", icon: BrainCircuit },
];

const TITLES: Record<string, { title: string; subtitle: string }> = {
  "/": { title: "Overview", subtitle: "Business performance across 2 years of retail transactions" },
  "/forecast": { title: "Demand Forecast", subtitle: "Weekly revenue outlook with backtested accuracy and 80% prediction bands" },
  "/segments": { title: "Customer Segments", subtitle: "Behavioural segmentation from recency, frequency and spend" },
  "/churn-clv": { title: "Churn & Customer Lifetime Value", subtitle: "Predicted churn risk, future-12-month spend, and prioritised retention targets" },
  "/simulator": { title: "Decision Simulator", subtitle: "What-if analysis for pricing decisions and retention campaigns" },
  "/insights": { title: "Model Insights", subtitle: "How the models were built, validated and where their limits are" },
};

function BrandMark() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="rpGrad" x1="3" y1="3" x2="21" y2="21" gradientUnits="userSpaceOnUse">
          <stop stopColor="#4734F6" />
          <stop offset="1" stopColor="#3B82F6" />
        </linearGradient>
      </defs>
      <rect x="3" y="9" width="4.6" height="12" rx="2.3" fill="url(#rpGrad)" />
      <rect x="9.7" y="3" width="4.6" height="18" rx="2.3" fill="url(#rpGrad)" />
      <rect x="16.4" y="12" width="4.6" height="9" rx="2.3" fill="url(#rpGrad)" />
    </svg>
  );
}

export default function Layout() {
  const loc = useLocation();
  const [open, setOpen] = useState(false);
  const tabsRef = useRef<HTMLElement | null>(null);
  const meta = TITLES[loc.pathname] ?? { title: "RetailPulse", subtitle: "" };

  useEffect(() => {
    setOpen(false);
    window.scrollTo({ top: 0 });
    // keep the active pill visible when the tab strip is horizontally scrollable
    const active = tabsRef.current?.querySelector<HTMLElement>(".top-tab.active");
    if (active && tabsRef.current) {
      const strip = tabsRef.current;
      const left = active.offsetLeft - strip.clientWidth / 2 + active.clientWidth / 2;
      strip.scrollTo({ left: Math.max(0, left), behavior: "smooth" });
    }
  }, [loc.pathname]);

  return (
    <>
    <div className={`app-shell ${open ? "nav-open" : ""}`}>
      <div className="app-frame">
        <aside className="rail" aria-label="Primary navigation">
          <div className="rail-top">
            <NavLink to="/" className="rail-logo" aria-label="RetailPulse home" onClick={() => setOpen(false)}>
              <BrandMark />
              <span className="rail-brand-name">RetailPulse</span>
            </NavLink>
            <button className="rail-close" onClick={() => setOpen(false)} aria-label="Close navigation">
              <X size={17} />
            </button>
          </div>

          <nav className="rail-nav">
            {NAV.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  title={item.label}
                  aria-label={item.label}
                  className={({ isActive }) => `rail-item ${isActive ? "active" : ""}`}
                  onClick={() => setOpen(false)}
                >
                  <span className="rail-icon">
                    <Icon size={19} strokeWidth={1.9} />
                  </span>
                  <span className="rail-label">{item.label}</span>
                </NavLink>
              );
            })}
          </nav>

          <div className="rail-foot">
            <span className="rail-static" title="UCI Online Retail II · 1.0M clean lines" aria-hidden="true">
              <Database size={18} strokeWidth={1.9} />
            </span>
            <div className="rail-meta">
              <strong>UCI Online Retail II</strong>
              <span>Dec 2009 – Dec 2011 · 1.0M clean lines</span>
              <span>RetailPulse v1.0 · Business Analytics</span>
            </div>
          </div>
        </aside>

        <button className="nav-backdrop" aria-label="Close navigation" onClick={() => setOpen(false)} />

        <div className="main">
          <header className="topbar">
            <button className="menu-btn icon-btn" onClick={() => setOpen(true)} aria-label="Open navigation">
              <Menu size={19} />
            </button>

            <nav className="top-tabs" ref={tabsRef} aria-label="Pages">
              {NAV.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    className={({ isActive }) => `top-tab ${isActive ? "active" : ""}`}
                  >
                    <Icon size={15} strokeWidth={2} />
                    <span>{item.short}</span>
                  </NavLink>
                );
              })}
            </nav>

            <div className="topbar-right">
              <span className="top-pill range-pill">
                <CalendarRange size={14} /> Dec 2009 – Dec 2011
              </span>
              <span className="live-pill" title="Backend serving trained model artifacts">
                <span className="live-dot" /> Models trained · snapshot current
              </span>
              <NavLink to="/insights" className="round-btn" aria-label="Model notes & methods" title="Model notes & methods">
                <Sparkles size={17} strokeWidth={1.9} />
              </NavLink>
            </div>
          </header>

          <main className="content">
            <div className="page-head">
              <div className="page-head-text">
                <h1 className="page-title">{meta.title}</h1>
                <p className="page-subtitle">{meta.subtitle}</p>
              </div>
              <div className="page-orb" aria-hidden="true">
                <span className="orb-core" />
              </div>
            </div>
            <Outlet />
          </main>
        </div>
      </div>
    </div>
    <Assistant />
    </>
  );
}
