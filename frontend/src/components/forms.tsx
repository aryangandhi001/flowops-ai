// Form building blocks: labelled fields with hints and errors, a searchable picker, and the
// action hook every write uses (one idempotency key per submission, toasts, cache refresh).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { DirectActionResult } from "../api/types";
import { describeError, fieldErrors } from "../lib/errors";
import { label as labelOf } from "../lib/format";
import { useToast } from "./overlays";

export function Field({ label, hint, error, optional, children, className }: {
  label: string; hint?: ReactNode; error?: string; optional?: boolean; children: (id: string, describedBy?: string) => ReactNode;
  className?: string;
}) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  return (
    <div className={`field ${className ?? ""}`}>
      <label htmlFor={id}>{label}{optional && <span className="optional"> (optional)</span>}</label>
      {children(id, describedBy)}
      {hint && !error && <span className="hint" id={hintId}>{hint}</span>}
      {error && <span className="field-error" id={errorId}>{error}</span>}
    </div>
  );
}

export type Option = { value: string; label: string; sub?: string; meta?: Record<string, string> };

/** A searchable picker backed by an API search (e.g. products, customers, invoices). */
export function Combobox({ id, value, onChange, search, placeholder, describedBy, invalid, required }: {
  id?: string; value: Option | null; onChange: (o: Option | null) => void;
  search: (q: string) => Promise<Option[]>; placeholder?: string; describedBy?: string; invalid?: boolean; required?: boolean;
}) {
  const [text, setText] = useState(value?.label ?? "");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [debounced, setDebounced] = useState("");
  const listId = useId();
  useEffect(() => setText(value?.label ?? ""), [value]);
  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(text), 200);
    return () => window.clearTimeout(t);
  }, [text]);
  const results = useQuery({
    queryKey: ["combo", search.toString(), debounced],
    queryFn: () => search(debounced),
    enabled: open,
    staleTime: 30_000,
  });
  const options = results.data ?? [];
  function choose(o: Option) {
    onChange(o);
    setText(o.label);
    setOpen(false);
  }
  return (
    <div className="combo">
      <input
        id={id} className="input" role="combobox" aria-expanded={open} aria-controls={listId} aria-autocomplete="list"
        aria-describedby={describedBy} aria-invalid={invalid || undefined} required={required}
        value={text} placeholder={placeholder ?? "Type to search…"} autoComplete="off"
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        onChange={(e) => { setText(e.target.value); setOpen(true); setActive(0); if (value) onChange(null); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, options.length - 1)); setOpen(true); }
          if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
          if (e.key === "Enter" && open && options[active]) { e.preventDefault(); choose(options[active]!); }
          if (e.key === "Escape") setOpen(false);
        }}
      />
      {open && (
        <ul className="combo-list" id={listId} role="listbox">
          {results.isPending ? <li className="combo-empty">Searching…</li>
            : options.length === 0 ? <li className="combo-empty">No matches</li>
            : options.map((o, i) => (
              <li key={o.value} role="option" aria-selected={i === active} className="combo-option"
                onMouseDown={(e) => { e.preventDefault(); choose(o); }} onMouseEnter={() => setActive(i)}>
                <span>{o.label}</span>{o.sub && <span className="opt-sub">{o.sub}</span>}
              </li>
            ))}
        </ul>
      )}
    </div>
  );
}

/** One key per submission: the same body retried keeps its key (the API replays it); a changed
 *  body is a new submission and gets a new key. */
export function useSubmissionKey() {
  const last = useRef<{ json: string; key: string } | null>(null);
  return {
    keyFor(body: unknown): string {
      const json = JSON.stringify(body ?? {});
      if (!last.current || last.current.json !== json) last.current = { json, key: crypto.randomUUID() };
      return last.current.key;
    },
    reset() { last.current = null; },
  };
}

type ActionOptions = {
  method?: "post" | "patch";
  /** Query keys to refresh after success (prefix match). */
  invalidate?: readonly string[];
  successTitle?: (r: DirectActionResult) => string;
  onDone?: (r: DirectActionResult) => void;
  /** Show the error as a toast (default true); forms also render it inline. */
  toastErrors?: boolean;
};

/** Run a direct action (one tool through the executor) and report the outcome. */
export function useAction<B>(path: string | ((body: B) => string), options: ActionOptions = {}) {
  const client = useQueryClient();
  const toast = useToast();
  const key = useSubmissionKey();
  const mutation = useMutation({
    mutationFn: (body: B) => {
      const url = typeof path === "function" ? path(body) : path;
      const call = options.method === "patch" ? api.patch : api.post;
      return call<DirectActionResult>(url, body, { idempotencyKey: key.keyFor({ url, body }) });
    },
    onSuccess: (result) => {
      key.reset();
      for (const k of options.invalidate ?? []) void client.invalidateQueries({ queryKey: [k] });
      const waiting = result.status === "approval_required";
      toast.push({
        kind: waiting ? "info" : "success",
        title: waiting ? "Sent for approval" : options.successTitle?.(result) ?? `${labelOf(result.tool)}: done`,
        body: <Link to={`/runs/${result.run_id}`}>View the record of this action</Link>,
      });
      options.onDone?.(result);
    },
    onError: (error) => {
      if (options.toastErrors === false) return;
      const info = describeError(error);
      toast.push({ kind: "error", title: info.title, body: info.message });
    },
  });
  return { ...mutation, fieldErrors: fieldErrors(mutation.error) };
}

export function isApiError(e: unknown, status?: number): e is ApiError {
  return e instanceof ApiError && (status === undefined || e.status === status);
}
