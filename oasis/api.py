import asyncio
import hmac
import logging
import time
import uuid
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from .config import Settings
from .models import Answer, Question
from .providers import DependencyUnavailable, OllamaProviders
from .service import RagService
from .store import PgVectorStore

log = logging.getLogger("oasis.rag")


def create_app(service=None, api_key=None):
    @asynccontextmanager
    async def lifespan(app):
        if service is None:
            settings = Settings.load()
            app.state.service = RagService(settings, OllamaProviders(settings), PgVectorStore(settings))
            app.state.api_key = settings.api_key
        yield

    app = FastAPI(title="Oasis of Comfort — private RAG", version="1.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.service, app.state.api_key = service, api_key
    app.state.busy = asyncio.Semaphore(2)

    async def authorize(request: Request, x_oasis_key: str = Header(default="")):
        expected = request.app.state.api_key
        if not expected or not hmac.compare_digest(x_oasis_key.encode(), expected.encode()):
            raise HTTPException(401, "unauthorized")

    @app.middleware("http")
    async def bounds(request, call_next):
        request_id = uuid.uuid4().hex
        started = time.perf_counter()
        length = request.headers.get("content-length", "0")
        if not length.isdigit() or int(length) > 8192:
            return JSONResponse({"code": "invalid_request"}, status_code=413)
        if request.method == "POST":
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 8192:
                    return JSONResponse({"code": "invalid_request"}, status_code=413)
            # Preserve bounded body for downstream validation; never log or store it.
            request._body = bytes(body)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-ID"] = request_id
        # No questions, answers, headers, bodies or exception strings in logs.
        log.info("request=%s status=%d duration_ms=%d", request_id, response.status_code,
                 int((time.perf_counter()-started)*1000))
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exception):
        return JSONResponse({"code": "invalid_request"}, status_code=422)

    @app.get("/health", dependencies=[Depends(authorize)])
    async def health(request: Request):
        return {"status": "up", "collection": request.app.state.service.settings.collection}

    @app.get('/ready',dependencies=[Depends(authorize)])
    async def ready(request: Request):
        # No generation, embedding backfill, schema modification or write probe.
        try:
            return await run_in_threadpool(request.app.state.service.readiness)
        except DependencyUnavailable:
            return JSONResponse({'status':'not_ready'},status_code=503)

    @app.post("/v1/answer", response_model=Answer, dependencies=[Depends(authorize)])
    async def answer(question: Question, request: Request):
        if app.state.busy.locked():
            raise HTTPException(429, "busy", headers={"Retry-After": "5"})
        async with app.state.busy:
            try:
                result=await run_in_threadpool(request.app.state.service.answer, question)
                log.info('decision=%s status=%s',result.diagnostic,result.status)
                return result
            except DependencyUnavailable:
                raise HTTPException(503, "assistant_unavailable")

    @app.get("/v1/knowledge/{document_id}", dependencies=[Depends(authorize)])
    async def knowledge(document_id: str, language: str = "en"):
        try:app.state.service.ensure_current_snapshot()
        except DependencyUnavailable:raise HTTPException(503,'assistant_unavailable')
        if language not in ("en", "ro", "ru"):
            raise HTTPException(400, "invalid_language")
        chunks=[c for c in app.state.service.chunks.values() if c.document_id==document_id and c.language==language]
        if not chunks:
            raise HTTPException(404, "not_found")
        c=chunks[0]
        return {"document_id": c.document_id, "title": c.title, "content": '\n\n'.join(c.content for c in chunks),
                "provenance": c.source, "version": app.state.service.data["version"]}
    return app


app = create_app()
