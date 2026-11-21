import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth";

const NAV: { to: string; label: string; needs?: string }[] = [
  { to: "/", label: "Overview" },
  { to: "/new", label: "New task" },
  { to: "/runs", label: "Runs" },
  { to: "/approvals", label: "Approvals" },
  { to: "/sales", label: "Sales", needs: "sales.read" },
  { to: "/support", label: "Support", needs: "support.read" },
  { to: "/finance", label: "Finance", needs: "finance.read" },
  { to: "/escalations", label: "Escalations" },
  { to: "/audit", label: "Audit", needs: "audit.read" },
  { to: "/benchmark", label: "Benchmark" },
];

export function Layout() {
  const { user, logout } = useAuth();
  const can = (p?: string) => !p || Boolean(user?.permissions.includes(p));
  return (
    <div className="shell">
      <aside>
        <h1>FlowOps AI</h1>
        <nav>
          {NAV.filter((n) => can(n.needs)).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"}>{n.label}</NavLink>
          ))}
        </nav>
        <div className="who">
          <div>{user?.display_name}</div>
          <div className="muted">{user?.role.replaceAll("_", " ")}</div>
          <button className="link" onClick={logout}>Sign out</button>
          <p className="dev-note">Development sign-in (no passwords). Not production auth.</p>
        </div>
      </aside>
      <main>
        <Outlet />
      </main>
    </div>
  );
}
