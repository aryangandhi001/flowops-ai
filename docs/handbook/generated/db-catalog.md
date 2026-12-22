*Generated from the PostgreSQL 16.15 catalogs of the migrated test database (Alembic revision `0012`) by `scripts/handbook/generate_reference.py`. Do not edit by hand.*

**Totals:** 38 tables · 125 CHECK constraints · extensions: `pg_trgm` 1.6, `vector` 0.7.4.

Constraint names follow one convention (`backend/app/database/base.py`): `pk_<table>`, `fk_<table>_<column>`, `uq_<table>_<columns>`, `ck_<table>_<rule>`, `ix_<table>_<columns>`. Tests assert these names, so a test can only pass when the *intended* constraint fires.


## Identity tables


### `users`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `email` | varchar(254) |  |  |
| `display_name` | varchar(120) |  |  |
| `role` | varchar(15) |  |  |
| `is_active` | boolean |  | `true` |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `password_hash` | text | yes |  |
| `failed_logins` | integer |  | `0` |
| `locked_until` | timestamptz | yes |  |
| `token_version` | integer |  | `0` |
| `must_change_password` | boolean |  | `false` |
| `password_changed_at` | timestamptz | yes |  |
| `last_login_at` | timestamptz | yes |  |
| `mfa_nonce` | varchar(64) | yes |  |
| `mfa_enabled_at` | timestamptz | yes |  |
| `mfa_last_step` | bigint | yes |  |

**Primary key** (1)

- `pk_users`: `(id)`

**Unique constraints** (1)

- `uq_users_email`: `(email)`

**CHECK constraints** (7)

- `ck_users_email_lowercase`: `email = lower(email)`
- `ck_users_failed_logins_nonnegative`: `failed_logins >= 0`
- `ck_users_guest_has_no_password`: `(role <> 'guest') OR (password_hash IS NULL)`
- `ck_users_mfa_enabled_has_nonce`: `(mfa_enabled_at IS NULL) OR (mfa_nonce IS NOT NULL)`
- `ck_users_role`: `role IN ('sales_rep', 'sales_manager', 'support_agent', 'finance_analyst', 'finance_manager', 'admin', 'system', 'guest')`
- `ck_users_system_has_no_password`: `(role <> 'system') OR (password_hash IS NULL)`
- `ck_users_token_version_nonnegative`: `token_version >= 0`

## Sales tables


### `companies`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `name` | varchar(200) |  |  |
| `normalized_name` | varchar(200) |  |  |
| `domain` | varchar(253) | yes |  |
| `industry` | varchar(80) | yes |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_companies`: `(id)`

**Unique constraints** (2)

- `uq_companies_domain`: `(domain)`
- `uq_companies_normalized_name`: `(normalized_name)`

**CHECK constraints** (1)

- `ck_companies_domain_lowercase`: `domain = lower(domain)`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_companies_normalized_name_trgm`: `companies USING gin (normalized_name gin_trgm_ops)`

### `contacts`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `company_id` | bigint |  |  |
| `full_name` | varchar(160) |  |  |
| `email` | varchar(254) |  |  |
| `phone` | varchar(32) | yes |  |
| `title` | varchar(120) | yes |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `erased_at` | timestamptz | yes |  |

**Primary key** (1)

- `pk_contacts`: `(id)`

**Foreign keys** (1)

- `fk_contacts_company_id`: `(company_id) REFERENCES companies(id)`

**Unique constraints** (1)

- `uq_contacts_email`: `(email)`

**CHECK constraints** (1)

- `ck_contacts_email_lowercase`: `email = lower(email)`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_contacts_company_id`: `contacts USING btree (company_id)`

### `customers`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `company_id` | bigint |  |  |
| `customer_number` | varchar(20) |  | `'CUST-' \|\| nextval('customer_number_seq')` |
| `billing_contact_id` | bigint | yes |  |
| `payment_terms_days` | integer |  | `30` |
| `credit_hold` | boolean |  | `false` |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_customers`: `(id)`

**Foreign keys** (2)

- `fk_customers_billing_contact_id`: `(billing_contact_id) REFERENCES contacts(id)`
- `fk_customers_company_id`: `(company_id) REFERENCES companies(id)`

**Unique constraints** (2)

- `uq_customers_company_id`: `(company_id)`
- `uq_customers_customer_number`: `(customer_number)`

**CHECK constraints** (1)

- `ck_customers_payment_terms_set`: `payment_terms_days IN (0, 15, 30, 45, 60`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_customers_billing_contact_id`: `customers USING btree (billing_contact_id)`

### `leads`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `company_id` | bigint |  |  |
| `contact_id` | bigint | yes |  |
| `product_id` | bigint |  |  |
| `quantity` | integer | yes |  |
| `budget_amount` | numeric(14,2) | yes |  |
| `source` | varchar(40) |  |  |
| `status` | varchar(12) |  |  |
| `qualification_score` | smallint | yes |  |
| `disqualification_reason` | varchar(200) | yes |  |
| `created_by` | bigint |  |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_leads`: `(id)`

**Foreign keys** (4)

- `fk_leads_company_id`: `(company_id) REFERENCES companies(id)`
- `fk_leads_contact_id`: `(contact_id) REFERENCES contacts(id)`
- `fk_leads_created_by`: `(created_by) REFERENCES users(id)`
- `fk_leads_product_id`: `(product_id) REFERENCES products(id)`

**CHECK constraints** (4)

- `ck_leads_budget_nonnegative`: `(budget_amount IS NULL) OR (budget_amount >= 0)`
- `ck_leads_quantity_positive`: `(quantity IS NULL) OR (quantity > 0)`
- `ck_leads_score_range`: `(qualification_score IS NULL) OR ((qualification_score >= 0) AND (qualification_score <= 100))`
- `ck_leads_status`: `status IN ('new', 'qualified', 'disqualified', 'converted')`

**Indexes** (6, excluding those backing PK/unique constraints)

- `ix_leads_company_id`: `leads USING btree (company_id)`
- `ix_leads_contact_id`: `leads USING btree (contact_id)`
- `ix_leads_created_by`: `leads USING btree (created_by)`
- `ix_leads_product_id`: `leads USING btree (product_id)`
- `ix_leads_status`: `leads USING btree (status)`
- `uq_leads_open_company_product`: `UNIQUE leads USING btree (company_id, product_id) WHERE (status IN ('new', 'qualified'))`

### `opportunities`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `lead_id` | bigint |  |  |
| `company_id` | bigint |  |  |
| `owner_id` | bigint |  |  |
| `stage` | varchar(11) |  |  |
| `expected_value` | numeric(14,2) | yes |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_opportunities`: `(id)`

**Foreign keys** (3)

- `fk_opportunities_company_id`: `(company_id) REFERENCES companies(id)`
- `fk_opportunities_lead_id`: `(lead_id) REFERENCES leads(id)`
- `fk_opportunities_owner_id`: `(owner_id) REFERENCES users(id)`

**Unique constraints** (1)

- `uq_opportunities_lead_id`: `(lead_id)`

**CHECK constraints** (2)

- `ck_opportunities_expected_value_nonnegative`: `(expected_value IS NULL) OR (expected_value >= 0)`
- `ck_opportunities_stage`: `stage IN ('prospecting', 'quoted', 'won', 'lost')`

**Indexes** (2, excluding those backing PK/unique constraints)

- `ix_opportunities_company_id`: `opportunities USING btree (company_id)`
- `ix_opportunities_owner_id`: `opportunities USING btree (owner_id)`

### `order_lines`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `order_id` | bigint |  |  |
| `product_id` | bigint |  |  |
| `quantity` | integer |  |  |
| `unit_price` | numeric(14,2) |  |  |
| `line_total` | numeric(14,2) |  |  |

**Primary key** (1)

- `pk_order_lines`: `(id)`

**Foreign keys** (2)

- `fk_order_lines_order_id`: `(order_id) REFERENCES orders(id)`
- `fk_order_lines_product_id`: `(product_id) REFERENCES products(id)`

**Unique constraints** (1)

- `uq_order_lines_order_id_product_id`: `(order_id, product_id)`

**CHECK constraints** (3)

- `ck_order_lines_line_total_arithmetic`: `line_total = ((quantity) * unit_price)`
- `ck_order_lines_quantity_positive`: `quantity > 0`
- `ck_order_lines_unit_price_nonnegative`: `unit_price >= 0`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_order_lines_product_id`: `order_lines USING btree (product_id)`

