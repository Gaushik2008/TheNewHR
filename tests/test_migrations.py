"""Alembic migrations: a fresh database, and an existing database that already holds data."""
from __future__ import annotations

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text

from thenewhr.db import Base


def _diff(url: str) -> list:
    engine = create_engine(url)
    with engine.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn), Base.metadata)


def test_upgrade_head_builds_the_model_schema(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'fresh.sqlite'}"
    monkeypatch.setenv("THENEWHR_DB_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    assert _diff(url) == []
    command.downgrade(Config("alembic.ini"), "base")
    with create_engine(url).connect() as conn:
        tables = conn.execute(text("select name from sqlite_master where type='table'")).scalars().all()
    assert set(tables) <= {"alembic_version"}


def test_existing_database_keeps_its_data_when_adopted(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'existing.sqlite'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)  # a database created before migrations existed
    with engine.begin() as conn:
        conn.execute(text("insert into organizations (id, name, created_at) values ('org_x', 'Kept Org', '2026-01-01')"))
    monkeypatch.setenv("THENEWHR_DB_URL", url)
    command.stamp(Config("alembic.ini"), "head")
    command.upgrade(Config("alembic.ini"), "head")  # nothing to do, nothing lost
    assert _diff(url) == []
    with engine.connect() as conn:
        assert conn.execute(text("select name from organizations where id='org_x'")).scalar() == "Kept Org"
