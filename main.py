"""Step 6.2: the run orchestrator's API (task.md's run-orchestrator-service). The dashboard starts
runs here and asks how they stand.
Step 6.3: when the server starts, so does runner.py, which runs the queued runs one at a time.
Step 6.4: one run can be asked for with what its personas found.
Step 6.5: a finished run's report can be kept (saved), and a run deleted.

Run it:  .venv/Scripts/uvicorn main:app --port 8000
         (--reload restarts it when the code changes, which would cut off a run in progress)
Try it:  http://127.0.0.1:8000/docs (FastAPI writes these pages from the code)
"""

import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from models import (
    NewProject, NewRun, Persona, PersonaRequest, Project, Run, RunChange, RunWithVisits,
    SavedPersona, SavedPersonaInput,
)
from runner import delete_visits, make_personas, read_summary, read_visits, start_runner
from store import (
    delete_run, delete_saved_persona, get_project, get_run, init_db, list_projects, list_runs,
    list_saved_personas, save_project, save_run, save_saved_persona,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """What happens when the server starts (before the yield) and stops (after it)."""
    init_db()  # Step 6.8: make the Postgres tables if they are not there yet
    start_runner()
    yield


app = FastAPI(title="OpenUXSim run orchestrator", lifespan=lifespan)

# Step 6.9: the dashboard on Amplify calls this service from another origin. Comma-separated allowed
# origins in ALLOWED_ORIGINS, or "*" when unset (local dev and the sslip.io dashboard).
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("ALLOWED_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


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


@app.post("/api/v1/projects", status_code=201)
def start_project(new_project: NewProject) -> Project:
    """Step 6.8: keep a new project (one website, what its personas do there)."""
    project = Project(**new_project.model_dump(), id=uuid.uuid4().hex, created_at=datetime.now(UTC))
    save_project(project)
    return project


@app.get("/api/v1/projects")
def get_projects() -> list[Project]:
    """Step 6.8: every project, newest first."""
    return list_projects()


@app.get("/api/v1/projects/{project_id}")
def get_one_project(project_id: str) -> Project:
    """Step 6.8: one project. 404 if no project has that id."""
    project = get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail=f'No project has the id "{project_id}"')
    return project


@app.get("/api/v1/personas")
def get_saved_personas(project_id: str) -> list[SavedPersona]:
    """Step 6.8: the personas saved for a project, most recently saved first."""
    return list_saved_personas(project_id)


@app.post("/api/v1/personas", status_code=201)
def create_saved_persona(new_saved: SavedPersonaInput) -> SavedPersona:
    """Step 6.8: save a persona for a project, or replace the saved copy with the given id."""
    saved = SavedPersona(
        **new_saved.model_dump(exclude={"id"}), id=new_saved.id or uuid.uuid4().hex, saved_at=datetime.now(UTC)
    )
    save_saved_persona(saved)
    return saved


@app.delete("/api/v1/personas/{persona_id}", status_code=204)
def remove_saved_persona(persona_id: str) -> None:
    """Step 6.8: stop keeping a saved persona."""
    delete_saved_persona(persona_id)
