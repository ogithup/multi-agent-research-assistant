"""The Alembic migrations must produce exactly the ORM schema (single head, no drift)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine

from app.db.base import Base

BACKEND_DIR = Path(__file__).resolve().parents[3]


def _config(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.attributes["url"] = url
    cfg.attributes["configure_logger"] = False
    return cfg


def test_single_head() -> None:
    script = ScriptDirectory.from_config(_config("sqlite+aiosqlite://"))
    assert len(script.get_heads()) == 1


def test_upgrade_matches_models_and_downgrade_is_clean(tmp_path: Path) -> None:
    pytest.importorskip("aiosqlite")
    db_file = tmp_path / "migrations.db"
    cfg = _config(f"sqlite+aiosqlite:///{db_file}")

    command.upgrade(cfg, "head")

    sync_engine = create_engine(f"sqlite:///{db_file}")
    with sync_engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": False})
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == [], f"models and migrations differ: {diff}"

    command.downgrade(cfg, "base")
    with sync_engine.connect() as conn:
        tables = set(conn.dialect.get_table_names(conn)) - {"alembic_version"}
    sync_engine.dispose()
    assert tables == set()
