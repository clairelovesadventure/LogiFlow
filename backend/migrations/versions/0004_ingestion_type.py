"""Keep the requested ingestion route independent of logical message identity."""

from alembic import op

revision = "0004_ingestion_type"
down_revision = "0003_status"


def upgrade() -> None:
    op.execute("""ALTER TABLE submissions ADD COLUMN ingestion_type text
        CHECK (ingestion_type IN ('T1', 'STATUS'))""")
    op.execute("""UPDATE submissions s SET ingestion_type = m.message_type
        FROM logical_messages m WHERE m.id = s.logical_message_id""")
    # At revision 0003 only T1 supported batches. Standalone failures stay unknown.
    op.execute("""UPDATE submissions s SET ingestion_type = 'T1'
        FROM batch_items i WHERE i.submission_id = s.id AND s.ingestion_type IS NULL""")
    op.execute("""CREATE INDEX ix_trip_event_page
        ON transport_status_events (trip_id, event_time, id)""")


def downgrade() -> None:
    op.drop_index("ix_trip_event_page", table_name="transport_status_events")
    op.drop_column("submissions", "ingestion_type")