### `orders`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `order_number` | varchar(20) |  | `'ORD-' \|\| nextval('order_number_seq')` |
| `customer_id` | bigint |  |  |
| `quote_id` | bigint | yes |  |
| `order_type` | varchar(11) |  |  |
| `parent_order_id` | bigint | yes |  |
| `source_ticket_id` | bigint | yes |  |
| `status` | varchar(9) |  |  |
| `subtotal` | numeric(14,2) |  |  |
| `tax_amount` | numeric(14,2) |  |  |
| `total_amount` | numeric(14,2) |  |  |
| `currency` | varchar(3) |  | `'INR'` |
| `ordered_at` | timestamptz |  | `now()` |
| `delivered_at` | timestamptz | yes |  |
| `created_by` | bigint |  |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_orders`: `(id)`

**Foreign keys** (5)

- `fk_orders_created_by`: `(created_by) REFERENCES users(id)`
- `fk_orders_customer_id`: `(customer_id) REFERENCES customers(id)`
- `fk_orders_parent_order_id`: `(parent_order_id) REFERENCES orders(id)`
- `fk_orders_quote_id`: `(quote_id) REFERENCES quotes(id)`
- `fk_orders_source_ticket_id`: `(source_ticket_id) REFERENCES support_tickets(id)`

**Unique constraints** (2)

- `uq_orders_order_number`: `(order_number)`
- `uq_orders_quote_id`: `(quote_id)`

**CHECK constraints** (8)

- `ck_orders_amounts_nonnegative`: `(subtotal >= 0) AND (tax_amount >= 0)`
- `ck_orders_currency_inr`: `currency = 'INR'`
- `ck_orders_delivered_has_timestamp`: `(status <> 'delivered') OR (delivered_at IS NOT NULL)`
- `ck_orders_order_type`: `order_type IN ('standard', 'replacement')`
- `ck_orders_replacement_shape`: `(order_type <> 'replacement') OR ((parent_order_id IS NOT NULL) AND (source_ticket_id IS NOT NULL) AND (total_amount = 0))`
- `ck_orders_standard_shape`: `(order_type <> 'standard') OR ((parent_order_id IS NULL) AND (total_amount > 0))`
- `ck_orders_status`: `status IN ('created', 'shipped', 'delivered', 'cancelled')`
- `ck_orders_total_arithmetic`: `total_amount = (subtotal + tax_amount)`

**Indexes** (4, excluding those backing PK/unique constraints)

- `ix_orders_customer_id`: `orders USING btree (customer_id)`
- `ix_orders_parent_order_id`: `orders USING btree (parent_order_id)`
- `ix_orders_status`: `orders USING btree (status)`
- `uq_orders_replacement_per_ticket`: `UNIQUE orders USING btree (source_ticket_id) WHERE (order_type = 'replacement')`

### `products`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `sku` | varchar(40) |  |  |
| `name` | varchar(200) |  |  |
| `unit_price` | numeric(14,2) |  |  |
| `is_physical` | boolean |  | `false` |
| `is_active` | boolean |  | `true` |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_products`: `(id)`

**Unique constraints** (1)

- `uq_products_sku`: `(sku)`

**CHECK constraints** (1)

- `ck_products_unit_price_positive`: `unit_price > 0`

### `quote_lines`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `quote_id` | bigint |  |  |
| `product_id` | bigint |  |  |
| `quantity` | integer |  |  |
| `unit_price` | numeric(14,2) |  |  |
| `line_total` | numeric(14,2) |  |  |

**Primary key** (1)

- `pk_quote_lines`: `(id)`

**Foreign keys** (2)

- `fk_quote_lines_product_id`: `(product_id) REFERENCES products(id)`
- `fk_quote_lines_quote_id`: `(quote_id) REFERENCES quotes(id)`

**Unique constraints** (1)

- `uq_quote_lines_quote_id_product_id`: `(quote_id, product_id)`

**CHECK constraints** (3)

- `ck_quote_lines_line_total_arithmetic`: `line_total = ((quantity) * unit_price)`
- `ck_quote_lines_quantity_positive`: `quantity > 0`
- `ck_quote_lines_unit_price_positive`: `unit_price > 0`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_quote_lines_product_id`: `quote_lines USING btree (product_id)`

### `quotes`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `quote_number` | varchar(20) |  | `'QT-' \|\| nextval('quote_number_seq')` |
| `opportunity_id` | bigint |  |  |
| `revision` | integer |  | `1` |
| `status` | varchar(16) |  |  |
| `subtotal` | numeric(14,2) |  |  |
| `discount_pct` | numeric(5,2) |  | `0` |
| `discount_amount` | numeric(14,2) |  | `0` |
| `tax_rate` | numeric(5,4) |  |  |
| `tax_amount` | numeric(14,2) |  |  |
| `total` | numeric(14,2) |  |  |
| `currency` | varchar(3) |  | `'INR'` |
| `valid_until` | date |  |  |
| `approval_request_id` | uuid | yes |  |
| `created_by` | bigint |  |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_quotes`: `(id)`

**Foreign keys** (3)

- `fk_quotes_approval_request_id`: `(approval_request_id) REFERENCES approval_requests(id)`
- `fk_quotes_created_by`: `(created_by) REFERENCES users(id)`
- `fk_quotes_opportunity_id`: `(opportunity_id) REFERENCES opportunities(id)`

**Unique constraints** (2)

- `uq_quotes_opportunity_id_revision`: `(opportunity_id, revision)`
- `uq_quotes_quote_number`: `(quote_number)`

**CHECK constraints** (8)

- `ck_quotes_amounts_nonnegative`: `(subtotal >= 0) AND (discount_amount >= 0) AND (tax_amount >= 0) AND (total >= 0)`
- `ck_quotes_currency_inr`: `currency = 'INR'`
- `ck_quotes_discount_le_subtotal`: `discount_amount <= subtotal`
- `ck_quotes_discount_pct_range`: `(discount_pct >= 0) AND (discount_pct <= 100)`
- `ck_quotes_revision_positive`: `revision >= 1`
- `ck_quotes_status`: `status IN ('draft', 'pending_approval', 'approved', 'rejected', 'accepted', 'expired', 'superseded')`
- `ck_quotes_tax_rate_range`: `(tax_rate >= 0) AND (tax_rate <= 1)`
- `ck_quotes_total_arithmetic`: `total = ((subtotal - discount_amount) + tax_amount)`

**Indexes** (4, excluding those backing PK/unique constraints)

- `ix_quotes_approval_request_id`: `quotes USING btree (approval_request_id)`
- `ix_quotes_opportunity_id`: `quotes USING btree (opportunity_id)`
- `ix_quotes_status`: `quotes USING btree (status)`
- `uq_quotes_live_per_opportunity`: `UNIQUE quotes USING btree (opportunity_id) WHERE (status IN ('draft', 'pending_approval', 'approved'))`

## Support tables


