// Shared building blocks. Every view composes these, so spacing, colour and behaviour match.
import { Inbox, type LucideIcon } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Link } from "react-router-dom";
import { formatDateTime, formatMoney, initials, label, relativeTime, toneOf, type Tone } from "../lib/format";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger" | "success";
  size?: "sm" | "md";
  icon?: LucideIcon;
  loading?: boolean;
  iconOnly?: boolean;
};

export function Button({ variant = "primary", size = "md", icon: Icon, loading, iconOnly, className, children, disabled, ...rest }: ButtonProps) {
  const classes = ["btn", `btn-${variant}`, size === "sm" ? "btn-sm" : "", iconOnly ? "btn-icon" : "", className ?? ""].join(" ").trim();
  return (
    <button className={classes} disabled={disabled || loading} aria-busy={loading || undefined} {...rest}>
      {loading ? <span className="spinner" aria-hidden="true" /> : Icon ? <Icon aria-hidden="true" /> : null}
      {children}
    </button>
  );
}

export function ButtonLink({ to, variant = "secondary", size = "md", icon: Icon, children }: {
  to: string; variant?: "primary" | "secondary" | "ghost"; size?: "sm" | "md"; icon?: LucideIcon; children: ReactNode;
}) {
  return (
    <Link to={to} className={`btn btn-${variant} ${size === "sm" ? "btn-sm" : ""}`}>
      {Icon && <Icon aria-hidden="true" />}
      {children}
    </Link>
  );
}

export function Card({ title, hint, actions, children, footer, className, bodyless, ...rest }: {
  title?: ReactNode; hint?: ReactNode; actions?: ReactNode; children?: ReactNode; footer?: ReactNode;
  className?: string; bodyless?: boolean; "aria-label"?: string;
}) {
  return (
    <section className={`card ${className ?? ""}`} aria-label={rest["aria-label"] ?? (typeof title === "string" ? title : undefined)}>
      {(title || actions) && (
        <header className="card-header">
          <div>
            {title && <h2>{title}</h2>}
            {hint && <div className="hint">{hint}</div>}
          </div>
          {actions && <div className="row">{actions}</div>}
        </header>
      )}
      {bodyless ? children : <div className="card-body">{children}</div>}
      {footer && <footer className="card-footer">{footer}</footer>}
    </section>
  );
}

export function PageHeader({ title, description, actions, breadcrumb }: {
  title: ReactNode; description?: ReactNode; actions?: ReactNode; breadcrumb?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div>
        {breadcrumb && <nav className="breadcrumb" aria-label="Breadcrumb">{breadcrumb}</nav>}
        <h1>{title}</h1>
        {description && <p className="description">{description}</p>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </header>
  );
}

export function StatusPill({ value, tone, children }: { value?: string | null; tone?: Tone; children?: ReactNode }) {
  if (!value && !children) return <span className="subtle">—</span>;
  const t = tone ?? toneOf(value);
  return <span className={`pill ${t === "neutral" ? "" : t}`}>{children ?? label(value)}</span>;
}

export function StatCard({ icon: Icon, tone = "brand", label: name, value, note, to }: {
  icon: LucideIcon; tone?: "brand" | "success" | "warning" | "danger" | "info"; label: string;
  value: ReactNode; note?: ReactNode; to?: string;
}) {
  const body = (
    <>
      <div className={`stat-icon ${tone}`}><Icon aria-hidden="true" /></div>
      <div>
        <div className="stat-label">{name}</div>
        <div className="stat-value">{value}</div>
        {note && <div className="stat-note">{note}</div>}
      </div>
    </>
  );
  return (
    <div className="card stat">
      {to ? <Link to={to} className="stat-link">{body}</Link> : body}
    </div>
  );
}

export function EmptyState({ icon: Icon = Inbox, title, children, action }: {
  icon?: LucideIcon; title: string; children?: ReactNode; action?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-icon"><Icon aria-hidden="true" /></div>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function Skeleton({ width = "100%", height = 14 }: { width?: number | string; height?: number }) {
  return <div className="skeleton" style={{ width, height }} aria-hidden="true" />;
}

export function LoadingRows({ rows = 5, label: what = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-label={what} className="stack-sm" style={{ padding: 16 }}>
      <span className="visually-hidden">{what}…</span>
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} height={18} width={`${92 - (i % 3) * 12}%`} />)}
    </div>
  );
}

export function KeyValue({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="kv">
      {items.map(([k, v], i) => (
        <div key={i} style={{ display: "contents" }}>
          <dt>{k}</dt>
          <dd>{v ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Money arrives as a string ("12500.00"); it is formatted, never parsed into a float. */
export function Money({ value, className }: { value: string | null | undefined; className?: string }) {
  if (value === null || value === undefined) return <span className="subtle">—</span>;
  return <span className={`money ${className ?? ""}`}>{formatMoney(value)}</span>;
}

/** A time shown relative ("5 min ago") with the exact IST time on hover. */
export function When({ at, exact = false }: { at: string | null | undefined; exact?: boolean }) {
  if (!at) return <span className="subtle">—</span>;
  return <time dateTime={at} title={formatDateTime(at)}>{exact ? formatDateTime(at) : relativeTime(at)}</time>;
}

export function Avatar({ name }: { name: string | null | undefined }) {
  return <span className="avatar" aria-hidden="true">{initials(name)}</span>;
}

export function Spinner({ label: what = "Loading" }: { label?: string }) {
  return <span className="loading-line" role="status"><span className="spinner" aria-hidden="true" />{what}…</span>;
}
