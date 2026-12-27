"""Bind observed orders to canonical assertions without rewriting legacy decisions."""

from alembic import op

revision = "0007_exact_targets"
down_revision = "0006_exact_matching"


def upgrade() -> None:
    op.execute("""ALTER TABLE transport_orders ADD CONSTRAINT uq_observed_order
        UNIQUE (id, source, order_number)""")
    op.execute("""ALTER TABLE status_order_references ADD CONSTRAINT uq_status_assertion
        UNIQUE (status_event_id, position, order_source, order_number)""")
    op.execute("""ALTER TABLE despatch_advice_lines ADD CONSTRAINT uq_asn_assertion
        UNIQUE (asn_id, line_number, order_source, order_number, order_line_number)""")
    # Use the same key on both sides of the decision. Neither the evidence nor
    # a valid order ID alone can establish a relationship.
    op.execute("""ALTER TABLE matching_decisions
        ADD COLUMN conflict_order_id bigint,
        ADD COLUMN observed_order_id bigint GENERATED ALWAYS AS
            (coalesce(target_order_id, conflict_order_id)) STORED,
        ADD COLUMN asserted_source text GENERATED ALWAYS AS (evidence->>'order_source') STORED,
        ADD COLUMN asserted_number text GENERATED ALWAYS AS (evidence->>'order_number') STORED,
        ADD COLUMN asserted_line text GENERATED ALWAYS AS (evidence->>'order_line_number') STORED""")
    # Older decisions can have incorrect targets or lack conflict provenance.
    # Enforce new writes immediately and allow backfill to append corrections.
    op.execute("""ALTER TABLE matching_decisions
        ADD CONSTRAINT decision_observation CHECK (
            (conflict_order_id IS NOT NULL) = (outcome='conflict')
            AND (observed_order_id IS NULL OR (
                asserted_source IS NOT NULL AND asserted_number IS NOT NULL
                AND (kind='STATUS' OR asserted_line IS NOT NULL)
            ))
            AND (target_line_number IS NULL OR target_line_number IS NOT DISTINCT FROM asserted_line)
        ) NOT VALID,
        ADD CONSTRAINT observed_scope FOREIGN KEY (observed_order_id, asserted_source, asserted_number)
            REFERENCES transport_orders (id, source, order_number) NOT VALID,
        ADD CONSTRAINT status_scope FOREIGN KEY
            (status_event_id, reference_position, asserted_source, asserted_number)
            REFERENCES status_order_references (status_event_id, position, order_source, order_number)
            NOT VALID,
        ADD CONSTRAINT asn_scope FOREIGN KEY
            (asn_id, asn_line_number, asserted_source, asserted_number, asserted_line)
            REFERENCES despatch_advice_lines
                (asn_id, line_number, order_source, order_number, order_line_number) NOT VALID""")
    op.execute("""CREATE OR REPLACE VIEW current_matching_decisions AS
        SELECT DISTINCT ON (status_event_id, reference_position, asn_id, asn_line_number) *
        FROM matching_decisions
        ORDER BY status_event_id, reference_position, asn_id, asn_line_number, id DESC""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM matching_decisions WHERE conflict_order_id IS NOT NULL) THEN
            RAISE EXCEPTION 'Cannot downgrade with observed conflict history';
        END IF;
    END $$""")
    op.execute("DROP VIEW current_matching_decisions")
    op.execute("""ALTER TABLE matching_decisions
        DROP COLUMN observed_order_id, DROP COLUMN conflict_order_id,
        DROP COLUMN asserted_source, DROP COLUMN asserted_number, DROP COLUMN asserted_line""")
    op.execute("ALTER TABLE despatch_advice_lines DROP CONSTRAINT uq_asn_assertion")
    op.execute("ALTER TABLE status_order_references DROP CONSTRAINT uq_status_assertion")
    op.execute("ALTER TABLE transport_orders DROP CONSTRAINT uq_observed_order")
    op.execute("""CREATE VIEW current_matching_decisions AS
        SELECT DISTINCT ON (status_event_id, reference_position, asn_id, asn_line_number) *
        FROM matching_decisions
        ORDER BY status_event_id, reference_position, asn_id, asn_line_number, id DESC""")
