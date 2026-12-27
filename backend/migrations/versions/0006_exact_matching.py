"""Typed exact decisions and their current projection."""

from alembic import op

revision = "0006_exact_matching"
down_revision = "0005_asn"


def upgrade() -> None:
    op.execute("""CREATE TABLE matching_decisions (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        kind text NOT NULL CHECK (kind IN ('STATUS','ASN')),
        status_event_id bigint,
        reference_position integer,
        asn_id bigint,
        asn_line_number t1_identifier,
        target_order_id bigint REFERENCES transport_orders,
        target_line_number t1_identifier,
        outcome text NOT NULL CHECK (outcome IN ('matched','pending','unmatched','conflict')),
        reason t1_identifier NOT NULL,
        evidence jsonb NOT NULL CHECK (jsonb_typeof(evidence)='object'),
        rule_version t1_identifier NOT NULL,
        decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        actor text NOT NULL DEFAULT 'system' CHECK (actor='system'),
        FOREIGN KEY (status_event_id, reference_position)
            REFERENCES status_order_references (status_event_id, position) MATCH FULL,
        FOREIGN KEY (asn_id, asn_line_number)
            REFERENCES despatch_advice_lines (asn_id, line_number) MATCH FULL,
        FOREIGN KEY (target_order_id, target_line_number)
            REFERENCES transport_order_lines (order_id, line_number),
        CHECK ((status_event_id IS NOT NULL) = (kind='STATUS')),
        CHECK ((asn_id IS NOT NULL) = (kind='ASN')),
        CHECK ((target_order_id IS NOT NULL) = (outcome='matched')),
        CHECK ((target_line_number IS NOT NULL) = (outcome='matched' AND kind='ASN'))
    )""")
    op.execute("""CREATE INDEX ix_decision_history ON matching_decisions
        (status_event_id, reference_position, asn_id, asn_line_number, id DESC)""")
    op.execute("""CREATE VIEW current_matching_decisions AS
        SELECT DISTINCT ON (status_event_id, reference_position, asn_id, asn_line_number) *
        FROM matching_decisions
        ORDER BY status_event_id, reference_position, asn_id, asn_line_number, id DESC""")
    op.execute("""CREATE INDEX ix_status_assertion ON status_order_references
        (order_source, order_number)""")
    op.execute("""CREATE INDEX ix_asn_assertion ON despatch_advice_lines
        (order_source, order_number)""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM matching_decisions) THEN
            RAISE EXCEPTION 'Cannot downgrade with matching decisions (STATUS or ASN history)';
        END IF;
    END $$""")
    op.drop_index("ix_asn_assertion", table_name="despatch_advice_lines")
    op.drop_index("ix_status_assertion", table_name="status_order_references")
    op.execute("DROP VIEW current_matching_decisions")
    op.drop_table("matching_decisions")
