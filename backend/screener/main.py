import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any

import structlog
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, Histogram
from sqlalchemy import func, select

from screener.api.v1 import accounts, library, market
from screener.api.v1.types import Health
from screener.chat import routes
from screener.config import ROOT, Settings
from screener.core.body import RequestSizeLimit
from screener.core.metrics import SNAPSHOT_AGE, scrape
from screener.core.state import State
from screener.db import models as m
from screener.db.session import Database, uid
from screener.dsl.validator import Invalid
from screener.nlp.parser import LLMClient, Parser, ServiceUnavailable

HTTP_TIME = Histogram(
    "screener_http_request_duration_seconds",
    "Request latency",
    ["method", "route", "status"],
)
log = structlog.get_logger()
CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"


def create_app(settings: Settings | None = None, client: LLMClient | None = None) -> FastAPI:
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        structlog.configure(
            processors=[
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.JSONRenderer(),
            ],
            wrapper_class=structlog.make_filtering_bound_logger(
                getattr(logging, cfg.log_level.upper(), logging.INFO)
            ),
        )
        db = Database(cfg)
        try:
            db.initialize()
            app.state.db = db
            app.state.cache = State(cfg)
            app.state.parser = Parser(db, app.state.cache, client)
            yield
        finally:
            if hasattr(app.state, "cache") and app.state.cache.redis is not None:
                app.state.cache.redis.close()
            db.close()

    app = FastAPI(
        title="NL Stock Screener",
        description=(
            "Try GET /api/v1/metrics without signing in. On the fixture demo, execute "
            "POST /api/v1/auth/demo once to start your own browser session. Then execute "
            'POST /api/v1/screens/run with `{"screen":{"limit":5},"page_size":5}`. '
            "On a live-data deployment, sign in to the screener first."
        ),
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
        lifespan=lifespan,
    )
    for router in [accounts.router, library.router, market.router, routes.router]:
        app.include_router(router, prefix="/api/v1")
    app.add_middleware(RequestSizeLimit)

    def problem(
        req: Request,
        status: int,
        title: str,
        errors: list[Any] | None = None,
        headers: Any = None,
    ) -> JSONResponse:
        return JSONResponse(
            {
                "type": "/errors/" + str(status),
                "title": title,
                "status": status,
                "errors": errors or [],
                "request_id": req.state.request_id,
            },
            status_code=status,
            headers=headers,
            media_type="application/problem+json",
        )

    @app.exception_handler(Invalid)
    async def invalid(req: Request, exc: Invalid) -> Response:
        return problem(
            req,
            422,
            exc.message,
            [{"code": exc.code, "path": exc.path, "message": exc.message}],
        )

    @app.exception_handler(RequestValidationError)
    async def input_error(req: Request, exc: RequestValidationError) -> Response:
        codes = {
            "clauses": "TOO_MANY_CLAUSES",
            "any_of": "TOO_MANY_CONDITIONS",
            "sort": "TOO_MANY_SORT_KEYS",
            "columns": "TOO_MANY_COLUMNS",
            "values": "TOO_MANY_VALUES",
        }
        errors = [
            {
                "code": codes.get(str(e["loc"][-1]), "INVALID_INPUT")
                if e["type"] == "too_long"
                else "INVALID_INPUT",
                "path": ".".join(str(v) for v in e["loc"]),
                "message": e["msg"],
            }
            for e in exc.errors()
        ]
        return problem(
            req,
            400 if any(e["type"] == "json_invalid" for e in exc.errors()) else 422,
            errors[0]["message"],
            errors,
        )

    @app.exception_handler(HTTPException)
    async def http_error(req: Request, exc: HTTPException) -> Response:
        return problem(req, exc.status_code, str(exc.detail), headers=exc.headers)

    @app.exception_handler(ServiceUnavailable)
    async def unavailable(req: Request, exc: ServiceUnavailable) -> Response:
        return problem(req, 503, str(exc))

    @app.middleware("http")
    async def observe(
        req: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        given = req.headers.get("x-request-id", "")
        req.state.request_id = given if re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", given) else uid()
        start = time.perf_counter()
        try:
            response = await call_next(req)
        except Exception as exc:
            log.error("request_failed", request_id=req.state.request_id, error=type(exc).__name__)
            response = problem(req, 500, "The request could not be completed.")
        route = getattr(req.scope.get("route"), "path", "unmatched")
        elapsed = time.perf_counter() - start
        HTTP_TIME.labels(req.method, route, str(response.status_code)).observe(elapsed)
        log.info(
            "request",
            request_id=req.state.request_id,
            method=req.method,
            route=route,
            user_hash=getattr(req.state, "actor_hash", None),
            status=response.status_code,
            latency_ms=round(elapsed * 1000),
        )
        response.headers.update(
            {
                "X-Request-ID": req.state.request_id,
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "strict-origin-when-cross-origin",
                "Content-Security-Policy": CSP,
            }
        )
        return response

    @app.get("/healthz", include_in_schema=False)
    @app.get("/api/v1/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    @app.get("/api/v1/readyz", response_model=Health, responses={503: {"model": Health}})
    def ready(request: Request, response: Response) -> Health:
        checks = {}
        day = None
        try:
            with request.app.state.db.ro.connect() as conn:
                day = conn.scalar(select(func.max(m.snapshot.c.price_as_of)))
            checks["database"] = "ready"
            checks["snapshot"] = "available" if day else "awaiting_seed"
            if day:
                SNAPSHOT_AGE.set((date.today() - date.fromisoformat(day)).days * 24)
            if cfg.data_source == "live" and (
                not day or (date.today() - date.fromisoformat(day)).days > 5
            ):
                checks["snapshot"] = "stale"
        except Exception:
            checks["database"] = "unavailable"
        try:
            if request.app.state.cache.redis is not None:
                request.app.state.cache.redis.ping()
            checks["cache"] = "local" if cfg.runtime_mode == "local" else "ready"
        except Exception:
            checks["cache"] = "unavailable"
        ok = not any(c in {"unavailable", "stale"} for c in checks.values())
        response.status_code = 200 if ok else 503
        return Health(status="ready" if ok else "degraded", checks=checks, data_as_of=day)

    @app.get("/api/v1/config")
    def config() -> dict[str, Any]:
        return {
            "demo_access": cfg.demo_access and cfg.data_source == "fixture",
            "data_source": cfg.data_source,
            "parser": "model" if cfg.openai_api_key else "offline",
            "catalog_version": "1.0",
        }

    @app.get("/internal/metrics", include_in_schema=False)
    def prometheus() -> Response:
        if not cfg.expose_internal_metrics:
            raise HTTPException(404, "Route not found.")
        return Response(content=scrape(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    app.mount(
        "/api/docs-assets",
        StaticFiles(packages=[("swagger_ui", "static")]),
        name="swagger_assets",
    )

    @app.get("/api/docs", response_class=HTMLResponse, include_in_schema=False)
    def docs() -> str:
        return (
            '<!doctype html><html lang="en"><title>NL Stock Screener API</title>'
            '<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<link rel="stylesheet" href="/api/docs-assets/swagger-ui.css"><div id="swagger-ui"></div>'
            '<script src="/api/docs-assets/swagger-ui-bundle.js"></script><script src="/api/docs-init.js"></script></html>'
        )

    @app.get("/api/docs-init.js", include_in_schema=False)
    def docs_js() -> FileResponse:
        return FileResponse(
            Path(__file__).parent / "api/swagger-init.js", media_type="text/javascript"
        )

    if (ROOT / "frontend/dist/index.html").exists():
        dist = (ROOT / "frontend/dist").resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path.startswith(("api/", "internal/")):
                raise HTTPException(404, "Route not found.")
            candidate = (dist / path).resolve()
            if not candidate.is_relative_to(dist):
                raise HTTPException(404, "File not found.")
            return FileResponse(candidate if candidate.is_file() else dist / "index.html")

    return app
