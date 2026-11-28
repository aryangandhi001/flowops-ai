// Admin > System health (Phase 12, gap P7): the checks the worker alerts on, in plain words, with
// what to do. Refreshes every 30 s.
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, CircleAlert, MailX } from "lucide-react";
import { api } from "../api/client";
import type { SystemStatus } from "../api/types";
import { PageError } from "../components/errors";
import { Card, EmptyState, KeyValue, LoadingRows, PageHeader, StatusPill, When } from "../components/ui";
import { label } from "../lib/format";

export function SystemHealth() {
  const q = useQuery({ queryKey: ["admin-system"], queryFn: () => api.get<SystemStatus>("/admin/system"), refetchInterval: 30_000 });
  if (q.isPending) return <><PageHeader title="System health" /><Card><LoadingRows rows={6} /></Card></>;
  if (q.isError) return <PageError error={q.error} what="System health" />;
  const s = q.data;
  const problems = s.checks.filter((c) => !c.ok);
  return (
    <>
      <PageHeader title="System health"
        description={problems.length ? `${problems.length} thing${problems.length === 1 ? "" : "s"} need${problems.length === 1 ? "s" : ""} attention. Admins are emailed when a check starts failing and when it recovers.`
          : "Everything is working. Admins are emailed if that changes."} />
      <div className="grid-2" style={{ gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)", alignItems: "start" }}>
        <Card title="Checks" hint="Run by the worker every minute" bodyless>
          <ul className="list">
            {s.checks.map((c) => (
              <li key={c.key} className="list-item">
                <div className={`item-icon ${c.ok ? "success" : "danger"}`}>{c.ok ? <CheckCircle2 aria-hidden="true" /> : <CircleAlert aria-hidden="true" />}</div>
                <div className="grow">
                  <div className="title">{c.label}</div>
                  <div className="meta">{c.detail}{!c.ok && c.since ? <> · failing since <When at={c.since} /></> : null}</div>
                </div>
                <StatusPill value={c.ok ? "ok" : "problem"} tone={c.ok ? "success" : "danger"}>{c.ok ? "OK" : "Problem"}</StatusPill>
              </li>
            ))}
          </ul>
        </Card>
        <div className="stack">
          <Card title="This server">
            <KeyValue items={[
              ["Version", s.version],
              ["Refund payouts", s.payout_mode === "manual" ? "Paid from the bank, UTR recorded" : label(s.payout_mode)],
              ["Email", s.email_enabled ? `On (${s.smtp_host})` : "Not configured"],
              ["Last backup", s.last_backup_at ? <When at={s.last_backup_at} /> : "None yet"],
              ["Off-site copies", s.offsite_remote ? (s.last_offsite_at ? <>Last <When at={s.last_offsite_at} /> to {s.offsite_remote}</> : `Set up (${s.offsite_remote}); none yet`) : "Not set up (RUNBOOK §16)"],
              ["Old text clean-up", s.last_retention_at ? <>Last <When at={s.last_retention_at} />{(s.retention_cleared?.runs ?? 0) > 0 ? ` (${s.retention_cleared?.runs} old requests cleared)` : ""}</> : "After the first backup"],
              ["Worker last seen", s.worker_last_seen ? <When at={s.worker_last_seen} /> : "Never"],
              ["Uptime monitor", s.healthcheck_configured ? "Pinged every minute" : "Not set up (RUNBOOK §13)"],
              ["Chat alerts", s.webhook_configured ? "Webhook on" : "Off"],
            ]} />
          </Card>
          <Card title="Emails that could not be delivered" bodyless>
            {s.dead_emails.length === 0 ? (
              <EmptyState icon={MailX} title="None">Every email was delivered or is still being retried.</EmptyState>
            ) : (
              <ul className="list">
                {s.dead_emails.map((e) => (
                  <li key={e.id} className="list-item">
                    <div className="grow">
                      <div className="title">{e.subject}</div>
                      <div className="meta">To {e.recipient_email} · <When at={e.updated_at} />{e.last_error ? ` · ${e.last_error}` : ""}</div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
