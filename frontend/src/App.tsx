import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { WorkspaceProvider } from "./workspace";
import OverviewPage from "./pages/Overview";
import ForecastPage from "./pages/Forecast";
import SegmentsPage from "./pages/Segments";
import ChurnClvPage from "./pages/ChurnClv";
import SimulatorPage from "./pages/Simulator";
import InsightsPage from "./pages/Insights";

export default function App() {
  return (
    <BrowserRouter>
      <WorkspaceProvider>
        <Routes>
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
    </BrowserRouter>
  );
}
