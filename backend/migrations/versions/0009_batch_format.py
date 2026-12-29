"""Distinguish original JSON arrays from versioned CSV derivations."""

from alembic import op

revision = "0009_batch_format"
down_revision = "0008_publication"


def upgrade() -> None:
    op.execute("""ALTER TABLE batch_imports
        ADD COLUMN format text NOT NULL DEFAULT 'json',
        ADD COLUMN adapter_version text NOT NULL DEFAULT 't1.json.v1',
        ADD CONSTRAINT batch_adapter CHECK (
            (format='json' AND adapter_version='t1.json.v1') OR
            (format='csv' AND adapter_version='t1.csv.v1')
        )""")
    # Losing a CSV link would make the derived child look like standalone
    # JSON. Keep this identity fixed while allowing normal batch progress.
    op.execute("""CREATE FUNCTION protect_csv_lineage() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP='TRUNCATE' THEN
            IF EXISTS (SELECT FROM batch_imports WHERE format='csv') THEN
                RAISE EXCEPTION 'Cannot remove CSV record lineage';
            END IF;
            RETURN NULL;
        ELSIF TG_TABLE_NAME='batch_imports' THEN
            IF (OLD.format,OLD.adapter_version,OLD.artifact_id)
               IS DISTINCT FROM (NEW.format,NEW.adapter_version,NEW.artifact_id)
               AND (OLD.format='csv' OR NEW.format='csv') THEN
                RAISE EXCEPTION 'Cannot replace CSV batch identity';
            END IF;
        ELSIF EXISTS (SELECT FROM batch_imports WHERE id=OLD.batch_id AND format='csv') THEN
            RAISE EXCEPTION 'Cannot remove or replace CSV record lineage';
        END IF;
        IF TG_OP='DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER protect_csv_batch BEFORE UPDATE OF format,adapter_version,artifact_id
        ON batch_imports FOR EACH ROW EXECUTE FUNCTION protect_csv_lineage()""")
    op.execute("""CREATE TRIGGER protect_csv_truncate BEFORE TRUNCATE
        ON batch_items EXECUTE FUNCTION protect_csv_lineage()""")
    op.execute("""CREATE TRIGGER protect_csv_item BEFORE UPDATE OR DELETE
        ON batch_items FOR EACH ROW EXECUTE FUNCTION protect_csv_lineage()""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM batch_imports WHERE format='csv') THEN
            RAISE EXCEPTION 'Cannot downgrade with CSV lineage';
        END IF;
    END $$""")
    op.execute("DROP TRIGGER protect_csv_truncate ON batch_items")
    op.execute("DROP TRIGGER protect_csv_item ON batch_items")
    op.execute("DROP TRIGGER protect_csv_batch ON batch_imports")
    op.execute("DROP FUNCTION protect_csv_lineage()")
    op.execute("ALTER TABLE batch_imports DROP CONSTRAINT batch_adapter, DROP COLUMN adapter_version, DROP COLUMN format")
