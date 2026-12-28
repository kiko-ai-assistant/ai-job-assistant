# HH parser

The parser collects HH vacancies, converts them to the current vacancy contract and sends acknowledged batches to the backend. Delivery state is kept locally in SQLite; the parser does not maintain a JSON queue and does not access the backend database directly.

## Scheduler check (Git Bash)

From the repository root, start Docker Desktop and run `bash apps/parsers/hh/check_scheduler.sh`.
It starts a separate Compose project with PostgreSQL, backend, HH runner and Go scheduler.
No model is required. To enable enrichment, export `HH_LLM_MODEL` before starting
the check. The script prompts for `HH_LLM_API_KEY` without echoing the key if needed.
For a different OpenAI-compatible provider, set `HH_LLM_BASE_URL` to its API base URL
before entering the matching key. The provider receives vacancy titles and descriptions.
Add `--web` to show vacancies via the project's Go API at
`http://127.0.0.1:8081/vacancies` (default port). Check `/api/v1/vacancies`
on the same host for the raw response. The web service depends on the same backend;
the HH database is not shared with a separate Compose project.

The HH-only configuration waits one minute after each pass. Stop with Ctrl+C after three
`run_finished` events. The scheduler stops; the volumes persist across restarts.
To stop the remaining containers without deleting data:

```bash
docker compose -p kiko-hh-check -f compose.integration.yaml --profile runners stop
```

Match `vacancy_metrics` and `run_finished` by `run_id`. Compare `collected`, `valid`,
`inserted` and `ignored`. `first_ack_seconds` includes duplicate acknowledgements;
`first_insert_seconds` requires a confirmed insert and is null if none was recorded.
`pass_seconds` measures the parser pass. `average_seconds` includes detail loading,
pacing, enrichment and validation for locally new valid rows, excluding backend delivery.
For multiple passes use the sum of `total_seconds` divided by the sum of `new_count`.
`collection_seconds` includes listing and detail requests, including waits; do not
add `detail_seconds` to it. `llm_seconds` and `backend_seconds` are separate.

## Team demo

The default scheduler configuration includes HH and sends all parsers to the same backend.
Use the default configuration, not the HH-only check, for a multi-parser demo.
The HH-only check does not copy data to the team environment.

Set `HH_LLM_API_KEY` and `HH_LLM_MODEL` together to enable enrichment for HH only.
Leave both unset to run without it. The default endpoint is OpenRouter.
`HH_LLM_BASE_URL` overrides the endpoint and `HH_LLM_TIMEOUT` sets the timeout in
seconds (default: 8). These variables do not change the Telegram runner settings.

## Install

Run from the repository root with Python 3.12+:

```powershell
.venv/Scripts/python.exe -m pip install -r apps/parsers/hh/requirements.txt
```

## Configure

```powershell
$env:BACKEND_URL = "http://localhost:8080/api/v1"
$env:PARSER_API_KEY = "<your-parser-key>"
$env:BACKEND_BATCH_SIZE = "50"
$env:BACKEND_TIMEOUT_SECONDS = "15"
$env:POLL_INTERVAL_SECONDS = "1800"
```

`BACKEND_URL` must include the API prefix. The sink sends `X-Parser-Api-Key` and uses `POST /vacancies/batch` with `{"vacancies": [...]}`. The default SQLite path is `apps/parsers/hh/data/state.sqlite`; override it with `--state`.

## Optional enrichment outside Docker

Set `OPENROUTER_API_KEY` and `LLM_MODEL` to enable enrichment (for example,
`LLM_MODEL=openrouter/free` for a local smoke test). Keep the key in the
environment. For repeatable results, set a specific model that supports JSON output.
`LLM_BASE_URL` defaults to `https://openrouter.ai/api/v1`; `LLM_TIMEOUT` defaults
to 30 seconds. When neither the key nor model is set, the parser runs without an LLM.

The parser sends the title and description only when grade or employment types
are missing. It keeps values already extracted from HH and checks that model-supplied
evidence appears in the source text before running normal vacancy validation.
If the role has no explicit grade, the model may estimate it from duties, autonomy,
responsibility and required experience. Inferred grades need supporting quotes from
the description. Logs identify inferred grades; the API receives the existing grade enum.
Descriptions outside the accepted length range do not consume model requests.
Vacancies that still lack required fields are not delivered. On a provider or
response-format error, further enrichment is skipped for that pass
(`llm_errors: 1`); vacancies already valid without enrichment can still be sent.

## Run

The default `dev` mode performs a pass, waits for `POLL_INTERVAL_SECONDS`, and repeats:

```powershell
.venv/Scripts/python.exe apps/parsers/hh/main.py --mode dev --groups it --area 1 --pages 2
```

Run exactly one scheduled pass with either form:

```powershell
.venv/Scripts/python.exe apps/parsers/hh/main.py --mode scheduler --groups it --pages 1
.venv/Scripts/python.exe apps/parsers/hh/main.py --run-once --groups it --pages 1
```

Other options include `--groups it management marketing`, `--employment full`, `--area <hh-area-id>`, `--pages <positive-number>`, and `--state <sqlite-path>`.

## Data flow

1. HH search and detail pages are collected using the existing request, parsing, deduplication and failure-handling logic.
2. A vacancy is transformed to the current contract model. `grade` and `employment_types` are serialized as uppercase enums; incomplete salary and location objects are omitted.
3. Current validation rules are applied before delivery.
4. Each backend response must acknowledge the complete batch with nonnegative `inserted` and `ignored` counts whose sum equals the batch size.
5. IDs are inserted into SQLite only after that acknowledgement. A failed batch remains eligible for the next run, while already acknowledged batches are durable.

The SQLite key is `(backend URL, source, external_id)`. This prevents redelivery after a successful run and keeps state isolated between destinations and sources. Unavailable HH pages remain in the separate operational registry at `output/unavailable.json`.

## Checks

```powershell
.venv/Scripts/python.exe -m pytest -c apps/parsers/hh/pyproject.toml apps/parsers/hh/tests -q
.venv/Scripts/python.exe -m ruff check apps/parsers/hh
```

Tests use synthetic HTML and mocked HTTP; they do not contact HH or the real backend.
