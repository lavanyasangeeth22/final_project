import { useState } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AlertTriangle, Loader2, RefreshCw } from "lucide-react";
import Layout, { BrandMark } from "./components/Layout";
import AuthScreen from "./components/AuthScreen";
import ResetPasswordScreen from "./components/ResetPasswordScreen";
import InviteScreen from "./components/InviteScreen";
import { AuthProvider, useAuth } from "./auth";
import { WorkspaceProvider } from "./workspace";
import OverviewPage from "./pages/Overview";
import ForecastPage from "./pages/Forecast";
import SegmentsPage from "./pages/Segments";
import ChurnClvPage from "./pages/ChurnClv";
import SimulatorPage from "./pages/Simulator";
import InsightsPage from "./pages/Insights";

function AuthSplash({ label, error, onRetry }: { label?: string; error?: string | null; onRetry?: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  return (
    <div className="auth-shell">
      <div className="auth-orb auth-orb-a" aria-hidden="true" />
      <div className="auth-orb auth-orb-b" aria-hidden="true" />
      <main className={`auth-card auth-card-slim ${error ? "has-error" : ""}`} role="status" aria-live="polite">
        <span className="auth-splash-mark">
          <BrandMark />
        </span>
        <strong className="auth-splash-brand">RetailPulse</strong>
        {error ? (
          <>
            <p className="auth-splash-error" role="alert">
              <AlertTriangle size={15} aria-hidden="true" /> {error}
            </p>
            {onRetry && (
              <button
                type="button"
                className="btn btn-accent"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await onRetry();
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {busy ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />} Try again
              </button>
            )}
          </>
        ) : (
          <p className="auth-splash-text">
            <Loader2 size={15} className="spin" aria-hidden="true" /> {label ?? "Checking your session…"}
          </p>
        )}
      </main>
    </div>
  );
}

function AppGate() {
  const auth = useAuth();
  const location = useLocation();

  /* Password reset links point here (Supabase recovery redirect); render before the
     auth gate so the recovery tokens can be exchanged for a session. */
  if (/^\/(auth\/)?reset-password\/?$/.test(location.pathname)) return <ResetPasswordScreen />;

  if (auth.loading) return <AuthSplash label="Checking your session…" />;
  if (auth.loadError) return <AuthSplash error={auth.loadError} onRetry={auth.refresh} />;

  const demoMode = auth.authRequired && !auth.authenticated && auth.demoPreview;
  if (auth.authRequired && !auth.authenticated && !demoMode) return <AuthScreen />;

  const identity = auth.authenticated ? auth.user?.id ?? "user" : "anon";
  return (
    <WorkspaceProvider key={`${auth.epoch}:${identity}:${demoMode ? "demo" : "app"}`} readOnlyDemo={demoMode}>
      <Routes>
        <Route path="/invite/:token" element={<InviteScreen />} />
        <Route element={<Layout />}>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/forecast" element={<ForecastPage />} />
          <Route path="/segments" element={<SegmentsPage />} />
          <Route path="/churn-clv" element={<ChurnClvPage />} />
          <Route path="/simulator" element={<SimulatorPage />} />
          <Route path="/insights" element={<InsightsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </WorkspaceProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppGate />
      </AuthProvider>
    </BrowserRouter>
  );
}