### `support_tickets`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `ticket_number` | varchar(20) |  | `'TCK-' \|\| nextval('ticket_number_seq')` |
| `customer_id` | bigint | yes |  |
| `contact_id` | bigint | yes |  |
| `order_id` | bigint | yes |  |
| `channel` | varchar(6) |  |  |
| `subject` | varchar(200) |  |  |
| `description` | text |  |  |
| `category` | varchar(15) | yes |  |
| `priority` | varchar(6) |  |  |
| `status` | varchar(16) |  |  |
| `resolution_type` | varchar(11) | yes |  |
| `resolution_summary` | text | yes |  |
| `assigned_to` | bigint | yes |  |
| `created_by` | bigint |  |  |
| `resolved_at` | timestamptz | yes |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_support_tickets`: `(id)`

**Foreign keys** (5)

- `fk_support_tickets_assigned_to`: `(assigned_to) REFERENCES users(id)`
- `fk_support_tickets_contact_id`: `(contact_id) REFERENCES contacts(id)`
- `fk_support_tickets_created_by`: `(created_by) REFERENCES users(id)`
- `fk_support_tickets_customer_id`: `(customer_id) REFERENCES customers(id)`
- `fk_support_tickets_order_id`: `(order_id) REFERENCES orders(id)`

**Unique constraints** (1)

- `uq_support_tickets_ticket_number`: `(ticket_number)`

**CHECK constraints** (7)

- `ck_support_tickets_category`: `category IN ('damaged_item', 'wrong_item', 'missing_item', 'late_delivery', 'billing_dispute', 'refund_request', 'general_inquiry')`
- `ck_support_tickets_channel`: `channel IN ('email', 'portal', 'phone', 'api')`
- `ck_support_tickets_description_length`: `char_lengthdescription <= 5000`
- `ck_support_tickets_priority`: `priority IN ('low', 'medium', 'high', 'urgent')`
- `ck_support_tickets_resolution_type`: `resolution_type IN ('replacement', 'refund', 'credit_note', 'information', 'no_action', 'escalated')`
- `ck_support_tickets_resolved_has_resolution`: `(status NOT IN ('resolved', 'closed')) OR ((resolution_type IS NOT NULL) AND (resolved_at IS NOT NULL))`
- `ck_support_tickets_status`: `status IN ('open', 'in_progress', 'pending_approval', 'resolved', 'escalated', 'closed')`

**Indexes** (5, excluding those backing PK/unique constraints)

- `ix_support_tickets_assigned_to`: `support_tickets USING btree (assigned_to)`
- `ix_support_tickets_contact_id`: `support_tickets USING btree (contact_id)`
- `ix_support_tickets_customer_id`: `support_tickets USING btree (customer_id)`
- `ix_support_tickets_order_id`: `support_tickets USING btree (order_id)`
- `ix_support_tickets_status_priority`: `support_tickets USING btree (status, priority)`

## Finance tables


### `credit_notes`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `credit_note_number` | varchar(20) |  | `'CN-' \|\| nextval('credit_note_number_seq')` |
| `invoice_id` | bigint |  |  |
| `refund_request_id` | bigint | yes |  |
| `source_ticket_id` | bigint | yes |  |
| `approval_request_id` | uuid | yes |  |
| `amount` | numeric(14,2) |  |  |
| `currency` | varchar(3) |  | `'INR'` |
| `reason_code` | varchar(40) |  |  |
| `reason_text` | varchar(500) | yes |  |
| `status` | varchar(6) |  |  |
| `issued_at` | timestamptz |  | `now()` |
| `created_by` | bigint |  |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_credit_notes`: `(id)`

**Foreign keys** (5)

- `fk_credit_notes_approval_request_id`: `(approval_request_id) REFERENCES approval_requests(id)`
- `fk_credit_notes_created_by`: `(created_by) REFERENCES users(id)`
- `fk_credit_notes_invoice_id`: `(invoice_id) REFERENCES invoices(id)`
- `fk_credit_notes_refund_request_id`: `(refund_request_id) REFERENCES refund_requests(id)`
- `fk_credit_notes_source_ticket_id`: `(source_ticket_id) REFERENCES support_tickets(id)`

**Unique constraints** (2)

- `uq_credit_notes_credit_note_number`: `(credit_note_number)`
- `uq_credit_notes_refund_request_id`: `(refund_request_id)`

**CHECK constraints** (3)

- `ck_credit_notes_amount_positive`: `amount > 0`
- `ck_credit_notes_currency_inr`: `currency = 'INR'`
- `ck_credit_notes_status`: `status IN ('issued', 'void')`

**Indexes** (3, excluding those backing PK/unique constraints)

- `ix_credit_notes_approval_request_id`: `credit_notes USING btree (approval_request_id)`
- `ix_credit_notes_invoice_id`: `credit_notes USING btree (invoice_id)`
- `ix_credit_notes_source_ticket_id`: `credit_notes USING btree (source_ticket_id)`

### `invoices`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `invoice_number` | varchar(20) |  | `'INV-' \|\| nextval('invoice_number_seq')` |
| `order_id` | bigint | yes |  |
| `customer_id` | bigint |  |  |
| `status` | varchar(14) |  |  |
| `issue_date` | date |  |  |
| `due_date` | date |  |  |
| `subtotal` | numeric(14,2) |  |  |
| `tax_amount` | numeric(14,2) |  |  |
| `total_amount` | numeric(14,2) |  |  |
| `amount_paid` | numeric(14,2) |  | `0` |
| `amount_refunded` | numeric(14,2) |  | `0` |
| `amount_credited` | numeric(14,2) |  | `0` |
| `currency` | varchar(3) |  | `'INR'` |
| `reconciliation_status` | varchar(12) |  |  |
| `reconciled_at` | timestamptz | yes |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |
| `kind` | varchar(15) |  | `'order'` |
| `external_number` | varchar(40) | yes |  |

**Primary key** (1)

- `pk_invoices`: `(id)`

**Foreign keys** (2)

- `fk_invoices_customer_id`: `(customer_id) REFERENCES customers(id)`
- `fk_invoices_order_id`: `(order_id) REFERENCES orders(id)`

**Unique constraints** (2)

- `uq_invoices_invoice_number`: `(invoice_number)`
- `uq_invoices_order_id`: `(order_id)`

**CHECK constraints** (12)

- `ck_invoices_amounts_nonnegative`: `(amount_paid >= 0) AND (amount_refunded >= 0) AND (amount_credited >= 0)`
- `ck_invoices_currency_inr`: `currency = 'INR'`
- `ck_invoices_due_after_issue`: `due_date >= issue_date`
- `ck_invoices_kind`: `kind IN ('order', 'opening_balance')`
- `ck_invoices_kind_matches_order`: `(kind = 'order') = (order_id IS NOT NULL)`
- `ck_invoices_reconciliation_status`: `reconciliation_status IN ('unreconciled', 'reconciled', 'needs_review')`
- `ck_invoices_refunded_le_paid`: `amount_refunded <= amount_paid`
- `ck_invoices_settlement_le_total`: `((amount_paid - amount_refunded) + amount_credited) <= total_amount`
- `ck_invoices_status`: `status IN ('issued', 'partially_paid', 'paid', 'void')`
- `ck_invoices_status_matches_amounts`: `((status = 'void') AND (amount_paid = 0)) OR ((status = 'paid') AND ((((total_amount - amount_credited) - amount_paid) + amount_refunded) = 0)) OR ((status = 'partially_paid') AND ((((total_amount - amount_credited) - amount_paid) + amount_refunded) > 0) AND ((amount_paid - amount_refunded) > 0)) OR ((status = 'issued') AND ((((total_amount - amount_credited) - amount_paid) + amount_refunded) > 0) AND ((amount_paid - amount_refunded) = 0))`
- `ck_invoices_total_arithmetic`: `total_amount = (subtotal + tax_amount)`
- `ck_invoices_total_positive`: `total_amount > 0`

