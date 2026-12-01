OASIS OF COMFORT — CONSULTATION RAG
=================================
Roadmap work started 21.11.2026. Current open tasks:
  ../docs/ai-assistant-stage6/work-status.json
Verified completed tasks:
  ../docs/ai-assistant-stage6/completed-work.txt
The original course-roadmap.txt remains a reference, not the mutable task list.

LOCAL CONTROL (from AI-BOT)
--------------------------
  .\venv\Scripts\python.exe -m oasis.control status
  .\venv\Scripts\python.exe -m oasis.control start
  .\venv\Scripts\python.exe -m oasis.control stop
  .\venv\Scripts\python.exe -m oasis.control pause-rag
Requires local Docker/CIM/network permissions (run outside a restricted sandbox).
Start never provisions, clears or indexes a DB. It starts only an existing AI
pgvector container if needed, then Ollama, RAG and Java. MySQL must already run.
Stop terminates only processes journaled by this controller, after verifying
PID/creation time/executable/command. It leaves pre-existing apps and all DB
containers running. Do not rebuild the Java JAR while the application is running.
pause-rag leaves Java/Ollama/operator running for offline knowledge publication.
Operator workflow and Markdown metadata: OASIS-OPERATOR.txt.
/health is private liveness; /ready checks both model manifests, full knowledge
checksums and SELECT-only runtime permissions without generation or writes.
Readiness does not promise a future LLM generation cannot fail; generation errors
remain bounded by the existing provider timeouts and safe 503 behavior.

FOLLOW-UP MEMORY
----------------
The browser sends only message/language. Spring assigns an opaque conversation
ID scoped to its HTTP session; callers cannot choose it through browser JSON.
FastAPI keeps up to four approved document-topic IDs for an elliptical follow-up,
TTL 10 minutes, at most 1000 session/language entries. Raw user questions and model
prose are not stored as history. Full new questions get fresh unanchored retrieval.
EN/RO/RU contexts are isolated. A new conversation rotates the server ID; old topic
metadata expires or is evicted. No persistent transcript or hotel profile linkage.
The "New conversation" button clears the visible messages and rotates context
through a CSRF-protected endpoint. This is short topic memory, not long-term chat.

This is an extension of the existing AI-BOT, not a replacement repository.
The legacy atassistantapi.py, embedding.py, localdb.py, files/, Gradio and their
existing configuration remain preserved. Do not expose the legacy CRUD API.
The hotel entry point is oasis.api:app; it does not import the legacy API,
auto-load .env or export chat text/embeddings to Langfuse.

Verified runtime: Windows, Python 3.13.15, PostgreSQL 15.4, pgvector 0.5.1,
Ollama, FastAPI 0.162.0, ollama SDK 0.4.8, httpx 0.28.1, Pydantic 2.11.10.
requirements-oasis.txt records the tested subset; original requirements remain
unchanged by this stage. Existing venv was reused; no new Python dependency was
installed. The current upstream TestClient emits one deprecation warning.

FIRST-TIME SETUP (from D:\HotelManagementSystem\AI-BOT)
----------------------------------------------------
Use the existing AI PostgreSQL server at_postgres, loopback port 5433.
Do not reset its volumes or restore/delete old documents.
If the existing environment is absent, provision a separate PostgreSQL/pgvector
server deliberately; bootstrap.py refuses to take over an existing oasis DB.
Model downloads use the official Ollama registry (keep old models):
  ollama pull bge-m3
  ollama pull qwen3:4b
Start Ollama if not running (PowerShell, hidden):
  Start-Process "$env:LOCALAPPDATA/Programs/Ollama/ollama.exe" -ArgumentList serve -WindowStyle Hidden
Do not run a second Ollama instance when port 11434 is already listening.

One-time additive provisioning, only the new AI database:
  .\venv\Scripts\python.exe -m oasis.bootstrap
It creates oasis_rag_v1, an indexer owner and a SELECT-only runtime reader.
Passwords and the shared service key are generated into owner-only files in
  D:\HotelManagementSystem\.local\oasis-rag\
services.private.json is for indexing/admin use; runtime.private.json contains
only the reader DSN and service configuration. Neither contains MySQL access.
Never commit or show these files. Existing provisioning is not replayed.

INDEXING (do this before starting the RAG service)
-----------------------------------------------
  $env:PYTHONUTF8='1'
  $env:OASIS_RAG_CONFIG=(Resolve-Path ../.local/oasis-rag/services.private.json).Path
  .\venv\Scripts\python.exe -m oasis.index
Expected: 15 documents, 45 chunks. On an unchanged repeat: embedded=0.
Update one reviewed document in knowledge/oasis/v1/documents.json:
  .\venv\Scripts\python.exe -m oasis.index --document deluxe
There is one semantic paragraph per document/language (maximum 1800 characters).
The paragraph keeps a rule and its qualifications together. IDs are stable:
  document-id:language:0
Only changed checksums are re-embedded; updates are atomic and serialized.
Failures before commit leave the old index usable. Runtime verifies document
checksums, embedding name, dimensions and exact Ollama digest. An incompatible
embedding upgrade requires an explicitly versioned collection/reindex, never
silent reuse of old vectors. This indexer does not crawl or load files/.

For a knowledge update, stop the Oasis RAG process, review all three translations,
increment the KB version, index, rerun tests/evaluation, then restart the service
so its approved manifest snapshot matches the new index. Retire/remove complete
document IDs through a separately reviewed version change; do not blindly purge
old collections. This stage only upserts current documents and removes obsolete
chunks of the explicitly updated Oasis document.

