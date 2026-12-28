"""Create and remove only a newly generated synthetic PostgreSQL schema."""

from contextlib import contextmanager
from dataclasses import replace
from uuid import uuid4

from psycopg import sql

from memory.postgres_database import PostgresConfig, PostgresDatabase


@contextmanager
def isolated_database(purpose="test", *, migrate=True, config=None):
    if purpose not in {"test", "plan", "cache"}:
        raise ValueError("Unknown synthetic schema purpose")
    schema = f"bai_{purpose}_{uuid4().hex}"
    settings = replace(config or PostgresConfig.from_environment(), schema=schema)
    database = PostgresDatabase(settings)
    database.open()
    try:
        with database.transaction() as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        if migrate:
            database.initialize()
        yield database
    finally:
        try:
            # This exact name was generated above, never supplied as a cleanup target.
            with database.transaction() as connection:
                connection.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        finally:
            database.close()
