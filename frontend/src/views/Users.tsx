import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AdminUserRow } from "../api/types";
import { useAuth } from "../auth";
import { Empty, ErrorBox, Loading, Status, When } from "../components/states";

const ROLES = ["sales_rep", "sales_manager", "support_agent", "finance_analyst", "finance_manager", "admin"];

function CreateUser() {
  const client = useQueryClient();
  const [form, setForm] = useState({ email: "", display_name: "", role: "support_agent", temporary_password: "" });
  const create = useMutation({
    mutationFn: () => api.post<AdminUserRow>("/admin/users", form),
    onSuccess: () => {
      setForm({ email: "", display_name: "", role: "support_agent", temporary_password: "" });
      void client.invalidateQueries({ queryKey: ["admin-users"] });
    },
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
  }
  return (
    <form onSubmit={submit} aria-label="Create user">
      <h3>Add a user</h3>
      <div className="grid2">
        <label>Email<input type="email" value={form.email} onChange={set("email")} required /></label>
        <label>Name<input value={form.display_name} onChange={set("display_name")} required /></label>
        <label>
          Role
          <select value={form.role} onChange={set("role")}>
            {ROLES.map((r) => <option key={r} value={r}>{r.replaceAll("_", " ")}</option>)}
          </select>
        </label>
        <label>
          Temporary password
          <input type="text" autoComplete="off" minLength={12} value={form.temporary_password}
            onChange={set("temporary_password")} required />
        </label>
      </div>
      <p className="muted small">Give the temporary password to the person directly; they must change it at first sign-in.</p>
      <button disabled={create.isPending}>Create user</button>
      {create.isSuccess && <p className="decided" role="status">Created {create.data.email}.</p>}
      {create.isError && <ErrorBox error={create.error} />}
    </form>
  );
}

function UserActions({ row, self }: { row: AdminUserRow; self: boolean }) {
  const client = useQueryClient();
  const refresh = () => void client.invalidateQueries({ queryKey: ["admin-users"] });
  const update = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.patch<AdminUserRow>(`/admin/users/${row.id}`, body),
    onSuccess: refresh,
  });
  const reset = useMutation({
    mutationFn: (temporary_password: string) =>
      api.post<AdminUserRow>(`/admin/users/${row.id}/reset-password`, { temporary_password }),
    onSuccess: refresh,
  });
  const unlock = useMutation({ mutationFn: () => api.post<AdminUserRow>(`/admin/users/${row.id}/unlock`), onSuccess: refresh });
  const error = update.error ?? reset.error ?? unlock.error;
  return (
    <div>
      <div className="actions">
        <select aria-label={`Role of ${row.email}`} value={row.role} disabled={self || update.isPending}
          onChange={(e) => update.mutate({ role: e.target.value })}>
          {ROLES.map((r) => <option key={r} value={r}>{r.replaceAll("_", " ")}</option>)}
        </select>
        {!self && (
          <button className={row.is_active ? "danger" : "secondary"} disabled={update.isPending}
            onClick={() => update.mutate({ is_active: !row.is_active })}>
            {row.is_active ? "Deactivate" : "Reactivate"}
          </button>
        )}
        <button className="secondary" disabled={reset.isPending} onClick={() => {
          const pw = window.prompt(`Temporary password for ${row.email} (12+ characters):`);
          if (pw) reset.mutate(pw);
        }}>Reset password</button>
        {row.locked_until && <button className="secondary" onClick={() => unlock.mutate()}>Unlock</button>}
      </div>
      {error && <ErrorBox error={error} />}
    </div>
  );
}

export function Users() {
  const { user } = useAuth();
  const q = useQuery({ queryKey: ["admin-users"], queryFn: () => api.get<AdminUserRow[]>("/admin/users") });
  return (
    <section>
      <h2>Users</h2>
      <p className="muted">Accounts and roles. Deactivating a user or resetting their password signs them out at once. Every change is audited.</p>
      <CreateUser />
      {q.isPending ? <Loading /> : q.isError ? <ErrorBox error={q.error} /> : q.data.length === 0 ? <Empty>No users.</Empty> : (
        <table>
          <thead><tr><th>User</th><th>Status</th><th>Last sign-in</th><th>Actions</th></tr></thead>
          <tbody>
            {q.data.map((u) => (
              <tr key={u.id}>
                <td><strong>{u.display_name}</strong><div className="muted">{u.email}</div></td>
                <td>
                  <Status value={u.is_active ? "active" : "inactive"} />{" "}
                  {!u.has_password && <span className="badge">no password</span>}{" "}
                  {u.must_change_password && <span className="badge">must change password</span>}{" "}
                  {u.locked_until && <span className="badge badge-failed">locked</span>}
                </td>
                <td><When at={u.last_login_at} /></td>
                <td><UserActions row={u} self={u.id === user?.id} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