**Indexes** (3, excluding those backing PK/unique constraints)

- `ix_invoices_customer_id`: `invoices USING btree (customer_id)`
- `ix_invoices_status`: `invoices USING btree (status)`
- `uq_invoices_external_number`: `UNIQUE invoices USING btree (external_number) WHERE (external_number IS NOT NULL)`

### `payment_allocations`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `payment_id` | bigint |  |  |
| `invoice_id` | bigint |  |  |
| `amount` | numeric(14,2) |  |  |
| `tool_execution_id` | bigint | yes |  |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_payment_allocations`: `(id)`

**Foreign keys** (3)

- `fk_payment_allocations_invoice_id`: `(invoice_id) REFERENCES invoices(id)`
- `fk_payment_allocations_payment_id`: `(payment_id) REFERENCES payments(id)`
- `fk_payment_allocations_tool_execution_id`: `(tool_execution_id) REFERENCES tool_executions(id)`

**Unique constraints** (1)

- `uq_payment_allocations_payment_id_invoice_id`: `(payment_id, invoice_id)`

**CHECK constraints** (1)

- `ck_payment_allocations_amount_positive`: `amount > 0`

**Indexes** (2, excluding those backing PK/unique constraints)

- `ix_payment_allocations_invoice_id`: `payment_allocations USING btree (invoice_id)`
- `ix_payment_allocations_tool_execution_id`: `payment_allocations USING btree (tool_execution_id)`

### `payments`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `payment_reference` | varchar(64) |  |  |
| `customer_id` | bigint | yes |  |
| `amount` | numeric(14,2) |  |  |
| `currency` | varchar(3) |  | `'INR'` |
| `received_at` | timestamptz |  |  |
| `payer_name` | varchar(200) |  |  |
| `memo` | varchar(500) | yes |  |
| `method` | varchar(13) |  |  |
| `status` | varchar(19) |  |  |
| `allocated_amount` | numeric(14,2) |  | `0` |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_payments`: `(id)`

**Foreign keys** (1)

- `fk_payments_customer_id`: `(customer_id) REFERENCES customers(id)`

**Unique constraints** (1)

- `uq_payments_payment_reference`: `(payment_reference)`

**CHECK constraints** (6)

- `ck_payments_allocated_within_amount`: `(allocated_amount >= 0) AND (allocated_amount <= amount)`
- `ck_payments_amount_positive`: `amount > 0`
- `ck_payments_currency_inr`: `currency = 'INR'`
- `ck_payments_method`: `method IN ('bank_transfer', 'upi', 'card', 'cheque')`
- `ck_payments_status`: `status IN ('unmatched', 'partially_allocated', 'allocated', 'flagged_duplicate', 'needs_review')`
- `ck_payments_status_matches_allocation`: `((status <> 'unmatched') OR (allocated_amount = 0)) AND ((status <> 'allocated') OR (allocated_amount = amount)) AND ((status <> 'partially_allocated') OR ((allocated_amount > 0) AND (allocated_amount < amount)))`

**Indexes** (2, excluding those backing PK/unique constraints)

- `ix_payments_customer_received`: `payments USING btree (customer_id, received_at)`
- `ix_payments_status`: `payments USING btree (status)`

### `refund_requests`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `refund_number` | varchar(20) |  | `'RF-' \|\| nextval('refund_number_seq')` |
| `invoice_id` | bigint |  |  |
| `ticket_id` | bigint | yes |  |
| `approval_request_id` | uuid | yes |  |
| `amount` | numeric(14,2) |  |  |
| `currency` | varchar(3) |  | `'INR'` |
| `reason_code` | varchar(40) |  |  |
| `status` | varchar(16) |  |  |
| `requested_by` | bigint |  |  |
| `gateway_reference` | varchar(64) | yes |  |
| `processed_at` | timestamptz | yes |  |
| `failure_reason` | varchar(500) | yes |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_refund_requests`: `(id)`

**Foreign keys** (4)

- `fk_refund_requests_approval_request_id`: `(approval_request_id) REFERENCES approval_requests(id)`
- `fk_refund_requests_invoice_id`: `(invoice_id) REFERENCES invoices(id)`
- `fk_refund_requests_requested_by`: `(requested_by) REFERENCES users(id)`
- `fk_refund_requests_ticket_id`: `(ticket_id) REFERENCES support_tickets(id)`

**Unique constraints** (1)

- `uq_refund_requests_refund_number`: `(refund_number)`

**CHECK constraints** (4)

- `ck_refund_requests_amount_positive`: `amount > 0`
- `ck_refund_requests_currency_inr`: `currency = 'INR'`
- `ck_refund_requests_processed_has_gateway_ref`: `(status <> 'processed') OR ((gateway_reference IS NOT NULL) AND (processed_at IS NOT NULL))`
- `ck_refund_requests_status`: `status IN ('requested', 'pending_approval', 'approved', 'processing', 'processed', 'rejected', 'failed')`

**Indexes** (3, excluding those backing PK/unique constraints)

- `ix_refund_requests_approval_request_id`: `refund_requests USING btree (approval_request_id)`
- `ix_refund_requests_invoice_id`: `refund_requests USING btree (invoice_id)`
- `uq_refund_requests_live_per_ticket`: `UNIQUE refund_requests USING btree (ticket_id) WHERE ((ticket_id IS NOT NULL) AND (status NOT IN ('rejected', 'failed')))`

### `sim_gateway_payouts`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `idempotency_key` | varchar(100) |  |  |
| `refund_number` | varchar(20) |  |  |
| `amount` | numeric(14,2) |  |  |
| `status` | varchar(9) |  |  |
| `gateway_reference` | varchar(64) |  |  |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_sim_gateway_payouts`: `(id)`

**Unique constraints** (2)

- `uq_sim_gateway_payouts_gateway_reference`: `(gateway_reference)`
- `uq_sim_gateway_payouts_idempotency_key`: `(idempotency_key)`

**CHECK constraints** (2)

- `ck_sim_gateway_payouts_amount_positive`: `amount > 0`
- `ck_sim_gateway_payouts_status`: `status IN ('succeeded', 'failed')`

## Governance tables


