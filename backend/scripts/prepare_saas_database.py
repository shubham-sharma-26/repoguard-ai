"""Create a NEW SaaS database, optionally copying and checking unassigned legacy data."""

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def run_migration(engine, revision="head", stamp=False):
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    with engine.begin() as connection:
        if engine.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            if connection.exec_driver_sql("PRAGMA foreign_keys").scalar() != 1:
                raise RuntimeError("Migration requires SQLite foreign keys.")
        cfg.attributes["connection"] = connection
        (command.stamp if stamp else command.upgrade)(cfg, revision)


def signature(engine):
    inspector = inspect(engine)
    return {
        "columns": [
            (c["name"], str(c["type"]), c["nullable"], c.get("default"), c.get("primary_key"))
            for c in inspector.get_columns("analysis_runs")
        ],
        "indexes": sorted(
            (i["name"], tuple(i["column_names"]), bool(i["unique"]))
            for i in inspector.get_indexes("analysis_runs")
        ),
        "unique": inspector.get_unique_constraints("analysis_runs"),
        "foreign_keys": inspector.get_foreign_keys("analysis_runs"),
        "checks": inspector.get_check_constraints("analysis_runs"),
    }


def prepare(target, source=None):
    target = Path(target).resolve()
    protected = {BACKEND / "repoguard.db", BACKEND.parent / "repoguard.db"}
    if target in protected or target.exists():
        raise ValueError("Target must be a new database, never an original/existing file.")
    target.parent.mkdir(parents=True, exist_ok=True)
    before = None
    if source:
        source = Path(source).resolve()
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        with (
            sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src,
            sqlite3.connect(target) as dst,
        ):
            src.backup(dst)
    engine = create_engine("sqlite:///" + str(target))
    try:
        if source:
            reference = create_engine("sqlite://")
            try:
                run_migration(reference, "0001_analysis_runs")
                if signature(engine) != signature(reference):
                    raise ValueError("Legacy schema drift: isolated copy not stamped or upgraded.")
            finally:
                reference.dispose()
            with engine.connect() as c:
                tables = inspect(c).get_table_names()
                if "alembic_version" in tables:
                    raise ValueError(
                        "Source already tracks migrations; use a reviewed explicit upgrade instead."
                    )
            run_migration(engine, "0001_analysis_runs", stamp=True)
        run_migration(engine)
    finally:
        engine.dispose()
    if source and hashlib.sha256(source.read_bytes()).hexdigest() != before:
        raise RuntimeError("Source checksum changed.")
    return {
        "target": str(target),
        "source_unchanged": True if source else None,
        "revision": "0003_account_lifecycle",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.target, args.source)))
