"""Step 6.3: the queued runs are run, one at a time, by starting the agent worker for each persona.

One model runs on this computer, so runs and their personas go one after another. A thread in the
background does it, so the API keeps answering while a run is going. Each persona's visit gets a
folder of its own, data/runs/<run id>/<n>/: the persona, the worker's report and screenshots, and
worker.log, which holds everything the worker printed (to see why a visit failed).
Step 6.4: read_visits() reads those reports back for the API.
Step 6.5: when a run ends, its overall score is worked out from them; delete_visits() removes them.
"""

import json
import logging
import math
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from threading import Thread

from models import Persona, Run
from store import list_runs, save_run

# The agent worker sits next to this service in the same folder, unless WORKER_DIR says where it is.
WORKER_DIR = Path(os.environ.get("WORKER_DIR", Path(__file__).parent.parent / "agent-worker-service"))
WORKER_PYTHON = WORKER_DIR / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
RUNS_DIR = Path(__file__).parent / "data" / "runs"
REPORT_NAME = "report.json"  # what the worker calls its report (REPORT_NAME in its review.py)
SUMMARY_NAME = "summary.txt"  # the one-paragraph summary of a finished run (step 6.7)
EXPLORE_GOAL = "Look around the website and see what it offers"  # for a run without a goal (the dashboard's words)
VISIT_TIMEOUT = 20 * 60  # seconds; a visit that takes longer is stopped and counts as failed
PERSONAS_TIMEOUT = 5 * 60  # seconds; making a few personas should be quicker than this
SUMMARY_TIMEOUT = 2 * 60  # seconds; writing one paragraph about the run should be quicker than this
POLL_SECONDS = 2  # how long to wait before looking again when no run is queued

log = logging.getLogger("uvicorn.error")  # uvicorn's own logger, so these lines show with its others


def visit_folder(run_id: str, number: int) -> Path:
    """Where the visit of a run's persona number `number` (counting from 1) keeps its files."""
    return RUNS_DIR / run_id / str(number)


def make_personas(audience: str, count: int) -> list[dict]:
    """Step 6.6: ask the agent worker to write `count` personas for `audience`, and return them as
    the worker wrote them (each checked by the API's Persona model). Anything that goes wrong - the
    worker is not set up, no model, it takes too long - becomes a RuntimeError with the reason, for
    the API to send as 502."""
    command = [str(WORKER_PYTHON), "personas.py", audience, "--count", str(count)]
    env = {**os.environ, "PYTHONUTF8": "1"}
    try:
        ended = subprocess.run(
            command, cwd=WORKER_DIR, env=env, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=PERSONAS_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"The agent worker did not make personas in {PERSONAS_TIMEOUT} seconds") from None
    except OSError as error:  # e.g. no worker at WORKER_DIR
        raise RuntimeError(f"Could not start the agent worker: {error}") from error
    if ended.returncode != 0:
        # The worker prints a traceback when it fails; its last line says what went wrong, such as
        # the model refusing the connection, without all the frames before it.
        output = (ended.stderr.strip() or ended.stdout.strip()).splitlines()
        reason = output[-1] if output else "no details"
        raise RuntimeError(f"The agent worker could not make personas: {reason}")
    try:
        return json.loads(ended.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"The agent worker's answer was not personas: {error}") from error


def visit(run: Run, number: int, persona: Persona) -> bool:
    """One persona's visit: start the worker and wait for it. True if it finished, whether or not
    the persona reached the goal; False if it crashed, could not start or took too long."""
    folder = visit_folder(run.id, number)
    folder.mkdir(parents=True, exist_ok=True)
    persona_file = folder / "persona.json"
    persona_file.write_text(persona.model_dump_json(indent=2), encoding="utf-8")
    command = [
        str(WORKER_PYTHON), "agent.py", str(run.url), run.goal or EXPLORE_GOAL,
        "--persona-file", str(persona_file), "--out", str(folder),
    ]
    # UTF-8 mode: on Windows, printing into a file would otherwise use cp1252 and fail on an emoji.
    env = {**os.environ, "PYTHONUTF8": "1"}
    try:
        with open(folder / "worker.log", "w", encoding="utf-8") as worker_log:
            ended = subprocess.run(
                command, cwd=WORKER_DIR, env=env, stdout=worker_log, stderr=subprocess.STDOUT, timeout=VISIT_TIMEOUT
            )
    except subprocess.TimeoutExpired:  # subprocess.run has already stopped the worker
        log.warning("Run %s: %s's visit took over %d seconds and was stopped", run.id, persona.name, VISIT_TIMEOUT)
        return False
    except OSError as error:  # e.g. no worker at WORKER_DIR
        log.error("Run %s: could not start the worker: %s", run.id, error)
        return False
    if ended.returncode != 0:
        log.warning("Run %s: %s's visit failed (exit code %d), see %s", run.id, persona.name, ended.returncode,
                    folder / "worker.log")
    return ended.returncode == 0


