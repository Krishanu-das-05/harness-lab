"""Engine creation. SQLite (WAL) locally; any SQLAlchemy URL (e.g. Neon Postgres) works."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, select
from sqlalchemy.orm import Session

from harnesslab.runlog.schema import SCHEMA_VERSION, Base, SchemaVersion

DEFAULT_DB_URL = "sqlite:///var/harnesslab.db"


def db_url() -> str:
    return os.environ.get("HARNESS_DB_URL") or DEFAULT_DB_URL


def make_engine(url: str | None = None) -> Engine:
    url = url or db_url()
    if url.startswith("sqlite:///") and url != "sqlite:///:memory:":
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    init_db(engine)
    return engine


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        if s.scalar(select(SchemaVersion).limit(1)) is None:
            s.add(SchemaVersion(version=SCHEMA_VERSION))
            s.commit()
