"""FastAPI application shell (Technical Design §2.1).

Routers, CORS (FR-AUTH-10), and start-up checks are added with the components
they serve (M9, M10). Until then the application exposes no endpoints.
"""

from fastapi import FastAPI

from app.config import Settings, load_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application. Invalid configuration raises ConfigError, so start-up fails closed."""
    settings = load_settings() if settings is None else settings
    # The interactive docs pages load assets from a CDN; they stay off so the app works offline (NFR-08).
    app = FastAPI(title="TRACE", docs_url=None, redoc_url=None)
    app.state.settings = settings
    return app


app = create_app()
