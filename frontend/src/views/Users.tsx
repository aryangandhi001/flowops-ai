import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Lock, Plus, ShieldOff, UserCheck, UserX } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AdminUserRow } from "../api/types";
import { useAuth } from "../auth";
import { ErrorAlert } from "../components/errors";
import { Field } from "../components/forms";
import { ConfirmDialog, Dialog, Drawer, useToast } from "../components/overlays";
import { Avatar, Button, Card, EmptyState, LoadingRows, PageHeader, StatusPill, When } from "../components/ui";
import { label } from "../lib/format";

const ROLES = ["sales_rep", "sales_manager", "support_agent", "finance_analyst", "finance_manager", "admin"];

function CreateUser({ onClose }: { onClose: () => void }) {
  const client = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({ email: "", display_name: "", role: "support_agent", temporary_password: "" });
  const create = useMutation({
    mutationFn: () => api.post<AdminUserRow>("/admin/users", form),
    onSuccess: (u) => {
      void client.invalidateQueries({ queryKey: ["admin-users"] });
      toast.push({ kind: "success", title: `Created ${u.email}`, body: "Give them the temporary password directly." });
      onClose();
    },
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  return (
    <Drawer open onClose={onClose} eyebrow="Users" title="Add a user"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="create-user" loading={create.isPending}>Create user</Button></>}>
      <form id="create-user" onSubmit={(e: FormEvent) => { e.preventDefault(); create.mutate(); }} aria-label="Create user" className="stack">
        <Field label="Email">{(id) => <input id={id} type="email" value={form.email} onChange={set("email")} required />}</Field>
        <Field label="Name">{(id) => <input id={id} value={form.display_name} onChange={set("display_name")} required />}</Field>
        <Field label="Role">{(id) => <select id={id} value={form.role} onChange={set("role")}>{ROLES.map((r) => <option key={r} value={r}>{label(r)}</option>)}</select>}</Field>
        <Field label="Temporary password" hint="At least 12 characters. They must replace it at first sign-in.">
          {(id, d) => <input id={id} aria-describedby={d} type="text" autoComplete="off" minLength={12} value={form.temporary_password} onChange={set("temporary_password")} required />}
        </Field>
        {create.isError && <ErrorAlert error={create.error} />}
      </form>
    </Drawer>
  );
}

function UserActions({ row, self }: { row: AdminUserRow; self: boolean }) {
  const client = useQueryClient();
  const toast = useToast();
  const [confirm, setConfirm] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [password, setPassword] = useState("");
  const refresh = () => void client.invalidateQueries({ queryKey: ["admin-users"] });
  const update = useMutation({ mutationFn: (body: Record<string, unknown>) => api.patch<AdminUserRow>(`/admin/users/${row.id}`, body), onSuccess: () => { refresh(); setConfirm(false); } });
  const reset = useMutation({
    mutationFn: (temporary_password: string) => api.post<AdminUserRow>(`/admin/users/${row.id}/reset-password`, { temporary_password }),
    onSuccess: () => { refresh(); setResetting(false); setPassword(""); toast.push({ kind: "success", title: `Password reset for ${row.email}`, body: "They are signed out everywhere and must choose a new password." }); },
  });
  const unlock = useMutation({ mutationFn: () => api.post<AdminUserRow>(`/admin/users/${row.id}/unlock`), onSuccess: refresh });
  const [resettingMfa, setResettingMfa] = useState(false);
  const resetMfa = useMutation({
    mutationFn: () => api.post<AdminUserRow>(`/admin/users/${row.id}/reset-mfa`),
    onSuccess: () => { refresh(); setResettingMfa(false); toast.push({ kind: "success", title: `Two-step sign-in reset for ${row.email}`, body: "They are signed out everywhere and set it up again at next sign-in." }); },
  });
  const error = update.error ?? unlock.error ?? resetMfa.error;
  return (
    <div className="stack-sm">
      <div className="row">
        <select className="select select-sm" style={{ width: 170 }} aria-label={`Role of ${row.email}`} value={row.role} disabled={self || update.isPending}
          onChange={(e) => update.mutate({ role: e.target.value })}>
          {ROLES.map((r) => <option key={r} value={r}>{label(r)}</option>)}
        </select>
        <Button size="sm" variant="secondary" icon={KeyRound} onClick={() => setResetting(true)}>Reset password</Button>
        {row.locked_until && <Button size="sm" variant="secondary" icon={Lock} onClick={() => unlock.mutate()}>Unlock</Button>}
        {row.mfa_enabled && !self && <Button size="sm" variant="secondary" icon={ShieldOff} onClick={() => setResettingMfa(true)}>Reset two-step</Button>}
        {!self && <Button size="sm" variant={row.is_active ? "ghost" : "secondary"} icon={row.is_active ? UserX : UserCheck} onClick={() => (row.is_active ? setConfirm(true) : update.mutate({ is_active: true }))}>
          {row.is_active ? "Deactivate" : "Reactivate"}
        </Button>}
      </div>
      {error && <ErrorAlert error={error} compact />}
      <ConfirmDialog open={confirm} onClose={() => setConfirm(false)} onConfirm={() => update.mutate({ is_active: false })} danger loading={update.isPending}
        title={`Deactivate ${row.display_name}?`} confirmLabel="Deactivate">
        They are signed out at once and can't sign in again until reactivated. Their history stays.
      </ConfirmDialog>
      <ConfirmDialog open={resettingMfa} onClose={() => setResettingMfa(false)} onConfirm={() => resetMfa.mutate()} danger loading={resetMfa.isPending}
        title={`Reset two-step sign-in for ${row.display_name}?`} confirmLabel="Reset two-step sign-in">
        Use this when they lost their phone and their recovery codes. They are signed out everywhere{row.mfa_required ? " and must set it up again at their next sign-in" : ""}. Check it is really them before you do this.
      </ConfirmDialog>
      <Dialog open={resetting} onClose={() => setResetting(false)} title={`Reset password for ${row.display_name}`}>
        <form className="stack" style={{ marginTop: 16 }} onSubmit={(e) => { e.preventDefault(); reset.mutate(password); }}>
          <Field label="Temporary password" hint="At least 12 characters. Give it to them directly; they must change it at sign-in.">
            {(id, d) => <input id={id} aria-describedby={d} autoComplete="off" minLength={12} required value={password} onChange={(e) => setPassword(e.target.value)} data-autofocus />}
          </Field>
          {reset.isError && <ErrorAlert error={reset.error} />}
          <div className="form-actions"><Button variant="secondary" type="button" onClick={() => setResetting(false)}>Cancel</Button><Button type="submit" loading={reset.isPending}>Reset password</Button></div>
        </form>
      </Dialog>
    </div>
  );
}

export function Users() {
  const { user } = useAuth();
  const [adding, setAdding] = useState(false);
  const q = useQuery({ queryKey: ["admin-users"], queryFn: () => api.get<AdminUserRow[]>("/admin/users") });
  return (
    <>
      <PageHeader title="Users" description="Accounts and roles. Deactivating a user or resetting their password signs them out at once. Every change is audited."
        actions={<Button icon={Plus} onClick={() => setAdding(true)}>Add user</Button>} />
      <Card bodyless>
        {q.isPending ? <LoadingRows /> : q.isError ? <div className="card-body"><ErrorAlert error={q.error} onRetry={() => void q.refetch()} /></div>
          : q.data.length === 0 ? <EmptyState title="No users" /> : (
            <div className="table-wrap">
              <table className="data stack-mobile">
                <thead><tr><th>User</th><th>Status</th><th>Last sign-in</th><th>Actions</th></tr></thead>
                <tbody>
                  {q.data.map((u) => (
                    <tr key={u.id}>
                      <td className="primary-cell" data-label="User">
                        <div className="row" style={{ flexWrap: "nowrap" }}><Avatar name={u.display_name} /><div><div>{u.display_name}{u.id === user?.id && <span className="subtle small"> (you)</span>}</div><div className="cell-sub">{u.email} · {label(u.role)}</div></div></div>
                      </td>
                      <td data-label="Status">
                        <div className="row">
                          <StatusPill value={u.is_active ? "active" : "inactive"} />
                          {!u.has_password && <StatusPill tone="warning">No password</StatusPill>}
                          {u.must_change_password && <StatusPill tone="info">Must change password</StatusPill>}
                          {u.locked_until && <StatusPill value="locked" />}
                          {u.mfa_enabled ? <StatusPill tone="success">Two-step on</StatusPill>
                            : u.mfa_required ? <StatusPill tone="warning">Two-step not set up</StatusPill> : null}
                        </div>
                      </td>
                      <td data-label="Last sign-in"><When at={u.last_login_at} /></td>
                      <td data-label="Actions"><UserActions row={u} self={u.id === user?.id} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>
      {adding && <CreateUser onClose={() => setAdding(false)} />}
    </>
  );
}
