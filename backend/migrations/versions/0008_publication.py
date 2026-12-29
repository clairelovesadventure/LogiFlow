"""Immutable despatch snapshots and atomic lifecycle events."""

from alembic import op

revision = "0008_publication"
down_revision = "0007_exact_targets"


def upgrade() -> None:
    # Invalid Bronze bytes must not abort evaluation of independent lines.
    op.execute("""CREATE FUNCTION publication_document(raw bytea) RETURNS jsonb
        LANGUAGE plpgsql STRICT AS $$
    BEGIN
        RETURN convert_from(raw, 'UTF8')::jsonb;
    EXCEPTION WHEN data_exception THEN
        RETURN NULL;
    END $$""")
    # Include both ends in the FK. A different valid line cannot be substituted.
    op.execute("""ALTER TABLE matching_decisions ADD CONSTRAINT uq_publication_edge
        UNIQUE (id, asn_id, asn_line_number, target_order_id, target_line_number, rule_version)""")
    op.execute("""CREATE TABLE published_despatch_facts (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        asn_id bigint NOT NULL,
        asn_line_number t1_identifier NOT NULL,
        asn_position integer NOT NULL CHECK (asn_position BETWEEN 0 AND 499),
        order_id bigint NOT NULL,
        order_line_number t1_identifier NOT NULL,
        part_number t1_identifier NOT NULL,
        quantity numeric NOT NULL CHECK (
            quantity > 0 AND quantity < 1000000000000 AND scale(quantity) <= 6
        ),
        unit text NOT NULL CHECK (unit IN ('KG','PCE') AND (unit <> 'PCE' OR quantity=trunc(quantity))),
        decision_id bigint NOT NULL,
        rule_version t1_identifier NOT NULL,
        policy_version t1_identifier NOT NULL,
        source_submission_id bigint NOT NULL REFERENCES submissions,
        target_submission_id bigint NOT NULL REFERENCES submissions,
        source_artifact_id bigint NOT NULL REFERENCES source_artifacts,
        target_artifact_id bigint NOT NULL REFERENCES source_artifacts,
        published_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        actor text NOT NULL DEFAULT 'system' CHECK (actor='system'),
        superseded_at timestamptz CHECK (superseded_at >= published_at),
        FOREIGN KEY (asn_id, asn_line_number) REFERENCES despatch_advice_lines,
        FOREIGN KEY (order_id, order_line_number)
            REFERENCES transport_order_lines (order_id, line_number),
        FOREIGN KEY (decision_id, asn_id, asn_line_number, order_id, order_line_number, rule_version)
            REFERENCES matching_decisions
                (id, asn_id, asn_line_number, target_order_id, target_line_number, rule_version)
    )""")
    op.execute("""CREATE UNIQUE INDEX uq_open_despatch ON published_despatch_facts
        (asn_id, asn_line_number) WHERE superseded_at IS NULL""")
    op.execute("CREATE INDEX ix_gold_order ON published_despatch_facts (order_id, id)")
    op.execute("CREATE INDEX ix_gold_history ON published_despatch_facts (asn_id, asn_line_number, id)")
    op.execute("""CREATE TABLE publication_audit (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        publication_id bigint NOT NULL REFERENCES published_despatch_facts,
        event_type text NOT NULL CHECK (event_type IN ('published', 'superseded')),
        occurred_at timestamptz NOT NULL,
        actor text NOT NULL CHECK (actor='system'),
        reason text NOT NULL,
        UNIQUE (publication_id, event_type)
    )""")
    op.execute("""CREATE FUNCTION guard_publication() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP='INSERT' AND NEW.superseded_at IS NULL THEN
            RETURN NEW;
        ELSIF TG_OP='UPDATE' AND OLD.superseded_at IS NULL AND NEW.superseded_at IS NOT NULL
              AND (to_jsonb(OLD) - 'superseded_at') = (to_jsonb(NEW) - 'superseded_at')
              AND scale(OLD.quantity)=scale(NEW.quantity) THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'Invalid publication transition';
    END $$""")
    op.execute("""CREATE TRIGGER guard_publication BEFORE INSERT OR UPDATE OR DELETE
        ON published_despatch_facts FOR EACH ROW EXECUTE FUNCTION guard_publication()""")
    op.execute("""CREATE FUNCTION guard_publication_history() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP='INSERT' AND pg_trigger_depth()=2 THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'Publication history is protected';
    END $$""")
    op.execute("""CREATE TRIGGER protect_events BEFORE INSERT OR UPDATE OR DELETE
        ON publication_audit FOR EACH ROW EXECUTE FUNCTION guard_publication_history()""")
    for table in ("published_despatch_facts", "publication_audit"):
        op.execute(f"""CREATE TRIGGER prevent_truncate BEFORE TRUNCATE ON {table}
            EXECUTE FUNCTION guard_publication_history()""")
    op.execute("""CREATE FUNCTION audit_publication() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        INSERT INTO publication_audit(publication_id, event_type, occurred_at, actor, reason)
        VALUES (NEW.id, CASE WHEN TG_OP='INSERT' THEN 'published' ELSE 'superseded' END,
                coalesce(NEW.superseded_at, NEW.published_at), NEW.actor,
                CASE WHEN TG_OP='INSERT' THEN 'version_created' ELSE 'version_retired' END);
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Missing publication audit event';
        END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER audit_publication AFTER INSERT OR UPDATE
        ON published_despatch_facts FOR EACH ROW EXECUTE FUNCTION audit_publication()""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM published_despatch_facts) OR EXISTS (SELECT FROM publication_audit) THEN
            RAISE EXCEPTION 'Cannot downgrade with publication history';
        END IF;
    END $$""")
    op.execute("DROP FUNCTION publication_document(bytea)")
    op.drop_table("publication_audit")
    op.drop_table("published_despatch_facts")
    op.execute("DROP FUNCTION audit_publication()")
    op.execute("DROP FUNCTION guard_publication()")
    op.execute("DROP FUNCTION guard_publication_history()")
    op.execute("ALTER TABLE matching_decisions DROP CONSTRAINT uq_publication_edge")
