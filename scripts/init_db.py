#!/usr/bin/env python3
"""
DATA INSIGHT AI — database initialiser.

Creates the schema and loads the demo dataset in one command.

  python3 scripts/init_db.py --sqlite              # -> backend/data/data_insight.db
  python3 scripts/init_db.py --postgres            # uses DATABASE_URL from .env
  python3 scripts/init_db.py --sqlite --db /tmp/x.db
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DB_DIR = BASE / "backend" / "data"
DEFAULT_SQLITE = DB_DIR / "data_insight.db"


def load_env() -> None:
    env_file = BASE / ".env"
    if not env_file.exists():
        env_file = BASE / "backend" / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def init_sqlite(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    schema = (BASE / "database" / "01_schema_sqlite.sql").read_text(encoding="utf-8")
    seed = (BASE / "database" / "02_seed.sql").read_text(encoding="utf-8")
    con = sqlite3.connect(db_path)
    try:
        con.executescript(schema)
        con.executescript(seed)
        con.commit()
        cur = con.cursor()
        rows = cur.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        months = cur.execute(
            "SELECT MIN(sale_date), MAX(sale_date), COUNT(*) FROM sales"
        ).fetchone()
    finally:
        con.close()
    print(f"[ok] SQLite database ready: {db_path}")
    print(f"     sales rows: {rows}  range: {months[0]} .. {months[1]}")


def init_postgres() -> None:
    import psycopg2  # imported lazily

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        sys.exit("DATABASE_URL is not set (see .env.example)")
    schema = (BASE / "database" / "01_schema_postgres.sql").read_text(encoding="utf-8")
    seed = (BASE / "database" / "02_seed.sql").read_text(encoding="utf-8")
    con = psycopg2.connect(dsn)
    try:
        con.autocommit = True
        with con.cursor() as cur:
            cur.execute(schema)
            cur.execute(seed)
            cur.execute("SELECT COUNT(*), MIN(sale_date), MAX(sale_date) FROM sales")
            count, first, last = cur.fetchone()
    finally:
        con.close()
    print(f"[ok] PostgreSQL database ready ({dsn.split('@')[-1]})")
    print(f"     sales rows: {count}  range: {first} .. {last}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sqlite", action="store_true", help="initialise the SQLite demo database")
    ap.add_argument("--postgres", action="store_true", help="initialise PostgreSQL from DATABASE_URL")
    ap.add_argument("--db", default=str(DEFAULT_SQLITE), help="SQLite file path")
    args = ap.parse_args()

    load_env()
    if args.postgres:
        init_postgres()
    else:
        init_sqlite(Path(args.db))


if __name__ == "__main__":
    main()
