"""
Rebuild the database from scratch.

Runs, in order:
  1. database/schema.sql   drops and creates the 9 tables
  2. database/seed.sql     loads the sample data
  3. database/objects.sql  creates the 2 triggers and 2 views

The triggers are created last so loading the sample data does not fire them.

Usage (from the project folder):
    python scripts/reset_db.py
"""

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATABASE_DIR = ROOT / "database"
DB_PATH = DATABASE_DIR / "Checkpoint2-dbase.sqlite3"   # keep in step with db.py
SQL_FILES = ["schema.sql", "seed.sql", "objects.sql"]
TABLES = ["Employee", "MenuItem", "Ingredient", "Supplier", "Orders",
          "OrderItem", "Payment", "MenuItemIngredient", "Delivery"]


def main():
    for name in SQL_FILES:
        if not (DATABASE_DIR / name).exists():
            sys.exit(f"Missing {DATABASE_DIR / name}")

    # Start from an empty file so nothing left over from earlier runs remains.
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(DB_PATH) + suffix).unlink(missing_ok=True)

    conn = sqlite3.connect(DB_PATH)
    try:
        for name in SQL_FILES:
            conn.executescript((DATABASE_DIR / name).read_text(encoding="utf-8"))
            print(f"Ran {name}")

        conn.execute("PRAGMA foreign_keys = ON")
        problems = conn.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            sys.exit(f"Foreign key problems found: {problems}")

        print(f"\nCreated {DB_PATH}")
        for table in TABLES:
            count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"  {table:<20}{count:>5} rows")
        objects = conn.execute(
            "SELECT type, name FROM sqlite_master "
            "WHERE type IN ('trigger', 'view') ORDER BY type, name"
        ).fetchall()
        for kind, name in objects:
            print(f"  {kind:<9}{name}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()