### `approval_requests`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | uuid |  | `gen_random_uuid()` |
| `action_type` | varchar(17) |  |  |
| `entity_type` | varchar(40) |  |  |
| `entity_id` | bigint |  |  |
| `payload` | jsonb |  |  |
| `payload_hash` | varchar(64) |  |  |
| `amount` | numeric(14,2) | yes |  |
| `reason` | text |  |  |
| `policy_refs` | jsonb |  |  |
| `required_role` | varchar(15) |  |  |
| `status` | varchar(9) |  |  |
| `requested_by_user_id` | bigint |  |  |
| `requested_by_run_id` | uuid | yes |  |
| `decided_by_user_id` | bigint | yes |  |
| `decided_at` | timestamptz | yes |  |
| `decision_note` | text | yes |  |
| `expires_at` | timestamptz |  |  |
| `executed_at` | timestamptz | yes |  |
| `executed_tool_execution_id` | bigint | yes |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_approval_requests`: `(id)`

**Foreign keys** (4)

- `fk_approval_requests_decided_by_user_id`: `(decided_by_user_id) REFERENCES users(id)`
- `fk_approval_requests_executed_tool_execution_id`: `(executed_tool_execution_id) REFERENCES tool_executions(id)`
- `fk_approval_requests_requested_by_run_id`: `(requested_by_run_id) REFERENCES workflow_runs(id)`
- `fk_approval_requests_requested_by_user_id`: `(requested_by_user_id) REFERENCES users(id)`

**CHECK constraints** (8)

- `ck_approval_requests_action_type`: `action_type IN ('quote.discount', 'refund.process', 'credit_note.issue')`
- `ck_approval_requests_amount_positive`: `(amount IS NULL) OR (amount > 0)`
- `ck_approval_requests_decided_has_decider`: `(status NOT IN ('approved', 'rejected', 'executed')) OR ((decided_by_user_id IS NOT NULL) AND (decided_at IS NOT NULL))`
- `ck_approval_requests_executed_has_timestamp`: `(status <> 'executed') OR (executed_at IS NOT NULL)`
- `ck_approval_requests_not_self_approved`: `decided_by_user_id <> requested_by_user_id`
- `ck_approval_requests_payload_hash_sha256`: `payload_hash ~ '^[0-9a-f]{64}$'`
- `ck_approval_requests_required_role`: `required_role IN ('sales_rep', 'sales_manager', 'support_agent', 'finance_analyst', 'finance_manager', 'admin', 'system', 'guest')`
- `ck_approval_requests_status`: `status IN ('pending', 'approved', 'rejected', 'expired', 'executed', 'cancelled')`

**Indexes** (5, excluding those backing PK/unique constraints)

- `ix_approval_requests_entity`: `approval_requests USING btree (entity_type, entity_id)`
- `ix_approval_requests_requested_by_run_id`: `approval_requests USING btree (requested_by_run_id)`
- `ix_approval_requests_requested_by_user_id`: `approval_requests USING btree (requested_by_user_id)`
- `ix_approval_requests_status_role`: `approval_requests USING btree (status, required_role)`
- `uq_approval_requests_pending_action`: `UNIQUE approval_requests USING btree (action_type, entity_type, entity_id, payload_hash) WHERE (status = 'pending')`

### `business_policies`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `policy_key` | varchar(100) |  |  |
| `version` | integer |  |  |
| `domain` | varchar(9) |  |  |
| `description` | text |  |  |
| `parameters` | jsonb |  |  |
| `is_active` | boolean |  |  |
| `effective_from` | timestamptz |  | `now()` |
| `created_by` | bigint | yes |  |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_business_policies`: `(id)`

**Foreign keys** (1)

- `fk_business_policies_created_by`: `(created_by) REFERENCES users(id)`

**Unique constraints** (1)

- `uq_business_policies_policy_key_version`: `(policy_key, version)`

**CHECK constraints** (2)

- `ck_business_policies_domain`: `domain IN ('sales', 'support', 'finance', 'customer', 'approvals')`
- `ck_business_policies_version_positive`: `version >= 1`

**Indexes** (1, excluding those backing PK/unique constraints)

- `uq_business_policies_active_key`: `UNIQUE business_policies USING btree (policy_key) WHERE is_active`

### `escalations`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `workflow_run_id` | uuid | yes |  |
| `entity_type` | varchar(40) | yes |  |
| `entity_id` | varchar(64) | yes |  |
| `reason_code` | varchar(27) |  |  |
| `details` | jsonb |  | `'{}'::jsonb` |
| `assigned_role` | varchar(15) |  |  |
| `status` | varchar(12) |  |  |
| `resolved_by` | bigint | yes |  |
| `resolved_at` | timestamptz | yes |  |
| `resolution_note` | text | yes |  |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_escalations`: `(id)`

**Foreign keys** (2)

- `fk_escalations_resolved_by`: `(resolved_by) REFERENCES users(id)`
- `fk_escalations_workflow_run_id`: `(workflow_run_id) REFERENCES workflow_runs(id)`

**CHECK constraints** (4)

- `ck_escalations_assigned_role`: `assigned_role IN ('sales_rep', 'sales_manager', 'support_agent', 'finance_analyst', 'finance_manager', 'admin', 'system', 'guest')`
- `ck_escalations_reason_code`: `reason_code IN ('ambiguous_match', 'missing_information', 'possible_duplicate', 'suspected_duplicate_payment', 'low_confidence', 'llm_output_invalid', 'llm_unavailable', 'tool_failure', 'retry_exhausted', 'verification_failed', 'suspicious_input', 'event_dead_lettered', 'payout_overdue')`
- `ck_escalations_resolved_has_resolver`: `(status <> 'resolved') OR ((resolved_by IS NOT NULL) AND (resolved_at IS NOT NULL))`
- `ck_escalations_status`: `status IN ('open', 'acknowledged', 'resolved')`

**Indexes** (2, excluding those backing PK/unique constraints)

- `ix_escalations_workflow_run_id`: `escalations USING btree (workflow_run_id)`
- `uq_escalations_open_issue`: `UNIQUE escalations USING btree (entity_type, entity_id, reason_code) WHERE (status = 'open')`

### `policy_chunks`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `document_id` | bigint |  |  |
| `chunk_index` | integer |  |  |
| `heading_path` | varchar(300) |  |  |
| `text` | text |  |  |
| `tsv` | tsvector |  | generated: `to_tsvector('english'::regconfig, text)` |
| `embedding` | vector(384) | yes |  |
| `token_count` | integer |  |  |

**Primary key** (1)

- `pk_policy_chunks`: `(id)`

**Foreign keys** (1)

- `fk_policy_chunks_document_id`: `(document_id) REFERENCES policy_documents(id)`

**Unique constraints** (1)

- `uq_policy_chunks_document_id_chunk_index`: `(document_id, chunk_index)`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_policy_chunks_tsv`: `policy_chunks USING gin (tsv)`

### `policy_documents`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `slug` | varchar(100) |  |  |
| `version` | integer |  |  |
| `title` | varchar(200) |  |  |
| `domain` | varchar(9) |  |  |
| `trust_level` | varchar(17) |  |  |
| `content_hash` | varchar(64) |  |  |
| `source_path` | varchar(300) |  |  |
| `ingested_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_policy_documents`: `(id)`

**Unique constraints** (1)

- `uq_policy_documents_slug_version`: `(slug, version)`

**CHECK constraints** (2)

- `ck_policy_documents_domain`: `domain IN ('sales', 'support', 'finance', 'customer', 'approvals')`
- `ck_policy_documents_trust_level`: `trust_level IN ('reviewed_internal', 'unreviewed')`

## Execution tables


### `audit_logs`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `occurred_at` | timestamptz |  | `now()` |
| `actor_type` | varchar(8) |  |  |
| `actor_user_id` | bigint | yes |  |
| `run_id` | uuid | yes |  |
| `tool_execution_id` | bigint | yes |  |
| `action` | varchar(80) |  |  |
| `entity_type` | varchar(40) |  |  |
| `entity_id` | varchar(64) | yes |  |
| `changes` | jsonb |  | `'{}'::jsonb` |
| `policy_passed` | boolean | yes |  |
| `policy_refs` | jsonb | yes |  |
| `approval_required` | boolean | yes |  |
| `approval_request_id` | uuid | yes |  |
| `outcome` | varchar(9) |  |  |
| `prev_hash` | varchar(64) | yes |  |
| `row_hash` | varchar(64) |  |  |

**Primary key** (1)

- `pk_audit_logs`: `(id)`

**Foreign keys** (4)

- `fk_audit_logs_actor_user_id`: `(actor_user_id) REFERENCES users(id)`
- `fk_audit_logs_approval_request_id`: `(approval_request_id) REFERENCES approval_requests(id)`
- `fk_audit_logs_run_id`: `(run_id) REFERENCES workflow_runs(id)`
- `fk_audit_logs_tool_execution_id`: `(tool_execution_id) REFERENCES tool_executions(id)`

**Unique constraints** (1)

- `uq_audit_logs_row_hash`: `(row_hash)`

