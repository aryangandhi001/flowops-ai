// The frame around every signed-in page: navy sidebar (grouped, with live counts), top bar with
// search and "New", the user menu, offline banner and toasts.
import { useQuery } from "@tanstack/react-query";
import {
  Building2, ChevronUp, ClipboardCheck, FlaskConical, HeartPulse, KeyRound, LayoutDashboard, LifeBuoy, ListChecks,
  LogOut, Menu, Package, Plus, Receipt, ScrollText, Siren, TrendingUp, Users, Workflow, type LucideIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { ApprovalView, EscalationRow, Page, RefundRow } from "../api/types";
import { useAuth } from "../auth";
import { useAuthConfig } from "../lib/config";
import { label, timeUntil } from "../lib/format";
import { OfflineBanner } from "./errors";
import { GlobalSearch } from "./GlobalSearch";
import { Avatar, Button } from "./ui";

type Item = { to: string; label: string; icon: LucideIcon; needs?: string; count?: "approvals" | "escalations" | "payouts" };
const GROUPS: { label: string; items: Item[] }[] = [
  { label: "Work", items: [
    { to: "/", label: "Overview", icon: LayoutDashboard },
    { to: "/tasks", label: "Tasks", icon: ListChecks },
    { to: "/approvals", label: "Approvals", icon: ClipboardCheck, count: "approvals" },
    { to: "/escalations", label: "Escalations", icon: Siren, count: "escalations" },
    { to: "/runs", label: "Activity", icon: Workflow },
  ] },
  { label: "Business", items: [
    { to: "/sales", label: "Sales", icon: TrendingUp, needs: "sales.read" },
    { to: "/customers", label: "Customers", icon: Building2, needs: "sales.read" },
    { to: "/catalog", label: "Catalog", icon: Package, needs: "sales.read" },
    { to: "/support", label: "Support", icon: LifeBuoy, needs: "support.read" },
    { to: "/finance", label: "Finance", icon: Receipt, needs: "finance.read", count: "payouts" },
  ] },
  { label: "Admin", items: [
    { to: "/users", label: "Users", icon: Users, needs: "user.manage" },
    { to: "/system", label: "System health", icon: HeartPulse, needs: "user.manage" },
    { to: "/audit", label: "Audit log", icon: ScrollText, needs: "audit.read" },
    { to: "/benchmark", label: "Benchmark", icon: FlaskConical, needs: "audit.read" },
  ] },
];

function useCounts(enabled: boolean, payoutsEnabled: boolean) {
  const approvals = useQuery({
    queryKey: ["approvals", "count"], enabled, refetchInterval: 60_000,
    queryFn: () => api.get<ApprovalView[]>("/approvals?status=pending"),
  });
  const escalations = useQuery({
    queryKey: ["/escalations", "count"], enabled, refetchInterval: 60_000,
    queryFn: () => api.get<Page<EscalationRow>>("/escalations?status=open&limit=100"),
  });
  // Manual payout mode: approved refunds still to be paid from the bank (for people who pay them).
  const payouts = useQuery({
    queryKey: ["/finance/refunds", "payouts", "count"], enabled: enabled && payoutsEnabled, refetchInterval: 60_000,
    queryFn: () => api.get<Page<RefundRow>>("/finance/refunds?due=true&limit=100"),
  });
  return {
    approvals: approvals.data?.length ?? 0, escalations: escalations.data?.items.length ?? 0,
    payouts: payoutsEnabled ? payouts.data?.items.length ?? 0 : 0,
  };
}

/** On the public demo: who you are and when everything visitors did is deleted. */
function DemoBanner({ resetsAt }: { resetsAt?: string }) {
  return (
    <div className="banner demo" role="status">
      <strong>Public demo.</strong> You are a guest in a sample company. Everything visitors do is deleted when the sample data is restored{resetsAt ? ` ${timeUntil(resetsAt)}` : ""}.
    </div>
  );
}

export function AppShell() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [navOpen, setNavOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const config = useAuthConfig();
  const payer = Boolean(user?.permissions.includes("refund.process") && user.permissions.includes("finance.read"));
  const counts = useCounts(Boolean(user), payer && config.data?.payout_mode === "manual");
  useEffect(() => { setNavOpen(false); setMenuOpen(false); }, [location.pathname]);
  const can = (p?: string) => !p || Boolean(user?.permissions.includes(p));
  const canDomain = ["sales.read", "support.read", "finance.read"].some((p) => can(p));
  const guest = user?.role === "guest";

  return (
    <div className={`shell ${navOpen ? "nav-open" : ""}`}>
      <a href="#main" className="skip-link">Skip to content</a>
      <aside className="sidebar" aria-label="Main navigation">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">F</div>
          <div className="brand-text">
            <div className="brand-name">FlowOps</div>
            <div className="brand-sub">Operations workspace</div>
          </div>
        </div>
        <nav>
          {GROUPS.map((g) => {
            const items = g.items.filter((i) => can(i.needs) && (i.to !== "/escalations" || canDomain));
            if (!items.length) return null;
            return (
              <div className="nav-group" key={g.label}>
                <div className="nav-group-label">{g.label}</div>
                {items.map((i) => {
                  const n = i.count ? counts[i.count] : 0;
                  return (
                    <NavLink key={i.to} to={i.to} end={i.to === "/"} className="nav-link" title={i.label}>
                      <i.icon aria-hidden="true" />
                      <span className="nav-label">{i.label}</span>
                      {n > 0 && <span className={`nav-count ${i.count === "escalations" ? "warn" : ""}`} aria-label={i.count === "payouts" ? `${n} payout${n === 1 ? "" : "s"} to make` : `${n} waiting`}>{n > 99 ? "99+" : n}</span>}
                    </NavLink>
                  );
                })}
              </div>
            );
          })}
        </nav>
        <div className="sidebar-footer">
          {menuOpen && (
            <div className="user-menu" role="menu">
              {!guest && <NavLink to="/account" role="menuitem"><KeyRound aria-hidden="true" />Password and sign-in</NavLink>}
              <button role="menuitem" onClick={() => void logout()}><LogOut aria-hidden="true" />{guest ? "Leave the demo" : "Sign out"}</button>
              {config.data?.version && <div className="version">FlowOps {config.data.version}</div>}
            </div>
          )}
          <button className="user-chip" aria-expanded={menuOpen} aria-haspopup="menu" onClick={() => setMenuOpen(!menuOpen)}>
            <Avatar name={user?.display_name} />
            <span className="who" style={{ flex: 1, minWidth: 0 }}>
              <span className="user-name truncate" style={{ display: "block" }}>{user?.display_name}</span>
              <span className="user-role">{label(user?.role)}</span>
            </span>
            <ChevronUp className="who" size={16} aria-hidden="true" style={{ transform: menuOpen ? "none" : "rotate(180deg)" }} />
          </button>
        </div>
      </aside>
      <div className="scrim" onClick={() => setNavOpen(false)} aria-hidden="true" />
      <div className="main">
        <OfflineBanner />
        {guest && <DemoBanner resetsAt={config.data?.demo?.resets_at} />}
        <header className="topbar">
          <Button className="menu-button" variant="ghost" iconOnly icon={Menu} aria-label="Open navigation" onClick={() => setNavOpen(true)} />
          {canDomain ? <GlobalSearch /> : <div />}
          <div className="topbar-spacer" />
          <Button icon={Plus} onClick={() => navigate("/tasks")}>New</Button>
        </header>
        <main id="main" className="content" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}

