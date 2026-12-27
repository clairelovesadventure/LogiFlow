"""Issuer-scoped despatch advices and unresolved line assertions."""

from alembic import op

revision = "0005_asn"
down_revision = "0004_ingestion_type"


def upgrade() -> None:
    op.execute("""CREATE TABLE despatch_advices (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now(),
        source t1_identifier NOT NULL,
        advice_number t1_identifier NOT NULL,
        supplier_code t1_identifier NOT NULL,
        plant_code t1_identifier NOT NULL,
        dispatch_date date NOT NULL,
        shipment_number t1_identifier,
        delivery_number t1_identifier,
        delivery_note_number t1_identifier,
        supplier_duns t1_identifier,
        UNIQUE (source, advice_number),
        UNIQUE (source, id)
    )""")
    # A declared NUMERIC scale would round before CHECK evaluation.
    op.execute("""CREATE TABLE despatch_advice_lines (
        asn_id bigint NOT NULL REFERENCES despatch_advices,
        position integer NOT NULL CHECK (position BETWEEN 0 AND 499),
        line_number t1_identifier NOT NULL,
        part_number t1_identifier NOT NULL,
        quantity numeric NOT NULL CHECK (
            quantity > 0 AND quantity < 1000000000000 AND scale(quantity) <= 6
        ),
        unit text NOT NULL CHECK (unit IN ('PCE','KG')),
        CHECK (unit <> 'PCE' OR quantity = trunc(quantity)),
        order_number t1_identifier,
        order_source t1_identifier,
        order_line_number t1_identifier,
        CHECK (order_number IS NOT NULL OR (order_source IS NULL AND order_line_number IS NULL)),
        PRIMARY KEY (asn_id, line_number),
        UNIQUE (asn_id, position)
    )""")
    op.execute("""ALTER TABLE logical_messages
        DROP CONSTRAINT logical_message_target,
        ADD COLUMN asn_id bigint,
        ADD FOREIGN KEY (source, asn_id) REFERENCES despatch_advices (source, id),
        ADD CONSTRAINT logical_message_target CHECK (
            num_nonnulls(order_id, status_event_id, asn_id) = 1 AND (
                (message_type='T1' AND order_id IS NOT NULL)
                OR (message_type='STATUS' AND status_event_id IS NOT NULL)
                OR (message_type='ASN' AND asn_id IS NOT NULL)
            )
        )""")
    op.execute("""ALTER TABLE submissions
        DROP CONSTRAINT submissions_ingestion_type_check,
        ADD CONSTRAINT submissions_ingestion_type_check CHECK (ingestion_type IN ('T1','STATUS','ASN'))""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM submissions WHERE ingestion_type='ASN')
            OR EXISTS (SELECT FROM despatch_advices) THEN
            RAISE EXCEPTION 'Cannot downgrade with ASN history';
        END IF;
    END $$""")
    op.execute("""ALTER TABLE submissions
        DROP CONSTRAINT submissions_ingestion_type_check,
        ADD CONSTRAINT submissions_ingestion_type_check CHECK (ingestion_type IN ('T1','STATUS'))""")
    op.execute("""ALTER TABLE logical_messages
        DROP CONSTRAINT logical_message_target,
        DROP COLUMN asn_id,
        ADD CONSTRAINT logical_message_target CHECK (
            (message_type='T1' AND order_id IS NOT NULL AND status_event_id IS NULL)
            OR (message_type='STATUS' AND order_id IS NULL AND status_event_id IS NOT NULL)
        )""")
    op.drop_table("despatch_advice_lines")
    op.drop_table("despatch_advices")