**CHECK constraints** (4)

- `ck_audit_logs_actor_type`: `actor_type IN ('user', 'system', 'workflow')`
- `ck_audit_logs_outcome`: `outcome IN ('succeeded', 'failed', 'blocked')`
- `ck_audit_logs_prev_hash_sha256`: `(prev_hash IS NULL) OR (prev_hash ~ '^[0-9a-f]{64}$')`
- `ck_audit_logs_row_hash_sha256`: `row_hash ~ '^[0-9a-f]{64}$'`

**Indexes** (4, excluding those backing PK/unique constraints)

- `ix_audit_logs_entity`: `audit_logs USING btree (entity_type, entity_id)`
- `ix_audit_logs_occurred_at`: `audit_logs USING btree (occurred_at)`
- `ix_audit_logs_run_id`: `audit_logs USING btree (run_id)`
- `ix_audit_logs_tool_execution_id`: `audit_logs USING btree (tool_execution_id)`

**Triggers** (2)

- `audit_logs_no_truncate`: `audit_logs_no_truncate BEFORE TRUNCATE ON public.audit_logs FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_reject_mutation()`
- `audit_logs_no_update_delete`: `audit_logs_no_update_delete BEFORE DELETE OR UPDATE ON public.audit_logs FOR EACH ROW EXECUTE FUNCTION audit_logs_reject_mutation()`

### `domain_events`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `event_type` | varchar(60) |  |  |
| `aggregate_type` | varchar(40) |  |  |
| `aggregate_id` | bigint |  |  |
| `payload` | jsonb |  |  |
| `status` | varchar(10) |  |  |
| `attempts` | integer |  | `0` |
| `available_at` | timestamptz |  | `now()` |
| `last_error` | text | yes |  |
| `causation_tool_execution_id` | bigint | yes |  |
| `processed_at` | timestamptz | yes |  |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_domain_events`: `(id)`

**Foreign keys** (1)

- `fk_domain_events_causation_tool_execution_id`: `(causation_tool_execution_id) REFERENCES tool_executions(id)`

**CHECK constraints** (3)

- `ck_domain_events_attempts_nonnegative`: `attempts >= 0`
- `ck_domain_events_processed_has_timestamp`: `(status <> 'processed') OR (processed_at IS NOT NULL)`
- `ck_domain_events_status`: `status IN ('pending', 'processing', 'processed', 'failed', 'dead')`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_domain_events_claim`: `domain_events USING btree (status, available_at)`

### `llm_calls`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `run_id` | uuid | yes |  |
| `step_id` | bigint | yes |  |
| `provider` | varchar(40) |  |  |
| `model` | varchar(100) |  |  |
| `purpose` | varchar(12) |  |  |
| `prompt_version` | varchar(40) |  |  |
| `input_tokens` | integer |  | `0` |
| `output_tokens` | integer |  | `0` |
| `cache_read_tokens` | integer |  | `0` |
| `latency_ms` | integer |  |  |
| `cost_usd` | numeric(12,6) |  | `0` |
| `status` | varchar(14) |  |  |
| `attempt` | integer |  | `1` |
| `request_hash` | varchar(64) |  |  |
| `output_json` | jsonb | yes |  |
| `error_detail` | text | yes |  |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_llm_calls`: `(id)`

**Foreign keys** (2)

- `fk_llm_calls_run_id`: `(run_id) REFERENCES workflow_runs(id)`
- `fk_llm_calls_step_id`: `(step_id) REFERENCES workflow_steps(id)`

**CHECK constraints** (4)

- `ck_llm_calls_latency_nonnegative`: `latency_ms >= 0`
- `ck_llm_calls_purpose`: `purpose IN ('understand', 'select', 'disambiguate', 'explain', 'tool_loop')`
- `ck_llm_calls_status`: `status IN ('ok', 'timeout', 'rate_limited', 'invalid_output', 'provider_error', 'refused')`
- `ck_llm_calls_tokens_nonnegative`: `(input_tokens >= 0) AND (output_tokens >= 0) AND (cache_read_tokens >= 0)`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_llm_calls_run_id`: `llm_calls USING btree (run_id)`

### `tool_executions`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `run_id` | uuid |  |  |
| `step_id` | bigint | yes |  |
| `tool_name` | varchar(60) |  |  |
| `tool_version` | integer |  | `1` |
| `actor_user_id` | bigint |  |  |
| `idempotency_key` | varchar(64) |  |  |
| `args_redacted` | jsonb |  |  |
| `args_hash` | varchar(64) |  |  |
| `status` | varchar(21) |  |  |
| `policy_decision` | jsonb | yes |  |
| `approval_request_id` | uuid | yes |  |
| `result` | jsonb | yes |  |
| `error_code` | varchar(60) | yes |  |
| `error_detail` | text | yes |  |
| `attempt` | integer |  | `1` |
| `started_at` | timestamptz |  | `now()` |
| `finished_at` | timestamptz | yes |  |
| `duration_ms` | integer | yes |  |

**Primary key** (1)

- `pk_tool_executions`: `(id)`

**Foreign keys** (4)

- `fk_tool_executions_actor_user_id`: `(actor_user_id) REFERENCES users(id)`
- `fk_tool_executions_approval_request_id`: `(approval_request_id) REFERENCES approval_requests(id)`
- `fk_tool_executions_run_id`: `(run_id) REFERENCES workflow_runs(id)`
- `fk_tool_executions_step_id`: `(step_id) REFERENCES workflow_steps(id)`

**CHECK constraints** (3)

- `ck_tool_executions_args_hash_sha256`: `args_hash ~ '^[0-9a-f]{64}$'`
- `ck_tool_executions_attempt_positive`: `attempt >= 1`
- `ck_tool_executions_status`: `status IN ('rejected_unknown_tool', 'validation_failed', 'unauthorized', 'policy_denied', 'approval_required', 'succeeded', 'failed', 'verification_failed')`

**Indexes** (3, excluding those backing PK/unique constraints)

- `ix_tool_executions_run_id`: `tool_executions USING btree (run_id)`
- `ix_tool_executions_tool_status`: `tool_executions USING btree (tool_name, status)`
- `uq_tool_executions_succeeded_key`: `UNIQUE tool_executions USING btree (idempotency_key) WHERE (status = 'succeeded')`

### `workflow_runs`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | uuid |  | `gen_random_uuid()` |
| `idempotency_key` | varchar(128) | yes |  |
| `request_hash` | varchar(64) |  |  |
| `actor_user_id` | bigint |  |  |
| `system_config` | varchar(13) |  |  |
| `channel` | varchar(9) |  |  |
| `request_text` | text |  |  |
| `request_payload` | jsonb |  | `'{}'::jsonb` |
| `workflow_type` | varchar(7) | yes |  |
| `intent` | varchar(60) | yes |  |
| `status` | varchar(19) |  |  |
| `current_node` | varchar(60) | yes |  |
| `outcome` | jsonb | yes |  |
| `error_code` | varchar(60) | yes |  |
| `error_detail` | text | yes |  |
| `parent_run_id` | uuid | yes |  |
| `trigger_event_id` | bigint | yes |  |
| `started_at` | timestamptz |  | `now()` |
| `finished_at` | timestamptz | yes |  |
| `llm_input_tokens` | integer |  | `0` |
| `llm_output_tokens` | integer |  | `0` |
| `llm_cost_usd` | numeric(12,6) |  | `0` |
| `updated_at` | timestamptz |  | `now()` |
| `created_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_workflow_runs`: `(id)`

**Foreign keys** (3)

- `fk_workflow_runs_actor_user_id`: `(actor_user_id) REFERENCES users(id)`
- `fk_workflow_runs_parent_run_id`: `(parent_run_id) REFERENCES workflow_runs(id)`
- `fk_workflow_runs_trigger_event_id`: `(trigger_event_id) REFERENCES domain_events(id)`

