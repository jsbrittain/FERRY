"""Migration consistency checks.

The application models are the source of truth for the schema. These tests
upgrade an isolated temporary PostgreSQL database through the Alembic chain and
assert that autogenerate sees no difference between the resulting database and
the SQLAlchemy model metadata.

The test deliberately creates a separate database. It must not compare against
the shared ``ferry_test`` schema, which the rest of the integration suite may
have modified or cleared.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import psycopg2
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from alembic import command
from app.core.config import settings
from app.db.base import Base

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _admin_connection():
    return psycopg2.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password,
        dbname="postgres",
    )


def test_migration_chain_matches_model_metadata():
    db_name = f"ferry_migration_{uuid.uuid4().hex[:12]}"
    admin = _admin_connection()
    admin.autocommit = True
    try:
        with admin.cursor() as cursor:
            cursor.execute(f'CREATE DATABASE "{db_name}"')

        database_url = URL.create(
            "postgresql+psycopg2",
            username=settings.postgres_user,
            password=settings.postgres_password,
            host=settings.postgres_host,
            port=settings.postgres_port,
            database=db_name,
        )
        config = Config(str(BACKEND_ROOT / "alembic.ini"))
        # ConfigParser treats percent signs as interpolation markers. Escape
        # them because generated/test database passwords may contain '%'.
        database_url_string = database_url.render_as_string(
            hide_password=False
        ).replace("%", "%%")
        config.set_main_option("sqlalchemy.url", database_url_string)

        command.upgrade(config, "head")
        script = ScriptDirectory.from_config(config)
        heads = script.get_heads()
        assert len(heads) == 1, f"expected one migration head, got {heads}"

        engine = create_engine(database_url)
        try:
            with engine.connect() as connection:
                current = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                assert current == heads[0]

                differences = compare_metadata(
                    MigrationContext.configure(
                        connection,
                        opts={"compare_type": True, "compare_server_default": True},
                    ),
                    Base.metadata,
                )
                assert differences == [], (
                    f"migration chain differs from model metadata: {differences}"
                )
        finally:
            engine.dispose()
    finally:
        try:
            with admin.cursor() as cursor:
                cursor.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        finally:
            admin.close()
