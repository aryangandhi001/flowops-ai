"""Website enquiries (Phase 14): the public form's own table, and its share of data retention.

``enquiries`` holds what an anonymous visitor typed. Nothing else does until a person or the
matching rules turn it into a company, a contact and a lead, so removing the visitor's details
means clearing this one row.

Retention and erasure (migration 0009) are extended by wrapping, not by copying: the two functions
keep their names, signatures and grants, call the original (renamed ``..._core``) and then clear
the matching enquiries. Erasing a contact clears every enquiry sent from that email address and
every enquiry whose message names the person.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "flowops_app_role"
CLEARED = "[cleared after the retention period]"

RETENTION = f"""
CREATE FUNCTION flowops_apply_retention(text_days integer, email_days integer)
RETURNS jsonb LANGUAGE plpgsql SET search_path = public, pg_temp AS $fn$
DECLARE
  counts jsonb;
  n integer;
BEGIN
  counts := flowops_apply_retention_core(text_days, email_days);  -- also checks the minimum periods
  UPDATE enquiries SET contact_name = '{CLEARED}', company_name = '{CLEARED}',
         message = '{CLEARED}', email = NULL, phone = NULL, cleared_at = now(), updated_at = now()
   WHERE cleared_at IS NULL AND received_at < now() - make_interval(days => text_days);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN counts || jsonb_build_object('enquiries', n);
END
$fn$;
REVOKE ALL ON FUNCTION flowops_apply_retention(integer, integer) FROM PUBLIC;
"""

ERASE = f"""
CREATE FUNCTION flowops_erase_contact(p_contact_id bigint)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
DECLARE
  c contacts%ROWTYPE;
  counts jsonb;
  sent integer;
  mentioned integer;
BEGIN
  SELECT * INTO c FROM contacts WHERE id = p_contact_id FOR UPDATE;
  counts := flowops_erase_contact_core(p_contact_id);     -- refuses an unknown or erased contact
  UPDATE enquiries SET contact_name = '[erased]', company_name = '[erased]', message = '[erased]',
         email = NULL, phone = NULL, cleared_at = now(), updated_at = now()
   WHERE cleared_at IS NULL AND email = c.email;
  GET DIAGNOSTICS sent = ROW_COUNT;
  UPDATE enquiries SET message = '[erased]', updated_at = now()
   WHERE cleared_at IS NULL
     AND (position(lower(c.email) in lower(message)) > 0
          OR (length(btrim(c.full_name)) >= 3
              AND position(lower(btrim(c.full_name)) in lower(message)) > 0));
  GET DIAGNOSTICS mentioned = ROW_COUNT;
  IF sent + mentioned > 0 THEN
    counts := counts || jsonb_build_object('enquiries', sent + mentioned);
  END IF;
  RETURN counts;
END
$fn$;
REVOKE ALL ON FUNCTION flowops_erase_contact(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION flowops_erase_contact(bigint) TO {APP_ROLE};
"""


def upgrade() -> None:
    op.create_table(
        "enquiries",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("reference", sa.String(length=13), nullable=False),
        sa.Column("contact_name", sa.String(length=160), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("message", sa.String(length=2000), nullable=False),
        sa.Column("product_id", sa.BigInteger(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=13), nullable=False),
        sa.Column("review_reason", sa.String(length=19), nullable=True),
        sa.Column("hide_identity", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=True),
        sa.Column("lead_id", sa.BigInteger(), nullable=True),
        sa.Column("quote_id", sa.BigInteger(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.CheckConstraint("email = lower(email)", name=op.f("ck_enquiries_email_lowercase")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_enquiries_quantity_positive")),
        sa.CheckConstraint("status <> 'needs_review' OR review_reason IS NOT NULL", name=op.f("ck_enquiries_review_has_reason")),
        sa.CheckConstraint("status IN ('received', 'quote_drafted', 'needs_review', 'quarantined', 'closed')", name=op.f("ck_enquiries_status")),
        sa.CheckConstraint("review_reason IN ('possible_duplicate', 'existing_company', 'known_contact', 'company_unclear', 'open_lead', 'product_unavailable', 'below_minimum_score')", name=op.f("ck_enquiries_review_reason")),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name=op.f("fk_enquiries_product_id_products")),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name=op.f("fk_enquiries_company_id_companies")),
        sa.ForeignKeyConstraint(["lead_id"], ["leads.id"], name=op.f("fk_enquiries_lead_id_leads")),
        sa.ForeignKeyConstraint(["quote_id"], ["quotes.id"], name=op.f("fk_enquiries_quote_id_quotes")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_enquiries")),
        sa.UniqueConstraint("reference", name=op.f("uq_enquiries_reference")),
    )
    for column in ("product_id", "company_id", "lead_id", "quote_id", "status", "email"):
        op.create_index(op.f(f"ix_enquiries_{column}"), "enquiries", [column])
    op.execute("ALTER FUNCTION flowops_apply_retention(integer, integer) "
               "RENAME TO flowops_apply_retention_core")
    op.execute(RETENTION)
    op.execute("ALTER FUNCTION flowops_erase_contact(bigint) RENAME TO flowops_erase_contact_core")
    op.execute(f"REVOKE EXECUTE ON FUNCTION flowops_erase_contact_core(bigint) FROM {APP_ROLE}")
    op.execute(ERASE)


def downgrade() -> None:
    op.execute("DROP FUNCTION flowops_erase_contact(bigint)")
    op.execute("ALTER FUNCTION flowops_erase_contact_core(bigint) RENAME TO flowops_erase_contact")
    op.execute(f"GRANT EXECUTE ON FUNCTION flowops_erase_contact(bigint) TO {APP_ROLE}")
    op.execute("DROP FUNCTION flowops_apply_retention(integer, integer)")
    op.execute("ALTER FUNCTION flowops_apply_retention_core(integer, integer) "
               "RENAME TO flowops_apply_retention")
    op.drop_table("enquiries")
