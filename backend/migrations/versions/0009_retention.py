"""Data retention and erasure (Phase 13, gap P10; India's DPDP Act 2023).

``contacts.erased_at``: set when a contact's personal data was erased on request.

``flowops_apply_retention(text_days, email_days)``: run nightly by ``deploy/backup.sh`` as the
owner role (the app role may not call it). For finished runs older than ``text_days`` it clears
what people typed and what tools and the model returned (request text and payload, step
summaries, tool arguments and results, model outputs, error texts) and deletes their LangGraph
checkpoints; it blanks sent or undeliverable email bodies older than ``email_days`` and deletes
password-reset tokens older than 30 days. Ids, statuses, hashes, timings and every business record
(orders, invoices, payments, refunds, credit notes) stay; the audit chain is never touched.

``flowops_erase_contact(contact_id)``: ``SECURITY DEFINER``, callable by the app role (the API
route allows admins and writes the audit row). Replaces the contact's name, email and phone with a
tombstone, and every occurrence of them, as whole values, in tickets, run requests and steps, tool
executions, approvals' notes, escalations, events, emails and model outputs with "[erased]";
deletes the checkpoints of finished runs that mentioned them. Not changed: company names, business
and accounting records (kept 8 years by law), approval payloads (their hash authorises the action)
and the audit trail (its emails and phones were masked when written).

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "flowops_app_role"
CLEARED = "[cleared after the retention period]"
TERMINAL = "('completed', 'needs_clarification', 'escalated', 'rejected', 'failed', 'cancelled')"

# (table, column, is_jsonb): every place free text about a person can end up. test_retention.py
# keeps this list honest: each text or JSON column must be classified there.
SCRUBBED = (
    ("support_tickets", "subject", False), ("support_tickets", "description", False),
    ("support_tickets", "resolution_summary", False),
    ("workflow_runs", "request_text", False), ("workflow_runs", "request_payload", True),
    ("workflow_runs", "outcome", True), ("workflow_runs", "error_detail", False),
    ("workflow_steps", "input_summary", True), ("workflow_steps", "output_summary", True),
    ("workflow_steps", "error_detail", False),
    ("tool_executions", "args_redacted", True), ("tool_executions", "result", True),
    ("tool_executions", "error_detail", False),
    ("llm_calls", "output_json", True), ("llm_calls", "error_detail", False),
    ("approval_requests", "reason", False), ("approval_requests", "decision_note", False),
    ("escalations", "details", True), ("escalations", "resolution_note", False),
    ("domain_events", "payload", True), ("domain_events", "last_error", False),
    ("notifications", "subject", False), ("notifications", "body_text", False),
    ("notifications", "body_html", False),
    ("leads", "disqualification_reason", False),
)


def _scrub_statements() -> str:
    lines = []
    for table, column, is_json in SCRUBBED:
        if is_json:
            setter = f"regexp_replace({column}::text, re, '\\1[erased]', 'gi')::jsonb"
            where = f"{column}::text ~* re"
        else:
            setter = f"regexp_replace({column}, re, '\\1[erased]', 'gi')"
            where = f"{column} ~* re"
        lines.append(f"""
  UPDATE {table} SET {column} = {setter} WHERE {where};
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n > 0 THEN counts := counts || jsonb_build_object('{table}.{column}', n); END IF;""")
    return "".join(lines)


RETENTION = rf"""
CREATE FUNCTION flowops_apply_retention(text_days integer, email_days integer)
RETURNS jsonb LANGUAGE plpgsql SET search_path = public, pg_temp AS $fn$
DECLARE
  old_runs uuid[];
  counts jsonb := '{{}}'::jsonb;
  n integer;
