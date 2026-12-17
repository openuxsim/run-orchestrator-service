"""Step 6.8: runs, projects and saved personas are kept in Postgres (AWS RDS).

The connection string comes from DATABASE_URL in run-orchestrator-service/.env. The tables are made
the first time they are needed. Only this file talks to the database, so the API and runner do not
know what is behind it.

Run table fields are snake_case, like task.md's API and the agent worker's reports. Personas are
kept as JSONB, since they are only ever read with their run or saved copy.
"""

import json
import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from models import Project, Run, SavedPersona

load_dotenv(Path(__file__).parent / ".env")

DATABASE_URL = os.environ.get("DATABASE_URL")

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS runs (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        url TEXT NOT NULL,
        goal TEXT,
        audience TEXT NOT NULL,
        personas JSONB NOT NULL,
        status TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL,
        started_at TIMESTAMPTZ,
        finished_at TIMESTAMPTZ,
        overall DOUBLE PRECISION,
        report_saved BOOLEAN NOT NULL DEFAULT FALSE
    )""",
    """CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        url TEXT NOT NULL,
        task TEXT,
        created_at TIMESTAMPTZ NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS saved_personas (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        saved_at TIMESTAMPTZ NOT NULL,
        persona JSONB NOT NULL
    )""",
]

UPSERT_RUN = """
    INSERT INTO runs (id, project_id, url, goal, audience, personas, status, created_at,
                      started_at, finished_at, overall, report_saved)
    VALUES (%(id)s, %(project_id)s, %(url)s, %(goal)s, %(audience)s, %(personas)s, %(status)s,
            %(created_at)s, %(started_at)s, %(finished_at)s, %(overall)s, %(report_saved)s)
    ON CONFLICT (id) DO UPDATE SET
        project_id = EXCLUDED.project_id,
        url = EXCLUDED.url,
        goal = EXCLUDED.goal,
        audience = EXCLUDED.audience,
        personas = EXCLUDED.personas,
        status = EXCLUDED.status,
        created_at = EXCLUDED.created_at,
        started_at = EXCLUDED.started_at,
        finished_at = EXCLUDED.finished_at,
        overall = EXCLUDED.overall,
        report_saved = EXCLUDED.report_saved
"""


def connect() -> psycopg.Connection:
    """Open a connection to the RDS Postgres database. Rows can be read by column name."""
    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is not set. Put it in run-orchestrator-service/.env (see README.md)."
        )
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


@contextmanager
def database():
    """One connection for a query, committed on success and closed afterwards."""
    connection = connect()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def init_db() -> None:
    """Make the tables if they are not there yet. Called once when the server starts."""
    with database() as db:
        for statement in SCHEMA:
            db.execute(statement)


def save_run(run: Run) -> None:
    """Keep a run: add it, or replace the stored one with the same id (step 6.3 saves each change of status)."""
    row = run.model_dump()
    row["url"] = str(row["url"])
    row["personas"] = Jsonb(row["personas"])
    with database() as db:
        db.execute(UPSERT_RUN, row)


def list_runs(project_id: str | None = None, status: str | None = None) -> list[Run]:
    """The runs, newest first; with `project_id`, only that project's; with `status`, only those
    with that status (step 6.3 finds the queued runs this way)."""
    conditions, values = [], []
    if project_id:
        conditions.append("project_id = %s")
        values.append(project_id)
    if status:
        conditions.append("status = %s")
        values.append(status)
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    with database() as db:
        rows = db.execute(f"SELECT * FROM runs{where} ORDER BY created_at DESC", values).fetchall()
    return [to_run(row) for row in rows]


def get_run(run_id: str) -> Run | None:
    """One run (step 6.4), or None if no run has that id."""
    with database() as db:
        row = db.execute("SELECT * FROM runs WHERE id = %s", (run_id,)).fetchone()
    return to_run(row) if row else None


def delete_run(run_id: str) -> None:
    """Step 6.5: forget a run."""
    with database() as db:
        db.execute("DELETE FROM runs WHERE id = %s", (run_id,))


def to_run(row: dict) -> Run:
    """A stored row as a Run again."""
    personas = row["personas"]
    if isinstance(personas, str):
        personas = json.loads(personas)
    return Run.model_validate({**row, "personas": personas})


def list_projects() -> list[Project]:
    """Every project, newest first."""
    with database() as db:
        rows = db.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
    return [Project.model_validate(row) for row in rows]


def get_project(project_id: str) -> Project | None:
    """One project, or None if no project has that id."""
    with database() as db:
        row = db.execute("SELECT * FROM projects WHERE id = %s", (project_id,)).fetchone()
    return Project.model_validate(row) if row else None


def save_project(project: Project) -> None:
    """Keep a project: add it, or replace the stored one with the same id."""
    row = project.model_dump()
    row["url"] = str(row["url"])
    with database() as db:
        db.execute(
            """INSERT INTO projects (id, name, url, task, created_at)
               VALUES (%(id)s, %(name)s, %(url)s, %(task)s, %(created_at)s)
               ON CONFLICT (id) DO UPDATE SET
                   name = EXCLUDED.name, url = EXCLUDED.url, task = EXCLUDED.task""",
            row,
        )


def list_saved_personas(project_id: str) -> list[SavedPersona]:
    """The personas saved for a project, most recently saved first."""
    with database() as db:
        rows = db.execute(
            "SELECT * FROM saved_personas WHERE project_id = %s ORDER BY saved_at DESC", (project_id,)
        ).fetchall()
    return [to_saved_persona(row) for row in rows]


def save_saved_persona(saved: SavedPersona) -> None:
    """Keep a saved persona: add it, or replace the saved copy with the same id."""
    row = saved.model_dump()
    row["persona"] = Jsonb(row["persona"])
    with database() as db:
        db.execute(
            """INSERT INTO saved_personas (id, project_id, saved_at, persona)
               VALUES (%(id)s, %(project_id)s, %(saved_at)s, %(persona)s)
               ON CONFLICT (id) DO UPDATE SET
                   project_id = EXCLUDED.project_id, saved_at = EXCLUDED.saved_at, persona = EXCLUDED.persona""",
            row,
        )


def delete_saved_persona(persona_id: str) -> None:
    """Forget a saved persona."""
    with database() as db:
        db.execute("DELETE FROM saved_personas WHERE id = %s", (persona_id,))


def to_saved_persona(row: dict) -> SavedPersona:
    """A stored row as a SavedPersona again."""
    persona = row["persona"]
    if isinstance(persona, str):
        persona = json.loads(persona)
    return SavedPersona.model_validate({**row, "persona": persona})
