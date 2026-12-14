# OpenUXSim run orchestrator

Starts panel runs for the [OpenUXSim](https://github.com/openuxsim) dashboard and keeps track of them
(Python + FastAPI). The dashboard sends a run (a website, a goal and the personas to visit it), and
this service runs the [agent worker](https://github.com/openuxsim/agent-worker-service) for each persona.

Runs are run one at a time, and the personas of a run one after another, since one model runs on
the computer. For each persona it starts the agent worker, which must be set up next to this service
(`../agent-worker-service`, with its `.venv` and a model to use) or wherever `WORKER_DIR` points.
Each visit's files go in `data/runs/<run id>/<n>/`: the persona, the worker's `report.json` and
screenshots, and `worker.log` with everything the worker printed.

Runs are kept in a SQLite file, `data/runs.db`, made on first use. No Redis or Postgres is needed yet.

## Run it

```
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
.venv/Scripts/uvicorn main:app --port 8000
```

Leave out `--reload` while runs are going: it restarts the server when the code changes, which cuts
off the run in progress.

(On macOS or Linux, use `.venv/bin/` instead of `.venv/Scripts/`.) Then open http://127.0.0.1:8000/docs
to see and try the API.

## API

- `POST /api/v1/runs`: start a run. Send `project_id`, `url`, `goal` (or `null` to look around the whole
  site), `audience` and 1 to 8 `personas`. Answers `202 Accepted` with the run, whose `status` is `queued`.
  It becomes `running` when its turn comes, then `done` if at least one persona's visit finished
  (whether or not they reached the goal), or `failed` if none did or the server stopped during the run.
- `GET /api/v1/runs`: every run, newest first. Add `?project_id=...` for one project's.
- `GET /api/v1/runs/{id}`: one run with `visits`, one per persona in the same order: the agent worker's
  report for that visit, or `null` while it has not finished, or if it failed. `404` if no run has that id.

## License

[MIT](LICENSE)
