"""Step 6.2: runs are kept in a SQLite file, data/runs.db.

task.md puts Postgres here. SQLite is built into Python and needs no server, which suits a laptop
without Docker; only this file talks to it, so Postgres can take its place later without the API
changing. The file and its table are made the first time they are needed.
"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from models import Run

DB_FILE = Path(__file__).parent / "data" / "runs.db"

# One row per run. The personas are kept as JSON text, since they are only ever read with their run.
# Times are ISO text in UTC ("2026-12-14T14:05:03Z"), which sorts in time order. SQLite has no true
# or false, so report_saved is 0 or 1. (A database made before step 6.5 lacks the last two columns:
# delete data/runs.db to start again.)
SCHEMA = """CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    url TEXT NOT NULL,
    goal TEXT,
    audience TEXT NOT NULL,
    personas TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    overall REAL,
    report_saved INTEGER NOT NULL DEFAULT 0
)"""


def connect() -> sqlite3.Connection:
    """Open the database, making the file and the table if they are not there yet."""
    DB_FILE.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(DB_FILE)
    db.row_factory = sqlite3.Row  # rows can be read by column name
    db.execute(SCHEMA)
    return db


def save_run(run: Run) -> None:
    """Keep a run: add it, or replace the stored one with the same id (step 6.3 saves each change of status)."""
    row = run.model_dump(mode="json")  # the url and the times as text
    row["personas"] = json.dumps(row["personas"])
    # closing() closes the connection afterwards; `db` as a context manager commits (or undoes on an error).
    with closing(connect()) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO runs (id, project_id, url, goal, audience, personas, status, created_at,"
            " started_at, finished_at, overall, report_saved) VALUES (:id, :project_id, :url, :goal, :audience,"
            " :personas, :status, :created_at, :started_at, :finished_at, :overall, :report_saved)",
            row,
        )


def list_runs(project_id: str | None = None, status: str | None = None) -> list[Run]:
    """The runs, newest first; with `project_id`, only that project's; with `status`, only those
    with that status (step 6.3 finds the queued runs this way)."""
    wanted = {name: value for name, value in {"project_id": project_id, "status": status}.items() if value}
    # The column names come from this code, never from a request; the values go in as parameters.
    where = " AND ".join(f"{name} = :{name}" for name in wanted)
    query = "SELECT * FROM runs" + (f" WHERE {where}" if where else "") + " ORDER BY created_at DESC"
    with closing(connect()) as db:
        rows = db.execute(query, wanted).fetchall()
    return [to_run(row) for row in rows]


def get_run(run_id: str) -> Run | None:
    """One run (step 6.4), or None if no run has that id."""
    with closing(connect()) as db:
        row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    return to_run(row) if row else None


def delete_run(run_id: str) -> None:
    """Step 6.5: forget a run."""
    with closing(connect()) as db, db:
        db.execute("DELETE FROM runs WHERE id = ?", (run_id,))


def to_run(row: sqlite3.Row) -> Run:
    """A stored row as a Run again (the personas were kept as JSON text)."""
    return Run.model_validate({**dict(row), "personas": json.loads(row["personas"])})
