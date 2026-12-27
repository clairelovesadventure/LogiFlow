from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text

from database import database_engine


BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def db():
    engine = database_engine(test=True)
    schema = "test_" + uuid4().hex
    with engine.begin() as conn:
        assert conn.scalar(text("SELECT current_database()")) == "logiflow_test"
        assert conn.dialect.server_version_info[0] == 16
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    try:
        # Keep every connection, including concurrent submissions, in this schema.

        @event.listens_for(engine, "begin")
        def set_path(conn):
            conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")

        with engine.begin() as conn:
            config = Config(str(BACKEND / "alembic.ini"))
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
        yield engine
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        engine.dispose()
