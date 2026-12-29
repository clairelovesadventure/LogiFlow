"""Append-only advisory ranking snapshots."""

from alembic import op

revision = "0010_candidate_ranking"
down_revision = "0009_batch_format"


def upgrade() -> None:
    op.execute("""ALTER TABLE matching_decisions
        ADD CONSTRAINT ranking_asn_key UNIQUE (id, kind, rule_version, asn_id, asn_line_number),
        ADD CONSTRAINT ranking_status_key UNIQUE (id, kind, rule_version, status_event_id, reference_position)""")
    op.execute("""CREATE TABLE candidate_evaluations (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        decision_id bigint NOT NULL,
        kind text NOT NULL CHECK (kind IN ('ASN','STATUS')),
        rule_version t1_identifier NOT NULL,
        asn_id bigint, asn_line_number t1_identifier,
        status_event_id bigint, reference_position integer,
        CHECK ((kind='ASN') = (asn_id IS NOT NULL)),
        CHECK ((kind='ASN') = (asn_line_number IS NOT NULL)),
        CHECK ((kind='STATUS') = (status_event_id IS NOT NULL)),
        CHECK ((kind='STATUS') = (reference_position IS NOT NULL)),
        FOREIGN KEY (decision_id, kind, rule_version, asn_id, asn_line_number)
            REFERENCES matching_decisions (id, kind, rule_version, asn_id, asn_line_number),
        FOREIGN KEY (decision_id, kind, rule_version, status_event_id, reference_position)
            REFERENCES matching_decisions (id, kind, rule_version, status_event_id, reference_position),
        source_submission_id bigint NOT NULL REFERENCES submissions,
        source_artifact_id bigint NOT NULL REFERENCES source_artifacts,
        source_snapshot jsonb NOT NULL CHECK (jsonb_typeof(source_snapshot)='object'),
        policy_version t1_identifier NOT NULL,
        fingerprint text NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{64}$'),
        retrieval_mode text NOT NULL CHECK (retrieval_mode IN ('skipped','order','line')),
        outcome text NOT NULL CHECK (outcome IN
            ('ranked','ambiguous','no_candidates','insufficient_evidence','blocked','overflow')),
        reason t1_identifier NOT NULL,
        pool_size integer NOT NULL CHECK (pool_size BETWEEN 0 AND 101),
        candidate_count integer NOT NULL CHECK (candidate_count BETWEEN 0 AND 100),
        top_score integer CHECK (top_score BETWEEN 0 AND 100),
        top_tie_count integer NOT NULL CHECK (top_tie_count BETWEEN 0 AND candidate_count),
        CHECK ((outcome='overflow') = (pool_size=101)),
        CHECK ((outcome IN ('ranked','ambiguous')) = (candidate_count>0)),
        CHECK (candidate_count<=pool_size AND (top_score IS NULL)=(candidate_count=0)),
        CHECK ((outcome='ambiguous')=(top_tie_count>1) AND (outcome='ranked')=(top_tie_count=1)),
        evaluated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        actor text NOT NULL DEFAULT 'system' CHECK (actor='system'),
        UNIQUE (id, kind)
    )""")
    op.execute("CREATE INDEX ranking_latest ON candidate_evaluations (decision_id, policy_version, id DESC)")
    op.execute("""CREATE TABLE match_candidates (
        evaluation_id bigint NOT NULL, kind text NOT NULL,
        FOREIGN KEY (evaluation_id, kind) REFERENCES candidate_evaluations (id, kind),
        display_position integer NOT NULL CHECK (display_position BETWEEN 1 AND 100),
        PRIMARY KEY (evaluation_id, display_position),
        target_order_id bigint NOT NULL REFERENCES transport_orders,
        target_line_number t1_identifier,
        CHECK ((kind='ASN')=(target_line_number IS NOT NULL)),
        FOREIGN KEY (target_order_id, target_line_number)
            REFERENCES transport_order_lines (order_id, line_number),
        UNIQUE NULLS NOT DISTINCT (evaluation_id, target_order_id, target_line_number),
        target_submission_id bigint NOT NULL REFERENCES submissions,
        target_artifact_id bigint NOT NULL REFERENCES source_artifacts,
        target_snapshot jsonb NOT NULL CHECK (jsonb_typeof(target_snapshot)='object'),
        score integer NOT NULL CHECK (score BETWEEN 0 AND 100),
        semantic_rank integer NOT NULL CHECK (semantic_rank BETWEEN 1 AND display_position),
        evidence jsonb NOT NULL CHECK (jsonb_typeof(evidence)='array')
    )""")
    op.execute("""CREATE FUNCTION check_ranking_creator() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_TABLE_NAME='candidate_evaluations' THEN
            PERFORM FROM submissions s JOIN logical_messages m ON m.id=s.logical_message_id
            WHERE s.id=NEW.source_submission_id AND s.artifact_id=NEW.source_artifact_id
              AND s.status='created' AND (m.asn_id=NEW.asn_id OR m.status_event_id=NEW.status_event_id);
        ELSE
            PERFORM FROM submissions s JOIN logical_messages m ON m.id=s.logical_message_id
            WHERE s.id=NEW.target_submission_id AND s.artifact_id=NEW.target_artifact_id
              AND s.status='created' AND m.order_id=NEW.target_order_id;
        END IF;
        IF NOT FOUND THEN RAISE EXCEPTION 'Invalid ranking creator'; END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE FUNCTION check_ranking_size() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE parent_id bigint;
    BEGIN
        IF TG_TABLE_NAME='candidate_evaluations' THEN parent_id := NEW.id;
        ELSE parent_id := NEW.evaluation_id;
        END IF;
        IF (SELECT candidate_count FROM candidate_evaluations WHERE id=parent_id)
           <> (SELECT count(*) FROM match_candidates WHERE evaluation_id=parent_id)
        THEN RAISE EXCEPTION 'Incomplete or extended ranking'; END IF;
        RETURN NULL;
    END $$""")
    op.execute("""CREATE FUNCTION protect_ranking() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN RAISE EXCEPTION 'Immutable candidate history'; END $$""")
    for table in ("candidate_evaluations", "match_candidates"):
        op.execute(f"""CREATE TRIGGER ranking_creator BEFORE INSERT ON {table}
            FOR EACH ROW EXECUTE FUNCTION check_ranking_creator()""")
        op.execute(f"""CREATE CONSTRAINT TRIGGER ranking_size AFTER INSERT ON {table}
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_ranking_size()""")
        op.execute(f"""CREATE TRIGGER ranking_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION protect_ranking()""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT FROM candidate_evaluations) THEN
            RAISE EXCEPTION 'Cannot downgrade with candidate history';
        END IF;
    END $$""")
    op.drop_table("match_candidates")
    op.drop_table("candidate_evaluations")
    op.execute("DROP FUNCTION protect_ranking(), check_ranking_size(), check_ranking_creator()")
    op.execute("""ALTER TABLE matching_decisions DROP CONSTRAINT ranking_asn_key,
        DROP CONSTRAINT ranking_status_key""")
