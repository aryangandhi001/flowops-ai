// Formatting for an Indian business: rupees with lakh/crore grouping, dates in IST (en-IN).
// Money arrives from the API as a string ("12500.00") and is never parsed into a float.

export const TIME_ZONE = "Asia/Kolkata";

export function formatMoney(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const [rupees = "0", paise = "00"] = value.split(".");
  const negative = rupees.startsWith("-");
  const digits = negative ? rupees.slice(1) : rupees;
  const last3 = digits.slice(-3);
  const rest = digits.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${negative ? "-" : ""}₹${rest ? `${rest},${last3}` : last3}.${paise.padEnd(2, "0").slice(0, 2)}`;
}

const dateTime = new Intl.DateTimeFormat("en-IN", {
  day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit", timeZone: TIME_ZONE,
});
const dateOnly = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: TIME_ZONE });
const dayLabel = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: TIME_ZONE });

/** "22 Nov 2026, 2:14 pm" in IST. */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : dateTime.format(d);
}

/** "22 Nov 2026". Accepts a date ("2026-11-22") or a timestamp. */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00+05:30` : iso);
  return Number.isNaN(d.getTime()) ? "—" : dateOnly.format(d);
}

export function formatDay(isoDate: string): string {
  return dayLabel.format(new Date(`${isoDate}T12:00:00+05:30`));
}

/** "just now", "5 min ago", "3 h ago", "yesterday", then the date. */
export function relativeTime(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "—";
  const then = new Date(iso);
  const seconds = Math.round((now.getTime() - then.getTime()) / 1000);
  if (Number.isNaN(seconds)) return "—";
  if (seconds < 45 && seconds > -45) return "just now";
  if (seconds < 0) return formatDateTime(iso);
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days === 1) return "yesterday";
  if (days < 7) return `${days} days ago`;
  return formatDate(iso);
}

/** "in 2 h 5 min", "in 40 min", "in under a minute": how long until a time (the demo's reset). */
export function timeUntil(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "—";
  const minutes = Math.floor((new Date(iso).getTime() - now.getTime()) / 60_000);
  if (Number.isNaN(minutes)) return "—";
  if (minutes < 1) return "in under a minute";
  if (minutes < 60) return `in ${minutes} min`;
  const rest = minutes % 60;
  return `in ${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ""}`;
}

export function initials(name: string | null | undefined): string {
  if (!name) return "?";
  const parts = name.trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1]?.[0] ?? "" : "")).toUpperCase();
}

export function firstName(name: string | null | undefined): string {
  return name?.trim().split(/\s+/)[0] ?? "";
}

/** Words for codes that people read: "awaiting_approval" -> "Awaiting approval". */
const LABELS: Record<string, string> = {
  deterministic: "Rules (A)", flowops: "FlowOps (C)", basic_llm: "Basic LLM (B)", direct: "Form",
  sales_rep: "Sales rep", sales_manager: "Sales manager", support_agent: "Support agent",
  finance_analyst: "Finance analyst", finance_manager: "Finance manager", admin: "Admin", system: "System",
  guest: "Demo guest",
  "refund.process": "Refund", "quote.discount": "Quote discount", "credit_note.issue": "Credit note",
  needs_clarification: "Needs clarification", awaiting_approval: "Awaiting approval",
  approval_required: "Approval required", policy_denied: "Policy denied", validation_failed: "Validation failed",
  verification_failed: "Verification failed", rejected_unknown_tool: "Unknown tool",
  in_progress: "In progress", pending_approval: "Pending approval", no_action_needed: "No action needed",
  cannot_fix: "Cannot fix", partially_paid: "Partially paid", bank_transfer: "Bank transfer", upi: "UPI",
  neft: "NEFT", rtgs: "RTGS", imps: "IMPS", payout_due: "Payout due", payout_overdue: "Payout overdue",
};

