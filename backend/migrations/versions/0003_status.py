"""Issuer-scoped status events and asserted references."""

from alembic import op

revision = "0003_status"
down_revision = "0002_batches"


def upgrade() -> None:
    op.execute("""CREATE TABLE transport_trips (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now(),
        source t1_identifier NOT NULL,
        trip_reference t1_identifier NOT NULL,
        UNIQUE (source, trip_reference),
        UNIQUE (source, id)
    )""")
    op.execute("""CREATE TABLE transport_status_events (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now(),
        source t1_identifier NOT NULL,
        trip_id bigint NOT NULL,
        event_id t1_identifier NOT NULL,
        event_type text NOT NULL CHECK (event_type IN ('PICKUP','IN_TRANSIT','ARRIVED')),
        event_time timestamptz NOT NULL,
        shipment_number t1_identifier,
        supplier_duns t1_identifier,
        plant_code t1_identifier,
        FOREIGN KEY (source, trip_id) REFERENCES transport_trips (source, id),
        UNIQUE (source, event_id),
        UNIQUE (source, id)
    )""")
    op.execute("""CREATE TABLE status_order_references (
        status_event_id bigint NOT NULL REFERENCES transport_status_events,
        position integer NOT NULL CHECK (position BETWEEN 0 AND 499),
        order_number t1_identifier NOT NULL,
        order_source t1_identifier,
        PRIMARY KEY (status_event_id, position),
        UNIQUE NULLS NOT DISTINCT (status_event_id, order_number, order_source)
    )""")
    op.execute("""ALTER TABLE logical_messages
        DROP CONSTRAINT logical_messages_message_type_check,
        ALTER COLUMN order_id DROP NOT NULL,
        ADD COLUMN status_event_id bigint,
        ADD FOREIGN KEY (source, status_event_id) REFERENCES transport_status_events (source, id),
        ADD CONSTRAINT logical_message_target CHECK (
            (message_type='T1' AND order_id IS NOT NULL AND status_event_id IS NULL)
            OR (message_type='STATUS' AND order_id IS NULL AND status_event_id IS NOT NULL)
        )""")


def downgrade() -> None:
    # Refuse to discard canonical history.
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM transport_trips) THEN
            RAISE EXCEPTION 'Cannot downgrade with transport trips';
        END IF;
    END $$""")
    op.execute("""ALTER TABLE logical_messages
        DROP CONSTRAINT logical_message_target,
        DROP COLUMN status_event_id,
        ALTER COLUMN order_id SET NOT NULL,
        ADD CONSTRAINT logical_messages_message_type_check CHECK (message_type='T1')""")
    for table in ("status_order_references", "transport_status_events", "transport_trips"):
        op.drop_table(table)