BEGIN
  IF text_days < 30 OR email_days < 7 THEN
    RAISE EXCEPTION 'retention too short: texts need at least 30 days, emails at least 7';
  END IF;
  SELECT coalesce(array_agg(id), '{{}}') INTO old_runs FROM workflow_runs
   WHERE status IN {TERMINAL} AND updated_at < now() - make_interval(days => text_days)
     AND request_text <> '{CLEARED}';
  UPDATE workflow_runs SET request_text = '{CLEARED}', request_payload = '{{}}'::jsonb,
         error_detail = NULL WHERE id = ANY(old_runs);
  GET DIAGNOSTICS n = ROW_COUNT; counts := counts || jsonb_build_object('runs', n);
  UPDATE workflow_steps SET input_summary = NULL, output_summary = NULL, error_detail = NULL
   WHERE run_id = ANY(old_runs);
  GET DIAGNOSTICS n = ROW_COUNT; counts := counts || jsonb_build_object('steps', n);
  UPDATE tool_executions SET args_redacted = '{{}}'::jsonb, result = NULL, error_detail = NULL
   WHERE run_id = ANY(old_runs);
  GET DIAGNOSTICS n = ROW_COUNT; counts := counts || jsonb_build_object('tool_executions', n);
  UPDATE llm_calls SET output_json = NULL, error_detail = NULL WHERE run_id = ANY(old_runs);
  GET DIAGNOSTICS n = ROW_COUNT; counts := counts || jsonb_build_object('llm_calls', n);
  IF to_regclass('langgraph.checkpoints') IS NOT NULL THEN
    DELETE FROM langgraph.checkpoint_writes WHERE thread_id = ANY(old_runs::text[]);
    DELETE FROM langgraph.checkpoint_blobs WHERE thread_id = ANY(old_runs::text[]);
    DELETE FROM langgraph.checkpoints WHERE thread_id = ANY(old_runs::text[]);
    GET DIAGNOSTICS n = ROW_COUNT; counts := counts || jsonb_build_object('checkpoints', n);
  END IF;
  UPDATE notifications SET body_text = '{CLEARED}', body_html = ''
   WHERE status IN ('sent', 'dead') AND updated_at < now() - make_interval(days => email_days)
     AND body_text <> '{CLEARED}';
  GET DIAGNOSTICS n = ROW_COUNT; counts := counts || jsonb_build_object('emails', n);
  DELETE FROM password_reset_tokens WHERE created_at < now() - interval '30 days';
  GET DIAGNOSTICS n = ROW_COUNT; counts := counts || jsonb_build_object('reset_tokens', n);
  RETURN counts;
END
$fn$;
REVOKE ALL ON FUNCTION flowops_apply_retention(integer, integer) FROM PUBLIC;
"""

ERASE = rf"""
CREATE FUNCTION flowops_erase_contact(p_contact_id bigint)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
DECLARE
  c contacts%ROWTYPE;
  alts text;
  re text;
  runs uuid[];
  counts jsonb := '{{}}'::jsonb;
  n integer;
BEGIN
  SELECT * INTO c FROM contacts WHERE id = p_contact_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'no contact with id %', p_contact_id USING ERRCODE = 'no_data_found';
  END IF;
  IF c.erased_at IS NOT NULL THEN
    RAISE EXCEPTION 'contact % was already erased', p_contact_id USING ERRCODE = 'unique_violation';
  END IF;
  -- Each value escaped for the regular expression; values shorter than 3 characters are skipped.
  SELECT string_agg(regexp_replace(v, '([.*+?^${{}}()|\[\]\\])', '\\\1', 'g'), '|') INTO alts
    FROM unnest(ARRAY[btrim(c.full_name), btrim(c.email), btrim(c.phone)]) AS v
   WHERE v IS NOT NULL AND length(v) >= 3;
  IF alts IS NOT NULL THEN
    -- Whole values only: a non-alphanumeric character (or the start) before, and one (or the end)
    -- after, so "Ravi Kumar" does not touch "Ravi Kumaran". The lookahead lets two occurrences
    -- separated by one character both match.
    re := '(^|[^[:alnum:]])(' || alts || ')(?=$|[^[:alnum:]])';
    SELECT coalesce(array_agg(id), '{{}}') INTO runs FROM workflow_runs
     WHERE status IN {TERMINAL} AND (request_text ~* re OR request_payload::text ~* re);
    {_scrub_statements()}
    IF to_regclass('langgraph.checkpoints') IS NOT NULL THEN
      DELETE FROM langgraph.checkpoint_writes WHERE thread_id = ANY(runs::text[]);
      DELETE FROM langgraph.checkpoint_blobs WHERE thread_id = ANY(runs::text[]);
      DELETE FROM langgraph.checkpoints WHERE thread_id = ANY(runs::text[]);
      GET DIAGNOSTICS n = ROW_COUNT;
      IF n > 0 THEN counts := counts || jsonb_build_object('checkpoints', n); END IF;
    END IF;
  END IF;
  UPDATE contacts SET full_name = 'Erased contact #' || id,
         email = 'erased-' || id || '@erased.invalid', phone = NULL, title = NULL,
         erased_at = now(), updated_at = now()
   WHERE id = p_contact_id;
  RETURN counts;
END
$fn$;
REVOKE ALL ON FUNCTION flowops_erase_contact(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION flowops_erase_contact(bigint) TO {APP_ROLE};
"""


def upgrade() -> None:
    op.add_column("contacts", sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(RETENTION)
    op.execute(ERASE)


def downgrade() -> None:
    op.execute("DROP FUNCTION flowops_erase_contact(bigint)")
    op.execute("DROP FUNCTION flowops_apply_retention(integer, integer)")
    op.drop_column("contacts", "erased_at")
