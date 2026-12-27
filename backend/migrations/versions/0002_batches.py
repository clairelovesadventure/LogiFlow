"""Bounded T1 batches and child provenance."""

from alembic import op

revision = "0002_batches"
down_revision = "0001_t1"


def upgrade() -> None:
    op.execute("""ALTER TABLE source_artifacts DROP CONSTRAINT source_artifacts_raw_check,
        ADD CONSTRAINT source_artifacts_raw_check CHECK (octet_length(raw) <= 10485760)""")
    op.execute("""CREATE TABLE batch_imports (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        artifact_id bigint NOT NULL REFERENCES source_artifacts,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        completed_at timestamptz,
        status text NOT NULL DEFAULT 'received'
            CHECK (status IN ('received','processing','completed','partial','failed')),
        issues jsonb NOT NULL DEFAULT '[]',
        item_count integer CHECK (item_count >= 0),
        CHECK ((status IN ('received','processing')) = (completed_at IS NULL))
    )""")
    op.execute("""CREATE TABLE batch_items (
        batch_id bigint NOT NULL REFERENCES batch_imports,
        position integer NOT NULL CHECK (position BETWEEN 0 AND 999),
        submission_id bigint UNIQUE REFERENCES submissions,
        issue jsonb,
        PRIMARY KEY (batch_id, position),
        CHECK ((submission_id IS NULL) <> (issue IS NULL))
    )""")


def downgrade() -> None:
    # Validate the narrower limit first. Never truncate existing evidence.
    op.execute("""ALTER TABLE source_artifacts DROP CONSTRAINT source_artifacts_raw_check,
        ADD CONSTRAINT source_artifacts_raw_check CHECK (octet_length(raw) <= 262144)""")
    op.drop_table("batch_items")
    op.drop_table("batch_imports")
