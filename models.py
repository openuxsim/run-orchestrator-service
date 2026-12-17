"""Step 6.2: what a run is, as the API takes it in and sends it back.

FastAPI checks every request against these models and answers 422 with what is wrong, so the rest
of the service only ever sees valid runs. Field names are snake_case, like task.md's API and the
agent worker's reports.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl

MAX_PERSONAS = 8  # they visit one after another on this computer, so runs stay short (the dashboard has the same limit)


class Persona(BaseModel):
    """Someone to visit the site. The same fields as the agent worker's personas.py, which checks
    them again when it runs, so a persona made in the dashboard is passed on as it is."""

    name: str = Field(min_length=1)
    age: int = Field(ge=13, le=100)
    background: str
    tech_comfort: Literal["low", "medium", "high"]
    patience: Literal["low", "medium", "high"]
    habits: str
    device: Literal["fast", "average", "slow"]  # how quick their computer is
    connection: Literal["fast", "average", "slow"]  # how quick their internet is
    theme: Literal["light", "dark", "any"]
    motion: Literal["minimal", "moderate", "rich"]
    visual_taste: str


class NewRun(BaseModel):
    """What the dashboard sends to start a run."""

    project_id: str = Field(min_length=1)  # the dashboard's project (projects are kept there for now)
    url: HttpUrl  # where the personas start
    goal: str | None = None  # what they try to do; None: look around the whole site
    audience: str = Field(min_length=1)  # who the personas were made to be
    personas: list[Persona] = Field(min_length=1, max_length=MAX_PERSONAS)


class Run(NewRun):
    """A run as it is kept and sent back: what was asked for, and how it stands."""

    id: str
    # queued: waiting its turn, as one model runs at a time on this computer; then running, done or failed.
    status: Literal["queued", "running", "done", "failed"]
    created_at: datetime  # when it was asked for
    started_at: datetime | None = None  # when the first persona began; None while queued
    finished_at: datetime | None = None  # None until it is done or has failed
    # Step 6.5, for the dashboard's lists: the personas' average overall score out of 10, worked out
    # when the run ends (None before, or if no persona reviewed the visit), and whether you kept its report.
    overall: float | None = None
    report_saved: bool = False


class PersonaRequest(BaseModel):
    """Step 6.6: what the dashboard sends to make personas for a run."""

    audience: str = Field(min_length=1)  # who the personas are made to be
    count: int = Field(ge=1, le=MAX_PERSONAS)


class NewProject(BaseModel):
    """Step 6.8: what the dashboard sends to start a project."""

    name: str = Field(min_length=1)
    url: HttpUrl  # the website the personas visit
    task: str | None = None  # what personas should do there; None: explore everything


class Project(NewProject):
    """Step 6.8: a project as it is kept and sent back."""

    id: str
    created_at: datetime


class SavedPersonaInput(BaseModel):
    """Step 6.8: what the dashboard sends to save a persona for a project. An `id` replaces that
    saved copy (when edited); without one a new saved persona is made."""

    id: str | None = None
    project_id: str = Field(min_length=1)
    persona: Persona


class SavedPersona(SavedPersonaInput):
    """Step 6.8: a persona saved for a project."""

    id: str
    saved_at: datetime


class RunChange(BaseModel):
    """Step 6.5: what PATCH /api/v1/runs/{id} can change: for now only whether the report is kept."""

    report_saved: bool


class RunWithVisits(Run):
    """Step 6.4: a run with what its personas found, for GET /api/v1/runs/{id}."""

    # One per persona, in the same order: the agent worker's report.json as it wrote it, or None
    # while that visit has not finished, or if it failed. The dashboard reads the reports' fields.
    visits: list[dict[str, Any] | None]
    # Step 6.7: one paragraph about the whole run, written by the agent worker when the run ends.
    # None while it runs, or if no visit finished or the summary could not be written.
    summary: str | None = None
