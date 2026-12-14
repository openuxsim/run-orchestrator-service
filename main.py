"""Step 6.2: the run orchestrator's API (task.md's run-orchestrator-service). The dashboard starts
runs here and asks how they stand. Step 6.3 makes it run them, by starting the agent worker for each
persona in turn.

Run it:  .venv/Scripts/uvicorn main:app --port 8000 --reload
Try it:  http://127.0.0.1:8000/docs (FastAPI writes these pages from the code)
"""

import uuid
from datetime import UTC, datetime

from fastapi import FastAPI

from models import NewRun, Run
from store import list_runs, save_run

app = FastAPI(title="OpenUXSim run orchestrator")


@app.post("/api/v1/runs", status_code=202)
def start_run(new_run: NewRun) -> Run:
    """Take on a run. It waits as "queued" until its turn comes. 202 Accepted, rather than 201
    Created, says the work has been taken on but is not done: the run takes minutes."""
    run = Run(**new_run.model_dump(), id=uuid.uuid4().hex, status="queued", created_at=datetime.now(UTC))
    save_run(run)
    return run


@app.get("/api/v1/runs")
def get_runs(project_id: str | None = None) -> list[Run]:
    """Every run, newest first, or one project's with ?project_id=..."""
    return list_runs(project_id)
