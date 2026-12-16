"""Step 6.2: the run orchestrator's API (task.md's run-orchestrator-service). The dashboard starts
runs here and asks how they stand.
Step 6.3: when the server starts, so does runner.py, which runs the queued runs one at a time.
Step 6.4: one run can be asked for with what its personas found.
Step 6.5: a finished run's report can be kept (saved), and a run deleted.

Run it:  .venv/Scripts/uvicorn main:app --port 8000
         (--reload restarts it when the code changes, which would cut off a run in progress)
Try it:  http://127.0.0.1:8000/docs (FastAPI writes these pages from the code)
"""

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException

from models import NewRun, Persona, PersonaRequest, Run, RunChange, RunWithVisits
from runner import delete_visits, make_personas, read_summary, read_visits, start_runner
from store import delete_run, get_run, list_runs, save_run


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


@app.post("/api/v1/personas/generate")
def generate_personas(request: PersonaRequest) -> list[Persona]:
    """Step 6.6: personas for a run, written by the agent worker for this audience. 502 Bad Gateway
    when the worker could not make them (not set up, no model, took too long)."""
    try:
        return [Persona.model_validate(persona) for persona in make_personas(request.audience, request.count)]
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.get("/api/v1/runs")
def get_runs(project_id: str | None = None) -> list[Run]:
    """Every run, newest first, or one project's with ?project_id=..."""
    return list_runs(project_id)


def find_run(run_id: str) -> Run:
    """The run with this id, or a 404 answer if there is none."""
    run = get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f'No run has the id "{run_id}"')
    return run


@app.get("/api/v1/runs/{run_id}")
def get_run_with_visits(run_id: str) -> RunWithVisits:
    """One run, a paragraph about the whole run, and each persona's report so far."""
    run = find_run(run_id)
    return RunWithVisits(**run.model_dump(), visits=read_visits(run), summary=read_summary(run))


@app.patch("/api/v1/runs/{run_id}")
def change_run(run_id: str, change: RunChange) -> Run:
    """Keep a finished run's report, or stop keeping it. 409 Conflict while the run is still queued or
    running, because the runner saves the run again when it ends, which would undo the change."""
    run = find_run(run_id)
    if run.status in ("queued", "running"):
        raise HTTPException(status_code=409, detail="Only a finished run's report can be saved")
    run.report_saved = change.report_saved
    save_run(run)
    return run


@app.delete("/api/v1/runs/{run_id}", status_code=204)
def remove_run(run_id: str) -> None:
    """Delete a run with its reports and screenshots. 409 Conflict while it is running: stopping a
    run is not built yet. 204 No Content: done, and nothing to send back."""
    run = find_run(run_id)
    if run.status == "running":
        raise HTTPException(status_code=409, detail="This run is going on now and cannot be stopped yet")
    delete_run(run_id)
    delete_visits(run_id)