export function label(code: string | null | undefined): string {
  if (!code) return "—";
  if (LABELS[code]) return LABELS[code];
  const words = code.replaceAll(".", " ").replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export type Tone = "success" | "warning" | "danger" | "info" | "neutral";

const TONES: Record<string, Tone> = {};
for (const s of ["completed", "succeeded", "approved", "processed", "paid", "resolved", "reconciled", "won",
  "qualified", "accepted", "delivered", "active", "issued", "settled", "executed", "converted", "matched", "sent"])
  TONES[s] = "success";
for (const s of ["awaiting_approval", "pending", "pending_approval", "approval_required", "needs_clarification",
  "open", "acknowledged", "draft", "partially_paid", "prospecting", "quoted", "new", "requested", "unpaid",
  "in_progress", "shipped", "processing", "unreconciled", "needs_review", "medium", "payout_due"])
  TONES[s] = "warning";
for (const s of ["failed", "rejected", "escalated", "policy_denied", "unauthorized", "blocked", "validation_failed",
  "verification_failed", "lost", "disqualified", "cancelled", "dead", "expired", "inactive", "mismatch", "locked", "void", "urgent", "high"])
  TONES[s] = "danger";
for (const s of ["created", "running", "received", "in_review", "classified"]) TONES[s] = "info";

export function toneOf(status: string | null | undefined): Tone {
  return (status && TONES[status]) || "neutral";
}

/** Plain-language names for the workflow's steps and tools. */
const NAMES: Record<string, string> = {
  validate_input: "Checked the request", understand: "Understood the request", disambiguate: "Matched the records",
  plan: "Planned the steps", policy_check: "Checked the policies", request_approval: "Asked for approval",
  await_approval: "Waited for approval", execute: "Carried out the action", verify: "Verified the result",
  explain: "Wrote the summary", escalate: "Handed to a person", clarify: "Asked for details", finish: "Finished",
  finalize: "Recorded the outcome",
  select_option: "Chose an option", route: "Routed the request", lookup: "Looked up records",
  create_lead: "Create lead", qualify_lead: "Qualify lead", create_opportunity: "Create opportunity",
  create_quote: "Draft quote", issue_quote: "Issue quote", accept_quote: "Accept quote",
  generate_invoice: "Generate invoice", request_refund: "Request refund", process_refund: "Process refund",
  settle_refund: "Settle refund", reject_refund: "Reject refund", record_payment: "Record payment",
  allocate_payment: "Allocate payment", flag_payment: "Flag payment", create_ticket: "Open ticket",
  classify_ticket: "Classify ticket", resolve_ticket: "Resolve ticket", create_replacement_order: "Ship replacement",
  issue_credit_note: "Issue credit note", reconcile_invoice: "Reconcile invoice", escalate_case: "Escalate case",
  mark_order_shipped: "Mark shipped", mark_order_delivered: "Mark delivered", cancel_order: "Cancel order",
  acknowledge_escalation: "Acknowledge escalation", resolve_escalation: "Resolve escalation",
  create_product: "Add product", update_product: "Edit product", create_company: "Add company",
  update_company: "Edit company", create_contact: "Add contact", update_contact: "Edit contact",
  create_customer: "Make customer", update_customer: "Edit customer", import_products: "Import products",
  import_companies: "Import companies", record_refund_payout: "Record bank payout",
  correct_refund_payout_reference: "Correct payout reference", ship_order: "Mark shipped",
  deliver_order: "Mark delivered",
};

export function stepName(code: string): string {
  return NAMES[code] ?? label(code);
}

/** Rupee amounts inside policy text: "credit note 8000 exceeds the limit 5000.00" ->
 *  "credit note ₹8,000.00 exceeds the limit ₹5,000.00". Only bare numbers of 3+ digits or with
 *  paise are touched; percentages, numbers inside codes (INV-1006) and dates are left alone. */
export function moneyInText(text: string | null | undefined): string {
  if (!text) return "";
  return text.replace(/(?<![\w\-.₹/:])(\d{3,}(?:\.\d{1,2})?|\d+\.\d{1,2})(?![\w%\-./:])/g,
    (n) => formatMoney(n.includes(".") ? n : `${n}.00`));
}

/** "finance.credit_note_auto_approve_limit_inr@1" -> "Credit note auto-approve limit (v1)". */
export function policyName(ref: string): string {
  const [key = ref, version] = ref.split("@");
  const tail = key.split(".").pop() ?? key;
  const words = tail.replace(/_(inr|pct)$/, "").replaceAll("_", " ").replace("auto approve", "auto-approve");
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}${version ? ` (v${version})` : ""}`;
}

/** "APPROVAL_REQUIRED" -> "Approval required". */
export function codeName(code: string | null | undefined): string {
  return label(code ? code.toLowerCase() : code);
}
