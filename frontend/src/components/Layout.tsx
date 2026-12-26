import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  Activity,
  BrainCircuit,
  CalendarRange,
  Database,
  LayoutDashboard,
  Menu,
  SlidersHorizontal,
  TrendingUp,
  UserMinus,
  Users,
  X,
} from "lucide-react";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true, hint: "KPIs & retail trends" },
  { to: "/forecast", label: "Demand Forecast", icon: TrendingUp, hint: "8-week revenue outlook" },
  { to: "/segments", label: "Customer Segments", icon: Users, hint: "RFM + K-Means" },
  { to: "/churn-clv", label: "Churn & CLV", icon: UserMinus, hint: "Risk scores & value" },
  { to: "/simulator", label: "Decision Simulator", icon: SlidersHorizontal, hint: "Pricing & targeting" },
  { to: "/insights", label: "Model Insights", icon: BrainCircuit, hint: "Validation & methods" },
];

const TITLES: Record<string, { title: string; subtitle: string }> = {
  "/": { title: "Overview", subtitle: "Business performance across 2 years of retail transactions" },
  "/forecast": { title: "Demand Forecast", subtitle: "Weekly revenue outlook with backtested accuracy and 80% prediction bands" },
  "/segments": { title: "Customer Segments", subtitle: "Behavioural segmentation from recency, frequency and spend" },
  "/churn-clv": { title: "Churn & Customer Lifetime Value", subtitle: "Predicted churn risk, future-12-month spend, and prioritised retention targets" },
  "/simulator": { title: "Decision Simulator", subtitle: "What-if analysis for pricing decisions and retention campaigns" },
  "/insights": { title: "Model Insights", subtitle: "How the models were built, validated and where their limits are" },
};

export default function Layout() {
  const loc = useLocation();
  const [open, setOpen] = useState(false);
  const meta = TITLES[loc.pathname] ?? { title: "RetailPulse", subtitle: "" };

  useEffect(() => {
    setOpen(false);
    window.scrollTo({ top: 0 });
  }, [loc.pathname]);

  return (
    <div className={`app-shell ${open ? "nav-open" : ""}`}>
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">
            <Activity size={20} strokeWidth={2.4} />
          </div>
          <div>
            <div className="brand-name">RetailPulse</div>
            <div className="brand-sub">Retail Analytics Platform</div>
          </div>
          <button className="icon-btn sidebar-close" onClick={() => setOpen(false)} aria-label="Close navigation">
            <X size={18} />
          </button>
        </div>

        <nav className="nav">
          <div className="nav-section">Workspace</div>
          {NAV.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}
              >
                <Icon size={18} />
                <span className="nav-text">
                  <span className="nav-label">{item.label}</span>
                  <span className="nav-hint">{item.hint}</span>
                </span>
              </NavLink>
            );
          })}
        </nav>

        <div className="sidebar-foot">
          <div className="src-card">
            <div className="src-row">
              <Database size={14} />
              <span>Data source</span>
            </div>
            <div className="src-name">UCI Online Retail II</div>
            <div className="src-meta">
              <CalendarRange size={12} /> Dec 2009 – Dec 2011 · 1.0M clean lines
            </div>
          </div>
          <div className="sidebar-version">RetailPulse v1.0 · Business Analytics project</div>
        </div>
      </aside>

      <div className="nav-backdrop" onClick={() => setOpen(false)} />

      <div className="main">
        <header className="topbar">
          <div className="topbar-left">
            <button className="icon-btn menu-btn" onClick={() => setOpen(true)} aria-label="Open navigation">
              <Menu size={20} />
            </button>
            <div>
              <h1 className="page-title">{meta.title}</h1>
              <p className="page-subtitle">{meta.subtitle}</p>
            </div>
          </div>
          <div className="topbar-right">
            <span className="live-pill">
              <span className="live-dot" /> Models trained · snapshot current
            </span>
          </div>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
