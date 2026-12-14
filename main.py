"""Step 6.2: the run orchestrator's API (task.md's run-orchestrator-service). The dashboard starts
runs here and asks how they stand.
Step 6.3: when the server starts, so does runner.py, which runs the queued runs one at a time.
Step 6.4: one run can be asked for with what its personas found.

Run it:  .venv/Scripts/uvicorn main:app --port 8000
         (--reload restarts it when the code changes, which would cut off a run in progress)
Try it:  http://127.0.0.1:8000/docs (FastAPI writes these pages from the code)
"""

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException

from models import NewRun, Run, RunWithVisits
from runner import read_visits, start_runner
from store import get_run, list_runs, save_run


@asynccontextmanager
async def lifespan(app: FastAPI):
    """What happens when the server starts (before the yield) and stops (after it)."""
    start_runner()
    yield


app = FastAPI(title="OpenUXSim run orchestrator", lifespan=lifespan)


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


@app.get("/api/v1/runs/{run_id}")
def get_run_with_visits(run_id: str) -> RunWithVisits:
    """One run and each persona's report so far (404 if no run has that id)."""
    run = get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f'No run has the id "{run_id}"')
    return RunWithVisits(**run.model_dump(), visits=read_visits(run))
