"""Local development and isolated test connections."""

import os

from sqlalchemy import URL, Engine, create_engine


def database_engine(*, test: bool = False) -> Engine:
    prefix = "TEST_DB" if test else "DB"
    password = os.environ.get(f"{prefix}_PASSWORD")
    if not password:
        raise ValueError(f"Set {prefix}_PASSWORD")
    port = int(os.getenv(f"{prefix}_PORT", "55433" if test else "55432"))
    url = URL.create(
        "postgresql+psycopg", username="logiflow", password=password,
        host="127.0.0.1", port=port, database="logiflow_test" if test else "logiflow",
    )
    return create_engine(url, hide_parameters=True)