def run_queued() -> None:
    """Forever: take the run that has waited longest and run each persona's visit, keeping its status
    up to date. It is done if at least one visit finished, and failed if none did."""
    while True:
        queued = list_runs(status="queued")
        if not queued:
            time.sleep(POLL_SECONDS)
            continue
        run = queued[-1]  # the list is newest first
        run.status, run.started_at = "running", datetime.now(UTC)
        save_run(run)
        finished = 0
        for number, persona in enumerate(run.personas, start=1):
            log.info("Run %s: visit %d of %d, %s", run.id, number, len(run.personas), persona.name)
            finished += visit(run, number, persona)
        if finished:
            write_summary(run)  # still running while it is written, so the dashboard waits for it
        run.status, run.finished_at = ("done" if finished else "failed"), datetime.now(UTC)
        run.overall = overall_score(run)
        save_run(run)
        log.info("Run %s: %s, %d of %d visits finished", run.id, run.status, finished, len(run.personas))


def start_runner() -> None:
    """Called once when the server starts. A run still "running" was cut off when the server last
    stopped, and its worker cannot be picked up again, so it is marked failed. Then the queue is
    worked through in a background thread (a daemon thread, which ends when the server does)."""
    for run in list_runs(status="running"):
        run.status, run.finished_at = "failed", datetime.now(UTC)
        save_run(run)
        log.warning("Run %s was cut off when the server stopped; marked failed", run.id)
    Thread(target=run_queued, name="runner", daemon=True).start()


def read_visits(run: Run) -> list[dict | None]:
    """What each persona found, in the run's order: the report the worker wrote, or None while that
    visit has not finished, or if it failed before writing one."""
    visits = []
    for number in range(1, len(run.personas) + 1):
        report = visit_folder(run.id, number) / REPORT_NAME
        try:
            visits.append(json.loads(report.read_text(encoding="utf-8")))
        except (FileNotFoundError, json.JSONDecodeError):  # not written yet, or caught halfway through writing
            visits.append(None)
    return visits


def overall_score(run: Run) -> float | None:
    """The personas' average overall score, to one decimal place, or None if no visit has a review.
    Rounded half up, as the dashboard rounds (Python's round() would make 7.25 into 7.2, not 7.3)."""
    scores = [visit["review"]["overall"] for visit in read_visits(run) if visit and visit.get("review")]
    if not scores:
        return None
    return math.floor(sum(scores) / len(scores) * 10 + 0.5) / 10


def delete_visits(run_id: str) -> None:
    """Remove the folders of a run's visits, with their reports and screenshots."""
    shutil.rmtree(RUNS_DIR / run_id, ignore_errors=True)


def read_summary(run: Run) -> str | None:
    """Step 6.7: the one-paragraph summary of the run, or None if it was not written (the run has not
    finished, no visit finished, or the worker could not write it)."""
    try:
        return (RUNS_DIR / run.id / SUMMARY_NAME).read_text(encoding="utf-8").strip() or None
    except FileNotFoundError:
        return None


def write_summary(run: Run) -> None:
    """Step 6.7: ask the agent worker to write the run's summary from the reports of its finished
    visits, and keep it as summary.txt in the run's folder. The run itself is done either way: if the
    worker cannot write the summary (no model, say), the reason is logged and the reports stand on
    their own."""
    visits = [visit for visit in read_visits(run) if visit]
    if not visits:
        return
    command = [str(WORKER_PYTHON), "summary.py"]
    env = {**os.environ, "PYTHONUTF8": "1"}
    try:
        ended = subprocess.run(
            command, cwd=WORKER_DIR, env=env, input=json.dumps(visits), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=SUMMARY_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        log.warning("Run %s: the summary took over %d seconds and was skipped", run.id, SUMMARY_TIMEOUT)
        return
    except OSError as error:
        log.error("Run %s: could not start the worker for the summary: %s", run.id, error)
        return
    if ended.returncode != 0:
        output = (ended.stderr.strip() or ended.stdout.strip()).splitlines()
        reason = output[-1] if output else "no details"
        log.warning("Run %s: the worker could not write the summary: %s", run.id, reason)
        return
    summary = ended.stdout.strip()
    if not summary:
        log.warning("Run %s: the worker wrote an empty summary", run.id)
        return
    folder = RUNS_DIR / run.id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / SUMMARY_NAME).write_text(summary, encoding="utf-8")
