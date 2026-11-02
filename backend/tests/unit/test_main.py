"""FastAPI application (Technical Design §2.1, §7): wiring, start-up, and fail-closed configuration."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import ENV_VAR_NAMES, ConfigError, Settings
from app.main import app, create_app

PATHS = {"/auth/demo-login", "/auth/logout", "/auth/me", "/intake/extract", "/scenarios", "/scenarios/{scenario_id}",
         "/scenarios/{scenario_id}/clarifications", "/scenarios/{scenario_id}/evidence", "/evidence/{evidence_id}/verify",
         "/scenarios/{scenario_id}/withdraw", "/analyzers", "/datasets/network", "/workspaces/{workspace_id}",
         "/workspaces/{workspace_id}/variants", "/workspaces/{workspace_id}/variants/{variant_id}",
         "/workspaces/{workspace_id}/variants/{variant_id}/reset", "/runs/{run_id}", "/workspaces/{workspace_id}/compare",
         "/decisions/{decision_id}/decision-variant", "/decisions/{decision_id}", "/decisions/{decision_id}/dossier",
         "/decisions/{decision_id}/approve", "/decisions/{decision_id}/reject", "/decisions/{decision_id}/execute",
         "/decisions/{decision_id}/audit", "/health"}


def test_module_exposes_an_app_for_uvicorn() -> None:
    assert isinstance(app, FastAPI)


def test_create_app_uses_given_settings() -> None:
    settings = Settings(port=8100)
    assert create_app(settings).state.settings is settings


def test_invalid_configuration_stops_start_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR_NAMES["llm_enabled"], "maybe")
    with pytest.raises(ConfigError):
        create_app()


def test_every_must_endpoint_of_technical_design_7_2_exists() -> None:
    assert set(create_app(Settings()).openapi()["paths"]) == PATHS  # rows 25, 27, 28 (Optional, Should) are not built


@pytest.mark.parametrize("path", ["/", "/docs", "/redoc"])
def test_no_docs_pages_are_served(path: str, tmp_path: object) -> None:  # NFR-08: no CDN assets
    settings = Settings(db_path=tmp_path / "trace.sqlite3")  # type: ignore[operator]
    with TestClient(create_app(settings, environ={})) as client:
        assert client.get(path).status_code == 404


def test_start_up_builds_the_orchestrator_from_settings(tmp_path: object) -> None:
    settings = Settings(db_path=tmp_path / "trace.sqlite3")  # type: ignore[operator]
    with TestClient(create_app(settings, environ={})) as client:
        health = client.get("/health").json()
    assert (health["status"], health["auth_configured"]) == ("ok", False)  # no users configured: no one can sign in
