import { lazy, Suspense, type ReactElement } from "react";
import { Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth";
import { AppShell } from "./components/AppShell";
import { ForbiddenPage, NotFoundPage, UnavailablePage } from "./components/errors";
import { Spinner } from "./components/ui";
import { Approvals } from "./views/Approvals";
import { Catalog } from "./views/Catalog";
import { ChangePassword } from "./views/ChangePassword";
import { CompanyPage, Customers } from "./views/Customers";
import { Finance } from "./views/Finance";
import { Escalations } from "./views/Escalations";
import { Login } from "./views/Login";
import { MfaSetupRequired } from "./views/Mfa";
import { Overview } from "./views/Overview";
import { ForgotPassword, ResetPassword } from "./views/PasswordReset";
import { RunTimeline } from "./views/RunTimeline";
import { Runs } from "./views/Runs";
import { Sales } from "./views/Sales";
import { Support } from "./views/Support";
import { Tasks } from "./views/Tasks";

// Admin and audit pages most people never open: loaded when first visited, so the main bundle
// (and every user's first load) stays small.
const Audit = lazy(() => import("./views/Audit").then((m) => ({ default: m.Audit })));
const Benchmark = lazy(() => import("./views/Benchmark").then((m) => ({ default: m.Benchmark })));
const BenchmarkReport = lazy(() => import("./views/Benchmark").then((m) => ({ default: m.BenchmarkReport })));
const SystemHealth = lazy(() => import("./views/System").then((m) => ({ default: m.SystemHealth })));
const Users = lazy(() => import("./views/Users").then((m) => ({ default: m.Users })));
const later = (page: ReactElement) => <Suspense fallback={<div className="state-page"><Spinner label="Loading" /></div>}>{page}</Suspense>;

export function App() {
  const { user, loading, unavailable } = useAuth();
  const { pathname } = useLocation();
  // The emailed reset link works whether or not someone is signed in on this browser.
  if (pathname === "/reset-password") return <ResetPassword />;
  if (loading) return <div className="state-page"><Spinner label="Checking your session" /></div>;
  if (!user && unavailable) return <UnavailablePage error={unavailable} />;
  if (!user) return pathname === "/forgot-password" ? <ForgotPassword /> : <Login />;
  if (user.must_change_password) return <ChangePassword forced />;
  if (user.mfa_required && !user.mfa_enabled) return <MfaSetupRequired />;
  const can = (p: string) => user.permissions.includes(p);
  const guard = (permission: string, element: ReactElement) => (can(permission) ? element : <ForbiddenPage />);
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Overview />} />
        <Route path="tasks" element={<Tasks />} />
        <Route path="new" element={<Tasks />} />
        <Route path="runs" element={<Runs />} />
        <Route path="runs/:runId" element={<RunTimeline />} />
        <Route path="approvals" element={<Approvals />} />
        <Route path="escalations" element={<Escalations />} />
        <Route path="sales" element={guard("sales.read", <Sales />)} />
        <Route path="customers" element={guard("sales.read", <Customers />)} />
        <Route path="customers/:companyId" element={guard("sales.read", <CompanyPage />)} />
        <Route path="catalog" element={guard("sales.read", <Catalog />)} />
        <Route path="support" element={guard("support.read", <Support />)} />
        <Route path="finance" element={guard("finance.read", <Finance />)} />
        <Route path="audit" element={guard("audit.read", later(<Audit />))} />
        <Route path="benchmark" element={later(<Benchmark />)} />
        <Route path="benchmark/:reportId" element={later(<BenchmarkReport />)} />
        <Route path="users" element={guard("user.manage", later(<Users />))} />
        <Route path="system" element={guard("user.manage", later(<SystemHealth />))} />
        <Route path="account" element={<ChangePassword />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
