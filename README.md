# OpenUXSim run orchestrator

Starts panel runs for the [OpenUXSim](https://github.com/openuxsim) dashboard and keeps track of them
(Python + FastAPI). The dashboard sends a run (a website, a goal and the personas to visit it), and
this service will run the [agent worker](https://github.com/openuxsim/agent-worker-service) for each persona.

For now it only takes runs in and lists them; running them comes next. Runs are kept in a SQLite
file, `data/runs.db`, made on first use. No Redis or Postgres is needed yet.

## Run it

```
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
.venv/Scripts/uvicorn main:app --port 8000 --reload
```

(On macOS or Linux, use `.venv/bin/` instead of `.venv/Scripts/`.) Then open http://127.0.0.1:8000/docs
to see and try the API.

## API

- `POST /api/v1/runs`: start a run. Send `project_id`, `url`, `goal` (or `null` to look around the whole
  site), `audience` and 1 to 8 `personas`. Answers `202 Accepted` with the run, whose `status` is `queued`.
- `GET /api/v1/runs`: every run, newest first. Add `?project_id=...` for one project's.

## License

[MIT](LICENSE)