**Unique constraints** (1)

- `uq_workflow_runs_actor_user_id_idempotency_key`: `(actor_user_id, idempotency_key)`

**CHECK constraints** (8)

- `ck_workflow_runs_channel`: `channel IN ('api', 'ui', 'benchmark', 'event')`
- `ck_workflow_runs_finished_after_started`: `(finished_at IS NULL) OR (finished_at >= started_at)`
- `ck_workflow_runs_request_hash_sha256`: `request_hash ~ '^[0-9a-f]{64}$'`
- `ck_workflow_runs_request_text_length`: `char_lengthrequest_text <= 4000`
- `ck_workflow_runs_status`: `status IN ('received', 'running', 'awaiting_approval', 'completed', 'needs_clarification', 'escalated', 'rejected', 'failed', 'cancelled')`
- `ck_workflow_runs_system_config`: `system_config IN ('deterministic', 'basic_llm', 'flowops', 'direct')`
- `ck_workflow_runs_terminal_has_finished_at`: `(status NOT IN ('completed', 'needs_clarification', 'escalated', 'rejected', 'failed', 'cancelled')) OR (finished_at IS NOT NULL)`
- `ck_workflow_runs_workflow_type`: `workflow_type IN ('sales', 'support', 'finance', 'cross')`

**Indexes** (3, excluding those backing PK/unique constraints)

- `ix_workflow_runs_created_at`: `workflow_runs USING btree (created_at)`
- `ix_workflow_runs_parent_run_id`: `workflow_runs USING btree (parent_run_id)`
- `ix_workflow_runs_status`: `workflow_runs USING btree (status)`

### `workflow_steps`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `run_id` | uuid |  |  |
| `seq` | integer |  |  |
| `node` | varchar(60) |  |  |
| `status` | varchar(11) |  |  |
| `attempt` | integer |  | `1` |
| `input_summary` | jsonb | yes |  |
| `output_summary` | jsonb | yes |  |
| `error_code` | varchar(60) | yes |  |
| `error_detail` | text | yes |  |
| `started_at` | timestamptz |  | `now()` |
| `finished_at` | timestamptz | yes |  |
| `duration_ms` | integer | yes |  |

**Primary key** (1)

- `pk_workflow_steps`: `(id)`

**Foreign keys** (1)

- `fk_workflow_steps_run_id`: `(run_id) REFERENCES workflow_runs(id)`

**Unique constraints** (1)

- `uq_workflow_steps_run_id_seq`: `(run_id, seq)`

**CHECK constraints** (2)

- `ck_workflow_steps_attempt_positive`: `attempt >= 1`
- `ck_workflow_steps_status`: `status IN ('started', 'succeeded', 'failed', 'skipped', 'interrupted')`

## Other tables


### `demo_install`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `name` | varchar(20) |  |  |
| `marked_at` | timestamptz |  |  |
| `last_reset_at` | timestamptz |  |  |
| `resets` | integer |  | `0` |

**Primary key** (1)

- `pk_demo_install`: `(name)`

### `enquiries`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `reference` | varchar(13) |  |  |
| `contact_name` | varchar(160) |  |  |
| `company_name` | varchar(200) |  |  |
| `email` | varchar(254) | yes |  |
| `phone` | varchar(32) | yes |  |
| `message` | varchar(2000) |  |  |
| `product_id` | bigint |  |  |
| `quantity` | integer |  |  |
| `status` | varchar(13) |  |  |
| `review_reason` | varchar(19) | yes |  |
| `hide_identity` | boolean |  | `false` |
| `company_id` | bigint | yes |  |
| `lead_id` | bigint | yes |  |
| `quote_id` | bigint | yes |  |
| `received_at` | timestamptz |  |  |
| `cleared_at` | timestamptz | yes |  |
| `created_at` | timestamptz |  | `now()` |
| `updated_at` | timestamptz |  | `now()` |
| `version` | integer |  | `1` |

**Primary key** (1)

- `pk_enquiries`: `(id)`

**Foreign keys** (4)

- `fk_enquiries_company_id_companies`: `(company_id) REFERENCES companies(id)`
- `fk_enquiries_lead_id_leads`: `(lead_id) REFERENCES leads(id)`
- `fk_enquiries_product_id_products`: `(product_id) REFERENCES products(id)`
- `fk_enquiries_quote_id_quotes`: `(quote_id) REFERENCES quotes(id)`

**Unique constraints** (1)

- `uq_enquiries_reference`: `(reference)`

**CHECK constraints** (5)

- `ck_enquiries_email_lowercase`: `email = lower(email)`
- `ck_enquiries_quantity_positive`: `quantity > 0`
- `ck_enquiries_review_has_reason`: `(status <> 'needs_review') OR (review_reason IS NOT NULL)`
- `ck_enquiries_review_reason`: `review_reason IN ('possible_duplicate', 'existing_company', 'known_contact', 'company_unclear', 'open_lead', 'product_unavailable', 'below_minimum_score')`
- `ck_enquiries_status`: `status IN ('received', 'quote_drafted', 'needs_review', 'quarantined', 'closed')`

**Indexes** (6, excluding those backing PK/unique constraints)

- `ix_enquiries_company_id`: `enquiries USING btree (company_id)`
- `ix_enquiries_email`: `enquiries USING btree (email)`
- `ix_enquiries_lead_id`: `enquiries USING btree (lead_id)`
- `ix_enquiries_product_id`: `enquiries USING btree (product_id)`
- `ix_enquiries_quote_id`: `enquiries USING btree (quote_id)`
- `ix_enquiries_status`: `enquiries USING btree (status)`

### `mfa_recovery_codes`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `user_id` | bigint |  |  |
| `code_hash` | varchar(64) |  |  |
| `created_at` | timestamptz |  | `now()` |
| `used_at` | timestamptz | yes |  |
| `revoked_at` | timestamptz | yes |  |

**Primary key** (1)

- `pk_mfa_recovery_codes`: `(id)`

**Foreign keys** (1)

- `fk_mfa_recovery_codes_user_id_users`: `(user_id) REFERENCES users(id)`

**Unique constraints** (1)

- `uq_mfa_recovery_codes_code_hash`: `(code_hash)`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_mfa_recovery_codes_user_id`: `mfa_recovery_codes USING btree (user_id)`

### `notifications`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `kind` | varchar(40) |  |  |
| `dedupe_key` | varchar(200) |  |  |
| `recipient_user_id` | bigint | yes |  |
| `recipient_email` | varchar(254) |  |  |
| `subject` | varchar(200) |  |  |
| `body_text` | text |  |  |
| `body_html` | text |  |  |
| `status` | varchar(7) |  |  |
| `attempts` | integer |  | `0` |
| `next_attempt_at` | timestamptz |  | `now()` |
| `last_error` | varchar(500) | yes |  |
| `sent_at` | timestamptz | yes |  |
| `created_at` | timestamptz |  | `now()` |
| `updated_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_notifications`: `(id)`

**Foreign keys** (1)

- `fk_notifications_recipient_user_id_users`: `(recipient_user_id) REFERENCES users(id)`

**Unique constraints** (1)

- `uq_notifications_dedupe_key`: `(dedupe_key)`

**CHECK constraints** (3)

- `ck_notifications_attempts_nonnegative`: `attempts >= 0`
- `ck_notifications_sent_has_timestamp`: `(status <> 'sent') OR (sent_at IS NOT NULL)`
- `ck_notifications_status`: `status IN ('pending', 'sent', 'failed', 'dead')`

**Indexes** (2, excluding those backing PK/unique constraints)

- `ix_notifications_due`: `notifications USING btree (next_attempt_at) WHERE (status IN ('pending', 'failed'))`
- `ix_notifications_recipient_user_id`: `notifications USING btree (recipient_user_id)`

### `password_reset_tokens`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `user_id` | bigint |  |  |
| `token_hash` | varchar(64) |  |  |
| `expires_at` | timestamptz |  |  |
| `used_at` | timestamptz | yes |  |
| `requested_ip` | varchar(64) | yes |  |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_password_reset_tokens`: `(id)`

