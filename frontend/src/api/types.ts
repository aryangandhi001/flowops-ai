// Names for the generated OpenAPI types (src/api/schema.ts, from `make frontend-types`).
// A backend field rename breaks `npm run typecheck` here instead of showing blanks in the UI.
import type { components } from "./schema";

type S = components["schemas"];
export type RunSummary = S["RunSummary"];
export type RunDetail = S["RunDetail"];
export type StepView = S["StepView"];
export type ToolExecutionView = S["ToolExecutionView"];
export type ApprovalView = S["ApprovalView"];
export type DecisionResult = S["DecisionResult"];
export type LeadRow = S["LeadRow"];
export type OpportunityRow = S["OpportunityRow"];
export type QuoteRow = S["QuoteRow"];
export type OrderRow = S["OrderRow"];
export type TicketRow = S["TicketRow"];
export type InvoiceRow = S["InvoiceRow"];
export type RefundRow = S["RefundRow"];
export type CreditNoteRow = S["CreditNoteRow"];
export type EscalationRow = S["EscalationRow"];
export type AuditRow = S["AuditRow"];
export type ChainReport = S["ChainReport"];
export type ReportSummary = S["ReportSummary"];
export type ReportDetail = S["ReportDetail"];
export type UserRead = S["UserRead"];
export type TokenResponse = S["TokenResponse"];
export type AuthConfig = S["AuthConfig"];
export type AdminUserRow = S["AdminUserRow"];
export type MetricsSummary = S["MetricsSummary"];
export type DirectActionResult = S["DirectActionResult"];
export type Page<T> = { items: T[]; next_cursor: string | null };
