"""FastAPI application (Technical Design §2.1, §7, §9; architecture §9.5).

`create_app` wires the HTTP API to one Decision Orchestrator, built at start-up
from the settings by `app.orchestrator.factory` (database, dataset, registry,
rule pack, keyword table, demo users). An invalid dataset or configuration
stops start-up (fail closed). Building happens in the lifespan, so importing
this module writes nothing. CORS allows only the configured origin and the
`Authorization` and `Content-Type` headers (FR-AUTH-10). Interactive docs stay
off: they load assets from a CDN, and the app works offline (NFR-08).
"""

import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import errors
from app.api.routes import router
from app.config import Settings, load_settings
from app.orchestrator.factory import build_orchestrator
from app.orchestrator.orchestrator import DecisionOrchestrator

def create_app(settings: Settings | None = None, *, orchestrator: DecisionOrchestrator | None = None,
               environ: Mapping[str, str] | None = None) -> FastAPI:
    """Build the application. Invalid configuration raises ConfigError, so start-up fails closed."""
    settings = load_settings() if settings is None else settings

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        built = orchestrator is None
        app.state.orchestrator = orchestrator or build_orchestrator(settings, os.environ if environ is None else environ)
        yield
        if built:
            app.state.orchestrator.db.close()

    app = FastAPI(title="TRACE", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(CORSMiddleware, allow_origins=[settings.cors_origin], allow_methods=["GET", "POST", "PATCH"],
                       allow_headers=["Authorization", "Content-Type"])
    errors.install(app)
    app.include_router(router)
    return app


app = create_app()
