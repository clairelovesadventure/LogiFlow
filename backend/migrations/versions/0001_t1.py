"""Initial T1 storage."""

from alembic import op

revision = "0001_t1"
down_revision = None


def upgrade() -> None:
    # Freeze Python 3.12 str.isspace() characters in this revision.
    whitespace = '\t\n\x0b\x0c\r\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000'
    op.execute(f"""CREATE DOMAIN t1_identifier AS text
        CHECK (octet_length(VALUE) BETWEEN 1 AND 128
               AND btrim(VALUE, '{whitespace}') <> '')""")
    op.execute("""CREATE TABLE source_artifacts (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now(),
        raw bytea NOT NULL CHECK (octet_length(raw) <= 262144),
        digest bytea GENERATED ALWAYS AS (sha256(raw)) STORED UNIQUE
    )""")
    op.execute("""CREATE TABLE transport_orders (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now(),
        source t1_identifier NOT NULL,
        order_number t1_identifier NOT NULL,
        supplier_code t1_identifier NOT NULL,
        plant_code t1_identifier NOT NULL,
        dispatch_date date NOT NULL,
        UNIQUE (source, order_number),
        UNIQUE (source, id)
    )""")
    op.execute("""CREATE TABLE transport_order_lines (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now(),
        order_id bigint NOT NULL REFERENCES transport_orders,
        line_number t1_identifier NOT NULL,
        part_number t1_identifier NOT NULL,
        UNIQUE (order_id, line_number)
    )""")
    op.execute("""CREATE TABLE logical_messages (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now(),
        source t1_identifier NOT NULL,
        message_type text NOT NULL CHECK (message_type = 'T1'),
        message_id t1_identifier NOT NULL,
        order_id bigint NOT NULL,
        FOREIGN KEY (source, order_id) REFERENCES transport_orders (source, id),
        UNIQUE (source, message_type, message_id)
    )""")
    op.execute("""CREATE TABLE submissions (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now(),
        artifact_id bigint NOT NULL REFERENCES source_artifacts,
        logical_message_id bigint REFERENCES logical_messages,
        status text NOT NULL DEFAULT 'pending' CHECK (status IN
            ('pending','created','duplicate','conflict','parse_error','validation_error','failed')),
        issues jsonb NOT NULL DEFAULT '[]',
        changes jsonb NOT NULL DEFAULT '[]',
        completed_at timestamptz,
        CHECK ((status = 'pending') = (completed_at IS NULL)),
        CHECK ((status IN ('created','duplicate')) = (logical_message_id IS NOT NULL))
    )""")


def downgrade() -> None:
    for name in ("submissions", "logical_messages", "transport_order_lines",
                 "transport_orders", "source_artifacts"):
        op.drop_table(name)
    op.execute("DROP DOMAIN t1_identifier")
