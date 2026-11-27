import { useQuery } from "@tanstack/react-query";
import {
  Activity, AlertTriangle, ArrowRight, CheckCircle2, ClipboardCheck, Clock, FilePlus2, Landmark, LifeBuoy, Package,
  Siren, Undo2, UserPlus, Workflow,
} from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { ApprovalView, EscalationRow, MetricsSummary, Page, RefundRow, RunSummary } from "../api/types";
import { useAuth } from "../auth";
import { ErrorAlert } from "../components/errors";
import { RunsChart } from "../components/RunsChart";
import { ButtonLink, Card, EmptyState, LoadingRows, Money, PageHeader, StatCard, StatusPill, When } from "../components/ui";
import { useManualPayouts } from "../lib/config";
import { firstName, label } from "../lib/format";

function greeting(): string {
  const hour = Number(new Intl.DateTimeFormat("en-IN", { hour: "numeric", hourCycle: "h23", timeZone: "Asia/Kolkata" }).format(new Date()));
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

function sum(rows: { count?: unknown }[], where: (r: Record<string, unknown>) => boolean = () => true): number {
  return rows.filter((r) => where(r as Record<string, unknown>)).reduce((n, r) => n + Number(r.count ?? 0), 0);
}

export function runTitle(r: RunSummary): string {
  const text = r.request_text.trim();
  if (r.system_config === "direct") return label(text);
  return text.length > 90 ? `${text.slice(0, 88)}…` : text;
}

export function Overview() {
  const { user } = useAuth();
  const auditor = Boolean(user?.permissions.includes("audit.read"));
  const canDomain = ["sales.read", "support.read", "finance.read"].some((p) => user?.permissions.includes(p));
  const approvals = useQuery({ queryKey: ["approvals", "pending"], queryFn: () => api.get<ApprovalView[]>("/approvals?status=pending") });
  const escalations = useQuery({
    queryKey: ["/escalations", "overview"], enabled: canDomain,
    queryFn: () => api.get<Page<EscalationRow>>("/escalations?status=open&limit=50"),
  });
  const manual = useManualPayouts();
  const payer = Boolean(user?.permissions.includes("refund.process") && user.permissions.includes("finance.read"));
  const payouts = useQuery({
    queryKey: ["/finance/refunds", "payouts", "overview"], enabled: manual && payer,
    queryFn: () => api.get<Page<RefundRow>>("/finance/refunds?due=true&limit=20"),
  });
  const due = manual && payer ? payouts.data?.items ?? [] : [];
  const runs = useQuery({ queryKey: ["runs", "recent"], queryFn: () => api.get<Page<RunSummary>>("/workflow-runs?limit=8") });
  const metrics = useQuery({ queryKey: ["metrics"], enabled: auditor, queryFn: () => api.get<MetricsSummary>("/metrics/summary") });

  const myQueue = (escalations.data?.items ?? []).filter((e) =>
    e.assigned_role === user?.role || user?.permissions.includes("escalation.resolve"));
  const m = metrics.data;
  const runs14 = (m?.runs_by_day ?? []).reduce((n, r) => n + Number(r.n ?? 0), 0);
  const completed14 = (m?.runs_by_day ?? []).filter((r) => r.status === "completed").reduce((n, r) => n + Number(r.n ?? 0), 0);
  const dead = m ? sum(m.outbox, (r) => r.status === "dead") : 0;
  const can = (p: string) => Boolean(user?.permissions.includes(p));
  // The business day the server works in (its clock), so the header matches the data shown.
  const today = m?.business_today ? new Date(`${m.business_today}T12:00:00+05:30`) : new Date();

  const quick = [
    { to: "/tasks?action=ticket", label: "Open a ticket", icon: LifeBuoy, ok: can("ticket.create") },
    { to: "/tasks?action=refund", label: "Request a refund", icon: Undo2, ok: can("refund.request") },
    { to: "/tasks?action=lead", label: "New lead", icon: UserPlus, ok: can("lead.create") },
    { to: "/tasks?action=payment", label: "Record a payment", icon: FilePlus2, ok: can("payment.record") },
    { to: "/catalog?new=1", label: "Add a product", icon: Package, ok: can("catalog.manage") },
  ].filter((q) => q.ok);

  return (
    <>
      <PageHeader
        title={`${greeting()}, ${firstName(user?.display_name)}`}
        description={new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata" }).format(today)}
        actions={quick.slice(0, 2).map((q) => <ButtonLink key={q.to} to={q.to} icon={q.icon}>{q.label}</ButtonLink>)}
      />

      <div className="stats">
        <StatCard icon={ClipboardCheck} tone="brand" label="Approvals waiting" to="/approvals"
          value={approvals.isPending ? "…" : approvals.data?.length ?? "—"} note="For your role to decide" />
        {manual && payer && (
          <StatCard icon={Landmark} tone={due.length ? "warning" : "success"} label="Payouts to make" to="/finance?tab=refunds&filter=due"
            value={payouts.isPending ? "…" : due.length} note="Approved refunds to pay from the bank" />
        )}
        {canDomain && (
          <StatCard icon={Siren} tone={myQueue.length ? "warning" : "success"} label="Escalations" to="/escalations"
            value={escalations.isPending ? "…" : myQueue.length} note="Open in your queue" />
        )}
        {auditor ? (
          <>
            <StatCard icon={Activity} tone="info" label="Requests, 14 days" to="/runs" value={metrics.isPending ? "…" : runs14}
              note="Free text and form actions" />
            <StatCard icon={CheckCircle2} tone={dead ? "warning" : "success"} label="Completion rate"
              value={metrics.isPending ? "…" : runs14 ? `${Math.round((completed14 / runs14) * 100)}%` : "—"}
              note={dead ? `${dead} undelivered event${dead === 1 ? "" : "s"}: see the runbook` : `${completed14} of ${runs14} completed`} />
          </>
        ) : (
          <StatCard icon={Workflow} tone="info" label="Your recent activity" to="/runs" value={runs.data?.items.length ?? "…"} note="Latest requests you started" />
        )}
      </div>

      {auditor && (
        <Card title="Activity, last 14 days" hint="Every request and form action, by outcome" className="chart-card">
          {metrics.isPending ? <LoadingRows rows={4} /> : metrics.isError ? <ErrorAlert error={metrics.error} onRetry={() => void metrics.refetch()} />
            : <RunsChart rows={(m?.runs_by_day ?? []) as { day: string; status: string; n: number }[]} today={m?.business_today} />}
        </Card>
      )}

      <div className="grid-2" style={{ marginTop: 16, alignItems: "start" }}>
        <Card title="Waiting for you" actions={<Link to="/approvals" className="small">All approvals</Link>} bodyless>
          {approvals.isPending ? <LoadingRows rows={3} /> : approvals.isError ? <div className="card-body"><ErrorAlert error={approvals.error} /></div>
            : (approvals.data.length === 0 && myQueue.length === 0 && due.length === 0) ? (
              <EmptyState icon={CheckCircle2} title="You're all caught up">Nothing needs your decision right now.</EmptyState>
            ) : (
              <ul className="list">
                {approvals.data.slice(0, 5).map((a) => (
                  <li key={a.id} className="list-item">
                    <div className="item-icon brand"><ClipboardCheck aria-hidden="true" /></div>
                    <div className="grow">
                      <Link to="/approvals" className="title">{a.subject ?? label(a.action_type)}</Link>
                      <div className="meta">{label(a.action_type)} · asked by {a.requested_by_name ?? "a workflow"} · expires <When at={a.expires_at} /></div>
                    </div>
                    <Money value={a.amount} className="strong" />
                  </li>
                ))}
                {due.slice(0, 4).map((r) => (
                  <li key={`p${r.id}`} className="list-item">
                    <div className="item-icon warning"><Landmark aria-hidden="true" /></div>
                    <div className="grow">
                      <Link to={`/finance?tab=refunds&open=${r.refund_number}`} className="title">Pay refund {r.refund_number} to {r.company}</Link>
                      <div className="meta">Approved · pay from the bank, then record the UTR · requested <When at={r.created_at} /></div>
                    </div>
                    <Money value={r.amount} className="strong" />
                  </li>
                ))}
                {due.length > 4 && (
                  <li className="list-item"><Link to="/finance?tab=refunds&filter=due" className="small">All {due.length} payouts to make</Link></li>
                )}
                {myQueue.slice(0, 4).map((e) => (
                  <li key={`e${e.id}`} className="list-item">
                    <div className="item-icon warning"><AlertTriangle aria-hidden="true" /></div>
                    <div className="grow">
                      <Link to="/escalations" className="title">{label(e.reason_code)}: {e.entity_type.replaceAll("_", " ")} {e.entity_id}</Link>
                      <div className="meta">For {label(e.assigned_role)} · opened <When at={e.created_at} /></div>
                    </div>
                    <StatusPill value={e.status} />
                  </li>
                ))}
              </ul>
            )}
        </Card>

        <Card title="Recent activity" actions={<Link to="/runs" className="small">View all</Link>} bodyless>
          {runs.isPending ? <LoadingRows rows={4} /> : runs.isError ? <div className="card-body"><ErrorAlert error={runs.error} onRetry={() => void runs.refetch()} /></div>
            : runs.data.items.length === 0 ? (
              <EmptyState icon={Clock} title="No activity yet" action={<ButtonLink to="/tasks" variant="primary">Start a task</ButtonLink>}>
                Requests and form actions you start appear here.
              </EmptyState>
            ) : (
              <ul className="list">
                {runs.data.items.map((r) => (
                  <li key={r.id} className="list-item">
                    <div className="grow">
                      <Link to={`/runs/${r.id}`} className="title truncate" style={{ display: "block" }}>{runTitle(r)}</Link>
                      <div className="meta">{label(r.system_config)} · <When at={r.started_at} /></div>
                    </div>
                    <StatusPill value={r.status} />
                  </li>
                ))}
              </ul>
            )}
        </Card>
      </div>

      {quick.length > 2 && (
        <Card title="Quick actions" className="quick" >
          <div className="row">
            {quick.map((q) => <ButtonLink key={q.to} to={q.to} icon={q.icon}>{q.label}</ButtonLink>)}
            <ButtonLink to="/tasks" variant="ghost" icon={ArrowRight}>All tasks</ButtonLink>
          </div>
        </Card>
      )}
    </>
  );
}