**Foreign keys** (1)

- `fk_password_reset_tokens_user_id_users`: `(user_id) REFERENCES users(id)`

**Unique constraints** (1)

- `uq_password_reset_tokens_token_hash`: `(token_hash)`

**Indexes** (1, excluding those backing PK/unique constraints)

- `ix_password_reset_tokens_user_id`: `password_reset_tokens USING btree (user_id)`

### `rate_limit_buckets`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `key` | varchar(160) |  |  |
| `window_start` | timestamptz |  |  |
| `count` | integer |  |  |

**Primary key** (1)

- `pk_rate_limit_buckets`: `(key)`

**CHECK constraints** (1)

- `ck_rate_limit_buckets_count_positive`: `count >= 1`

### `refund_payouts`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `id` | bigint |  | identity (always) |
| `refund_request_id` | bigint |  |  |
| `reference` | varchar(32) |  |  |
| `method` | varchar(6) |  |  |
| `amount` | numeric(14,2) |  |  |
| `paid_on` | date |  |  |
| `recorded_by` | bigint |  |  |
| `note` | varchar(500) | yes |  |
| `created_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_refund_payouts`: `(id)`

**Foreign keys** (2)

- `fk_refund_payouts_recorded_by_users`: `(recorded_by) REFERENCES users(id)`
- `fk_refund_payouts_refund_request_id_refund_requests`: `(refund_request_id) REFERENCES refund_requests(id)`

**Unique constraints** (2)

- `uq_refund_payouts_reference`: `(reference)`
- `uq_refund_payouts_refund_request_id`: `(refund_request_id)`

**CHECK constraints** (2)

- `ck_refund_payouts_amount_positive`: `amount > 0`
- `ck_refund_payouts_method`: `method IN ('neft', 'rtgs', 'imps', 'upi', 'cheque', 'other')`

### `system_alerts`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `condition` | varchar(60) |  |  |
| `firing` | boolean |  | `false` |
| `since` | timestamptz | yes |  |
| `last_notified_at` | timestamptz | yes |  |
| `detail` | varchar(500) | yes |  |
| `updated_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_system_alerts`: `(condition)`

### `system_heartbeats`

| Column | Type | Null | Default / generation |
|---|---|:-:|---|
| `component` | varchar(40) |  |  |
| `last_ok_at` | timestamptz | yes |  |
| `last_error_at` | timestamptz | yes |  |
| `detail` | jsonb |  | `'{}'::jsonb` |
| `updated_at` | timestamptz |  | `now()` |

**Primary key** (1)

- `pk_system_heartbeats`: `(component)`

## Sequences

| Sequence | Start | Used by |
|---|---:|---|
| `credit_note_number_seq` | 1001 | `credit_notes.credit_note_number` = `'CN-' \|\| nextval('credit_note_number_seq')` |
| `customer_number_seq` | 1001 | `customers.customer_number` = `'CUST-' \|\| nextval('customer_number_seq')` |
| `invoice_number_seq` | 1001 | `invoices.invoice_number` = `'INV-' \|\| nextval('invoice_number_seq')` |
| `order_number_seq` | 1001 | `orders.order_number` = `'ORD-' \|\| nextval('order_number_seq')` |
| `quote_number_seq` | 1001 | `quotes.quote_number` = `'QT-' \|\| nextval('quote_number_seq')` |
| `refund_number_seq` | 1001 | `refund_requests.refund_number` = `'RF-' \|\| nextval('refund_number_seq')` |
| `ticket_number_seq` | 1001 | `support_tickets.ticket_number` = `'TCK-' \|\| nextval('ticket_number_seq')` |

## Views

### `invoice_balances`

```sql
SELECT id AS invoice_id,
    invoice_number,
    customer_id,
    status,
    reconciliation_status,
    due_date,
    total_amount,
    amount_paid,
    amount_refunded,
    amount_credited,
    (amount_paid - amount_refunded) AS net_paid,
    (((total_amount - amount_credited) - amount_paid) + amount_refunded) AS outstanding
   FROM invoices;
```


## Functions

### `audit_logs_reject_mutation()`

```sql
BEGIN
            RAISE EXCEPTION 'audit_logs is append-only: % rejected', TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END
```


## Privileges of the application role (`flowops_app_role`)

| Relation | SELECT | INSERT | UPDATE | DELETE | TRUNCATE |
|---|:-:|:-:|:-:|:-:|:-:|
| `approval_requests` | ✔ | ✔ | ✔ | — | — |
| `audit_logs` | ✔ | ✔ | — | — | — |
| `business_policies` | ✔ | ✔ | ✔ | — | — |
| `companies` | ✔ | ✔ | ✔ | — | — |
| `contacts` | ✔ | ✔ | ✔ | — | — |
| `credit_notes` | ✔ | ✔ | ✔ | — | — |
| `customers` | ✔ | ✔ | ✔ | — | — |
| `demo_install` | ✔ | — | — | — | — |
| `domain_events` | ✔ | ✔ | ✔ | — | — |
| `enquiries` | ✔ | ✔ | ✔ | — | — |
| `escalations` | ✔ | ✔ | ✔ | — | — |
| `invoice_balances` | ✔ | — | — | — | — |
| `invoices` | ✔ | ✔ | ✔ | — | — |
| `leads` | ✔ | ✔ | ✔ | — | — |
| `llm_calls` | ✔ | ✔ | ✔ | — | — |
| `mfa_recovery_codes` | ✔ | ✔ | ✔ | — | — |
| `notifications` | ✔ | ✔ | ✔ | — | — |
| `opportunities` | ✔ | ✔ | ✔ | — | — |
| `order_lines` | ✔ | ✔ | ✔ | — | — |
| `orders` | ✔ | ✔ | ✔ | — | — |
| `password_reset_tokens` | ✔ | ✔ | ✔ | — | — |
| `payment_allocations` | ✔ | ✔ | ✔ | — | — |
| `payments` | ✔ | ✔ | ✔ | — | — |
| `policy_chunks` | ✔ | ✔ | ✔ | — | — |
| `policy_documents` | ✔ | ✔ | ✔ | — | — |
| `products` | ✔ | ✔ | ✔ | — | — |
| `quote_lines` | ✔ | ✔ | ✔ | — | — |
| `quotes` | ✔ | ✔ | ✔ | — | — |
| `rate_limit_buckets` | ✔ | ✔ | ✔ | — | — |
| `refund_payouts` | ✔ | ✔ | — | — | — |
| `refund_requests` | ✔ | ✔ | ✔ | — | — |
| `sim_gateway_payouts` | ✔ | ✔ | ✔ | — | — |
| `support_tickets` | ✔ | ✔ | ✔ | — | — |
| `system_alerts` | ✔ | ✔ | ✔ | — | — |
| `system_heartbeats` | ✔ | ✔ | ✔ | — | — |
| `tool_executions` | ✔ | ✔ | ✔ | — | — |
| `users` | ✔ | ✔ | ✔ | — | — |
| `workflow_runs` | ✔ | ✔ | ✔ | — | — |
| `workflow_steps` | ✔ | ✔ | ✔ | — | — |

Sequences: `USAGE, SELECT` (so `nextval` works, `setval` does not).
