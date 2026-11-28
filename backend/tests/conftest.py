"""Safety barrier: import the application only against an isolated SQLite DB.

Never runs Base.metadata.drop_all(), TRUNCATE or deletes a real database.
"""
import os
import tempfile
from pathlib import Path

SAFE_DIR = Path(tempfile.mkdtemp(prefix="shiftlogic-pytest-isolated-"))
os.environ["DATABASE_URL"] = f"sqlite:///{SAFE_DIR / 'tests.sqlite'}"

from app.database import engine  # noqa: E402

if engine.dialect.name != "sqlite":
    raise RuntimeError("REFUSING TESTS: destructive operations are allowed only on SQLite")
