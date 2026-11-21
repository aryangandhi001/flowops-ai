import { Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import { Layout } from "./components/Layout";
import { Loading } from "./components/states";
import { Approvals } from "./views/Approvals";
import { Audit } from "./views/Audit";
import { Benchmark, BenchmarkReport } from "./views/Benchmark";
import { Finance, Sales, Support } from "./views/Domain";
import { Escalations } from "./views/Escalations";
import { Login } from "./views/Login";
import { NewTask } from "./views/NewTask";
import { Overview } from "./views/Overview";
import { RunTimeline } from "./views/RunTimeline";
import { Runs } from "./views/Runs";

export function App() {
  const { user, loading } = useAuth();
  if (loading) return <Loading what="Checking your session" />;
  if (!user) return <Login />;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route path="new" element={<NewTask permissions={user.permissions} />} />
        <Route path="runs" element={<Runs />} />
        <Route path="runs/:runId" element={<RunTimeline />} />
        <Route path="approvals" element={<Approvals />} />
        <Route path="sales" element={<Sales />} />
        <Route path="support" element={<Support />} />
        <Route path="finance" element={<Finance />} />
        <Route path="escalations" element={<Escalations />} />
        <Route path="audit" element={<Audit />} />
        <Route path="benchmark" element={<Benchmark />} />
        <Route path="benchmark/:reportId" element={<BenchmarkReport />} />
        <Route path="*" element={<p>Not found.</p>} />
      </Route>
    </Routes>
  );
}
