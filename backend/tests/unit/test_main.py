"""FastAPI application shell (Technical Design §2.1). No endpoints exist before M10."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import ENV_VAR_NAMES, ConfigError, Settings
from app.main import app, create_app


def test_module_exposes_an_app_for_uvicorn() -> None:
    assert isinstance(app, FastAPI)


def test_create_app_uses_given_settings() -> None:
    settings = Settings(port=8100)
    assert create_app(settings).state.settings is settings


def test_invalid_configuration_stops_start_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR_NAMES["llm_enabled"], "maybe")
    with pytest.raises(ConfigError):
        create_app()


def test_shell_defines_no_endpoints() -> None:
    shell = create_app(Settings())
    assert [route.path for route in shell.routes] == ["/openapi.json"]
    assert shell.openapi()["paths"] == {}


@pytest.mark.parametrize("path", ["/", "/docs", "/redoc"])
def test_requests_are_not_answered(path: str) -> None:
    with TestClient(create_app(Settings())) as client:
        assert client.get(path).status_code == 404