RUN (both scripts reject duplicate listener ports)
-------------------------------------------------
  pwsh -File .\Start-OasisRag.ps1
  pwsh -File ..\hotel-site\hotel-site\Start-OasisJava.ps1
Website: http://127.0.0.1:8086/mysql-catalog
Private FastAPI: http://127.0.0.1:8008 (key required, no browser CORS/CRUD/docs).
Ollama: http://127.0.0.1:11434
Java reads only URL/key from the local private config, forwards only message and
language, and preserves the existing Java/WPF MySQL connections.
Do not put the service key in Java source, HTML, JavaScript or command arguments.
To use another private endpoint, configure oasis.assistant.url/key through the
server environment OASIS_ASSISTANT_URL and OASIS_ASSISTANT_KEY. HTTP is restricted
to loopback; remote deployment needs private HTTPS and secret management.

TEST (from AI-BOT)
------------------
No external model/API costs are involved.
Deterministic API/safety/provider-boundary tests, no live dependencies:
  .\venv\Scripts\python.exe -m pytest tests/oasis/test_pipeline.py -q
Live PostgreSQL/Ollama suite: stop Oasis API before running, since it temporarily
updates one test paragraph and restores it. Never run it against legacy data.
  $env:OASIS_LIVE_TESTS='1'
  $env:OASIS_RAG_CONFIG=(Resolve-Path ../.local/oasis-rag/services.private.json).Path
  .\venv\Scripts\python.exe -m pytest tests/oasis -q --junitxml=output/oasis/all-tests.xml
An explicit foreign-collection canary is kept in the isolated Oasis database to
prove filtering. The hotel collection still has exactly 45 chunks. The old site's
26 Markdown file hashes are verified unchanged. The connected old at_data_db was
empty at inspection; no old embeddings were deleted.

QUALITY EVALUATION (actual local models and pgvector, not mocks)
-------------------------------------------------------------
  $env:OASIS_RAG_CONFIG=(Resolve-Path ../.local/oasis-rag/runtime.private.json).Path
  .\venv\Scripts\python.exe -m oasis.evaluate
  .\venv\Scripts\python.exe -m oasis.evaluate --dataset evaluation/oasis-holdout-v1.json --output holdout.json
Results: output/oasis/evaluation.json and holdout.json.
The datasets are never indexed. Machine reports include questions, expected
documents, ranked results, selected documents, actual answers, model digests,
dataset and knowledge hashes and per-question latency. The main 36-question set
was used during development. The additional 12 questions were introduced after
prompt selection; neither is a large external independent benchmark.
Correctness is deterministic coverage of expected document/fact IDs and expected
safe behavior. Exact evidence support compares output against approved localized
paragraphs; it is not an independent LLM faithfulness judge. Language correctness
is checked against the approved requested-language text. Recall@6/MRR use the
eligible non-guard cases with annotated relevant documents. No paid judge is used.
Latency is the local RAG service method (including retrieval/LLM where called),
not browser page-load time; model warm-up/hardware/load affect it. Guarded refusals
and non-guard latency are reported separately.

JAVA BUILD / HTTP / CHROME (from hotel-site\hotel-site)
------------------------------------------------------
Stop ONLY the Java PID reported by its launcher before rebuilding its locked JAR.
  $env:JAVA_HOME=Join-Path $env:USERPROFILE '.jdks/openjdk-23.0.2'
  .\mvnw.cmd -B -ntp -Passistant-http-it '-Dit.test=AssistantHttpIT,LegacySiteLocalizationIT,CustomerAuthenticationIT,CustomerStayHttpIT' verify
Java release target remains 17. JDK 25 caused pre-existing Mockito instrumentation
errors in this environment; JDK 23 is the verified toolchain.
AssistantHttpIT uses a clearly identified fake FastAPI socket and actual Spring
HTTP/security. The Chrome script exercises the REAL full stack:
  python src/test/resources/Test-OasisAssistant.py
It uses installed Google Chrome through Playwright, checks EN/RO/RU, 390px mobile,
focus/Escape, sources, XSS, refusal, UI error state and the existing synthetic
customer's server quote without confirming/creating a booking. Test UI 503 is
explicitly injected; separate outage checks stop the real FastAPI listener.

SECURITY AND LIMITS
-------------------
The model only selects IDs from retrieved approved paragraphs; arbitrary generated
prose, URLs and IDs never reach the user. This is deliberately extractive RAG.
It can be less conversational and sometimes includes extra relevant paragraphs.
Documents and vector results are treated as untrusted; checksum/source/ID gates
are enforced independently of the prompt. No tools, MySQL credentials or booking
commands are available to the Python service. Dynamic availability and current
prices are directed to the real catalogue/server quote.
Input: 1000 characters and 8 KiB request bytes. Java CSRF remains required.
Java rate: 12/minute/remote address, at most 2 concurrent AI requests. Bounded
in-memory tracking; forged forwarding headers do not bypass the current setup.
FastAPI also allows at most 2 in-flight answers, with a private service key.
Timeouts: connect 2s, Ollama embedding/list 5s, LLM 25s, DB statements 4s;
Java full-response timeout 45s, browser abort 50s. No automatic chat retries.
No conversation history is stored or forwarded. Logs contain only random request
IDs, status and duration; raw messages, provider errors and secrets are excluded.
Java rejects obvious email/phone/password assignments before AI; Python also
blocks obvious personal data. This is not comprehensive PII detection. Do not
send personal data. Deployment needs distributed limits, TLS, operational secret
rotation and broader multilingual/adversarial evaluation, separately from this
local demonstration. Knowledge gaps (contacts, amenities, actual schedule and
refund policy) remain explicit until the hotel provides verified information.

Employer report and diagram: ..\docs\ai-assistant-stage6\
