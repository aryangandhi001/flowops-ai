// Search functions for the pickers: people choose a customer, product, order, invoice or ticket by
// name, instead of typing record numbers from memory.
import { api, qs } from "../api/client";
import type { CompanyRow, InvoiceRow, OrderRow, Page, ProductRow, TicketRow } from "../api/types";
import type { Option } from "../components/forms";
import { formatMoney, label } from "./format";

export async function searchCustomers(q: string): Promise<Option[]> {
  const page = await api.get<Page<CompanyRow>>(`/companies${qs({ q, customers_only: true, limit: 12 })}`);
  return page.items.map((c) => ({ value: c.customer_number ?? "", label: c.name, sub: c.customer_number ?? "" }));
}

export async function searchCompanies(q: string): Promise<Option[]> {
  const page = await api.get<Page<CompanyRow>>(`/companies${qs({ q, limit: 12 })}`);
  return page.items.map((c) => ({ value: String(c.id), label: c.name, sub: c.customer_number ?? c.domain ?? "" }));
}

export async function searchProducts(q: string): Promise<Option[]> {
  const page = await api.get<Page<ProductRow>>(`/catalog/products${qs({ q, active: true, limit: 12 })}`);
  return page.items.map((p) => ({ value: p.sku, label: p.name, sub: `${p.sku} · ${formatMoney(p.unit_price)}`, meta: { price: p.unit_price } }));
}

export async function searchOrders(q: string): Promise<Option[]> {
  const page = await api.get<Page<OrderRow>>(`/orders${qs({ q, limit: 12 })}`);
  return page.items.map((o) => ({ value: o.order_number, label: `${o.order_number} · ${o.company}`, sub: `${formatMoney(o.total_amount)} · ${label(o.status)}` }));
}

export async function searchInvoices(q: string): Promise<Option[]> {
  const page = await api.get<Page<InvoiceRow>>(`/finance/invoices${qs({ q, limit: 12 })}`);
  return page.items.map((i) => ({ value: i.invoice_number, label: `${i.invoice_number} · ${i.company}`, sub: `paid ${formatMoney(i.amount_paid)} of ${formatMoney(i.total_amount)}` }));
}

export async function searchTickets(q: string): Promise<Option[]> {
  const page = await api.get<Page<TicketRow>>(`/support/tickets${qs({ q, limit: 12 })}`);
  return page.items.map((t) => ({ value: t.ticket_number, label: `${t.ticket_number} · ${t.subject}`, sub: label(t.status) }));
}
