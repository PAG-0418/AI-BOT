# Oasis of Comfort — AI Assistant

A hotel RAG assistant built as a separate Python/FastAPI service with Ollama
and PostgreSQL/pgvector. It supports English, Romanian, and Russian, provides
source references, and retains short-lived topic context for follow-up questions.

## Repository structure

- `oasis/` — API, retrieval, generation, safety checks, memory, indexing, and local operator tools.
- `knowledge/oasis/v1/documents.json` — versioned knowledge base in three languages.
- `evaluation/` — question datasets for quality evaluation.
- `tests/oasis/` — automated tests and opt-in integration checks.
- `OASIS-README.txt` — detailed instructions for the existing local environment.
- `OASIS-OPERATOR.txt` — knowledge review, approval, and publication workflow.

The hotel service entry point is `oasis.api:app`. Spring Boot calls it through
a server-side adapter. The Java website and WPF application belong to the separate
HotelManagementSystem project and are not included here. The assistant has no
access to the hotel's MySQL database and cannot modify bookings.

## Installation and tests

Use Python 3.13. Running the RAG service also requires Ollama with
`bge-m3:latest` and `qwen3:4b`, plus a dedicated PostgreSQL database with pgvector.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements-oasis.txt
.\venv\Scripts\python.exe -m pytest tests/oasis -q
```

The default test run does not need live models or a database. Keep
`OASIS_LIVE_TESTS` and `OASIS_HTTP_TESTS` unset for an offline run; these variables
opt into integration checks. Some live tests modify the test index, so use only
a dedicated test database.

## Running the API

Set `OASIS_RAG_CONFIG` to the path of a private JSON configuration file. Required
fields are `runtime_dsn`, using a read-only database account, and `api_key`,
containing at least 32 characters. Optional fields are `embedding_model` and
`llm_model`. Indexing uses a separate configuration containing `indexer_dsn`.
Keep real credentials outside Git.

After preparing a dedicated database and index as described in `OASIS-README.txt`:

```powershell
$env:OASIS_RAG_CONFIG = 'C:\private\oasis\runtime.private.json'
.\venv\Scripts\python.exe -m uvicorn oasis.api:app --host 127.0.0.1 --port 8008 --no-access-log
```

Private API requests use the `X-Oasis-Key` header. Keep the key on the server;
browser clients communicate through the Java adapter. `/health` checks process
liveness; `/ready` checks dependencies and index readiness. The service handles
timeouts, dependency failures, request limits, and untrusted document content.

The PowerShell launchers and `oasis.control` expect the existing
`HotelManagementSystem/AI-BOT` layout, with private configuration in the adjacent
`.local/oasis-rag/` directory. `oasis.bootstrap` provisions the original local
Windows/Docker environment and targets the `at_postgres` container. Review its
target environment before use; it is not a general-purpose installer.
Historical TXT instructions include addresses and measurements from earlier
stages. The knowledge base file determines the current document count.

## Legacy implementation

The root-level `atassistantapi.py`, `embedding.py`, `localdb.py`, Gradio files,
`requirements.txt`, and Docker configuration are preserved from the original
repository. They are not used by `oasis.api:app`. The legacy API includes CRUD
operations and old connection settings; do not expose it publicly.
Use `requirements-oasis.txt` for the hotel service.

GitHub Actions is configured to run offline tests. Real configuration files,
`.env`, virtual environments, logs, database dumps, and local test results are
excluded from this update.
