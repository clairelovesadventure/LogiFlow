from alembic import context
from sqlalchemy import Connection

from database import database_engine


def migrate(connection: Connection) -> None:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    migrate(connection)
else:
    with database_engine().connect() as connection:
        migrate(connection)
