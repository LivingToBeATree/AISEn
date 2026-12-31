# Contributing to AISEn

AISEn is a two-service monorepo: a FastAPI + ChromaDB backend and a React 19 /
TypeScript / Vite frontend. This page starts with repository orientation, then
covers the sequence a backend maintainer follows when changing code: where each
kind of change belongs and which files move together. Where the documents live
is in [`backend/docs/README.md`](backend/docs/README.md).

## Repository orientation

| Path | Role | Start here |
|---|---|---|
| `backend/` | FastAPI service: embedding, ChromaDB search, Gemini summary, ingestion | [`backend/README.md`](backend/README.md) |
| `frontend/` | React 19 + TypeScript + Vite UI (Tailwind 4) | [`frontend/README.md`](frontend/README.md) |
| `backend/docs/` | Backend contracts, architecture, testing, operations | [`backend/docs/README.md`](backend/docs/README.md) |
| `AGENTS.md` | Monorepo conventions: where to run commands, line endings, ignored files | [`AGENTS.md`](AGENTS.md) |
| `backend/AGENTS.md` | Backend internals and invariants | [`backend/AGENTS.md`](backend/AGENTS.md) |
| `README.md` | Overview, requirements, quick start | [`README.md`](README.md) |

- **Run commands from each service's own directory.** `backend/common/config.py`,
  `backend/pyproject.toml`, and `--env-file .env` are relative to `backend/`;
  frontend `npm` commands are relative to `frontend/`. Backend Compose lives in
  `backend/docker/`, so its file must be named explicitly
  (`-f docker/docker-compose.yml --env-file .env`).
- **One fact, one home.** Root `README.md` and `AGENTS.md` hold cross-service
  facts, `backend/README.md` holds operator facts, `backend/docs/` holds
  maintainer contracts, and this file holds how-to-change guidance
  ([`backend/docs/README.md`](backend/docs/README.md)). When code and a document
  disagree, the code wins.
- **Before opening a PR:** read [`AGENTS.md`](AGENTS.md) and the README of the
  service you are changing, keep one concern per commit, and run that service's
  checks.

## Contributing to the backend

This section covers the sequence a backend maintainer follows when changing
code: where each kind of change belongs and which files move together.

### Before you change anything

- Read [backend/AGENTS.md](backend/AGENTS.md) — the constraints that apply to every backend change.
- Check the dependency rule in [ARCHITECTURE.md](backend/docs/ARCHITECTURE.md#dependency-rule).
- Run the suite once to know your baseline — see [TESTING.md](backend/docs/TESTING.md#running-suite).

### Adding a pipeline stage

A stage is a package under `ingestion/` with a `stage.py` entry function, a CLI flag, and a dispatch branch. The four existing stages are the pattern:

| Flag | Entry |
|---|---|
| `--harvest` | `ingestion/harvest/stage.py::harvest` |
| `--normalize` | `ingestion/normalize/stage.py::normalize` |
| `--filter` | `ingestion/filter/stage.py::filter_records` |
| `--index` | `ingestion/index/build.py::build_index` |

1. Create `ingestion/<stage>/stage.py` with the entry function. It takes its inputs as arguments and returns counts the CLI can log; it does not parse CLI flags itself.
2. Declare the flag in `ingestion/cli/parser.py::build_parser`.
3. Wire the flag in `ingestion/cli/main.py::main`: add the operation flag to the "choose one of" check and the validation block (lines 80-93) and add the stage name to the dispatch expression (lines 107-123). A flag that cannot be combined with another goes in the same validation block as `--status` and `--sync`.
4. Write artifacts under `TEMP_DIR` through `ingestion/support/paths.py`, not with hand-built paths. `pipeline_paths()` names the four-stage artifacts; add a path function there for a new artifact.
5. Add any new progress/event token to `EVENT_NAMES` in `common/log.py`. The guard test `tests/ingestion/cli/test_main.py::test_application_event_literals_are_registered` (line 571) walks every `*.py`, collects event dict literals, and fails on any event literal missing from the registry, so the registry entry and the log call are one change.
6. Add the test under `tests/ingestion/<stage>/` — the test path mirrors the module path, see [TESTING.md](backend/docs/TESTING.md).
7. Update [DATA.md](backend/docs/DATA.md) and the stage's family docs (the harvest, normalize, filter, and index sections), since `DATA.md` owns the artifact contract.

### Changing the API

The search endpoint is `@app.get("/api/v1/journals")` at `service/main.py:305`. One change touches these files in order:

1. `service/main.py` — the route body.
2. `service/jsonapi/params.py` — parameter binding in `JournalParams` and `bind_journals_params`. The model reads the raw query string because FastAPI binds a `BaseModel` as a body model and drops the field aliases.
3. `service/schemas.py` — the response model for the changed member. The module imports only `typing` and `pydantic`.
4. `service/examples.py` — the OpenAPI example payload. Examples are built through the response models, so a renamed or removed field fails at import instead of going stale.
5. `service/openapi.py` — `_custom_openapi` references the models and examples by name; update it when a route, parameter, or response shape changes.
6. [docs/API.md](backend/docs/API.md) — the wire contract, which is owned by the code it describes.
7. `tests/service/` — the endpoint test.

When a response field comes from Chroma metadata, the seam is two-sided; see [ARCHITECTURE.md](backend/docs/ARCHITECTURE.md#metadata-shape).

### Adding or moving a module

- The test path mirrors the module path — see [TESTING.md](backend/docs/TESTING.md#layout).
- The import rule and one cross edge in [ARCHITECTURE.md](backend/docs/ARCHITECTURE.md#dependency-rule).
- Add the module to the package map in [ARCHITECTURE.md](backend/docs/ARCHITECTURE.md#package-map).
- A module docstring may point at the page that owns its contract; do not copy the contract text into the docstring.

### Commits and branches

- One concern per commit. Plain ASCII subject; no body needed.
- Do not force-push a shared branch.
- Line endings are LF, enforced by `.gitattributes` (`* text=auto eol=lf`). Do not commit CRLF.
- Never commit `.env` files (`backend/.env`, `frontend/.env`) or generated data and build output (`backend/data/` except the tracked `data/.gitkeep`, `frontend/node_modules/`, `frontend/dist/`); see [AGENTS.md](AGENTS.md#conventions).

### Checks

How the suite is run, the CI command, and the configured tools are in
[TESTING.md](backend/docs/TESTING.md#running-suite); the fixtures are in
[TESTING.md](backend/docs/TESTING.md).
