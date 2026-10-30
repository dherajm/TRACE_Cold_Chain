"""Settings loading (Technical Design §12.1).

Variable names are looked up through ENV_VAR_NAMES, so these tests do not
depend on the outcome of ADR-35 (names pending owner confirmation).
"""

import dataclasses
from pathlib import Path

import pytest

from app.config import ENV_VAR_NAMES, ConfigError, Settings, load_settings


def env(**values: str) -> dict[str, str]:
    return {ENV_VAR_NAMES[key]: value for key, value in values.items()}


def test_env_var_names_cover_every_setting() -> None:
    assert set(ENV_VAR_NAMES) == {field.name for field in dataclasses.fields(Settings)}
    assert len(set(ENV_VAR_NAMES.values())) == len(ENV_VAR_NAMES)


def test_llm_enabled_name_is_the_confirmed_name() -> None:
    # The one name confirmed by the spec (§4.2), independent of ADR-35.
    assert ENV_VAR_NAMES["llm_enabled"] == "TRACE_LLM_ENABLED"


def test_defaults_when_environment_is_empty() -> None:
    settings = load_settings({})
    assert settings == Settings()
    assert settings.llm_enabled is False
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.llm_timeout_seconds == 10
    assert settings.db_path == Path("./trace.sqlite3")
    assert settings.data_dir == Path("app/data/simulated/sim-network-v1")
    assert settings.cors_origin == "http://localhost:5173"
    assert settings.env == "local"


def test_empty_and_blank_values_fall_back_to_defaults() -> None:
    blank = {name: "" for name in ENV_VAR_NAMES.values()} | env(port="  ")
    assert load_settings(blank) == Settings()


def test_values_are_read_from_the_environment() -> None:
    settings = load_settings(
        env(
            env="demo",
            host="0.0.0.0",
            port="8100",
            db_path="/tmp/x.sqlite3",
            data_dir="data/other",
            cors_origin="http://localhost:3000",
            llm_enabled="TRUE",
            llm_timeout_seconds="30",
        )
    )
    assert settings == Settings(
        env="demo",
        host="0.0.0.0",
        port=8100,
        db_path=Path("/tmp/x.sqlite3"),
        data_dir=Path("data/other"),
        cors_origin="http://localhost:3000",
        llm_enabled=True,
        llm_timeout_seconds=30,
    )


def test_reads_os_environ_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR_NAMES["port"], "9001")
    assert load_settings().port == 9001


def test_explicit_mapping_ignores_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR_NAMES["port"], "not-a-port")
    assert load_settings({}).port == 8000


@pytest.mark.parametrize("raw", ["yes", "1", "on", "enabled", "falsey"])
def test_llm_enabled_rejects_ambiguous_values(raw: str) -> None:
    with pytest.raises(ConfigError, match=ENV_VAR_NAMES["llm_enabled"]):
        load_settings(env(llm_enabled=raw))


@pytest.mark.parametrize("raw", ["0", "65536", "-1", "80.5", "eighty", "²"])
def test_port_rejects_invalid_values(raw: str) -> None:
    with pytest.raises(ConfigError, match=ENV_VAR_NAMES["port"]):
        load_settings(env(port=raw))


@pytest.mark.parametrize("raw", ["0", "-5", "1.5", "ten"])
def test_llm_timeout_rejects_invalid_values(raw: str) -> None:
    with pytest.raises(ConfigError, match=ENV_VAR_NAMES["llm_timeout_seconds"]):
        load_settings(env(llm_timeout_seconds=raw))


def test_error_messages_do_not_echo_values() -> None:
    with pytest.raises(ConfigError) as info:
        load_settings(env(port="secret-looking-value"))
    assert "secret-looking-value" not in str(info.value)


def test_settings_are_frozen() -> None:
    settings = load_settings({})
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.llm_enabled = True  # type: ignore[misc]


def test_settings_hold_no_credentials() -> None:
    # Demo passwords are read by demo authentication; SAP credentials are gated (CLAUDE.md §10).
    for field in dataclasses.fields(Settings):
        assert not any(word in field.name for word in ("password", "secret", "token", "key", "credential"))
