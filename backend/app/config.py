"""Application settings loaded from environment variables (Technical Design §12.1).

There is no .env parsing library: developers export variables from their shell
(Technical Design §15). An empty value is treated as unset, so an exported but
blank line from .env.example falls back to the default.

Demo users and passwords (TRACE_DEMO_USERS, TRACE_DEMO_PASSWORD_<USER_ID>) are
loaded by demo authentication, not here, so secrets never enter Settings.
SAP Generative AI Hub and SAP HANA Cloud variables are not defined until their
verification gates (CLAUDE.md §10.2, §10.3).
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

# Setting name -> environment variable name.
# Only TRACE_LLM_ENABLED is a confirmed name (spec §4.2). Every other name is
# PROPOSED by Technical Design §12.1 and pending owner confirmation (ADR-35).
ENV_VAR_NAMES: Mapping[str, str] = {
    "env": "TRACE_ENV",
    "host": "TRACE_HOST",
    "port": "TRACE_PORT",
    "db_path": "TRACE_DB_PATH",
    "data_dir": "TRACE_DATA_DIR",
    "cors_origin": "TRACE_CORS_ORIGIN",
    "llm_enabled": "TRACE_LLM_ENABLED",
    "llm_timeout_seconds": "TRACE_LLM_TIMEOUT_SECONDS",
}


class ConfigError(ValueError):
    """An environment variable has an invalid value. Start-up must stop."""


@dataclass(frozen=True)
class Settings:
    env: str = "local"
    host: str = "127.0.0.1"  # FR-AUTH-10
    port: int = 8000
    db_path: Path = Path("./trace.sqlite3")
    data_dir: Path = Path("app/data/simulated/sim-network-v1")
    cors_origin: str = "http://localhost:5173"  # FR-AUTH-10
    llm_enabled: bool = False  # spec §4.2: disabled by default
    llm_timeout_seconds: int = 10  # FR-LLM-02


def _parse_bool(name: str, raw: str) -> bool:
    lowered = raw.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    raise ConfigError(f"{name} must be 'true' or 'false'")


def _parse_int(name: str, raw: str, minimum: int, maximum: int | None = None) -> int:
    if not (raw.isascii() and raw.isdigit()):
        raise ConfigError(f"{name} must be a whole number")
    value = int(raw)
    if value < minimum or (maximum is not None and value > maximum):
        upper = "" if maximum is None else f" and at most {maximum}"
        raise ConfigError(f"{name} must be at least {minimum}{upper}")
    return value


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Build Settings from the environment, using defaults for unset or empty values."""
    env = os.environ if environ is None else environ
    raw = {key: env.get(var, "").strip() for key, var in ENV_VAR_NAMES.items()}
    values: dict[str, object] = {}

    for key in ("env", "host", "cors_origin"):
        if raw[key]:
            values[key] = raw[key]
    for key in ("db_path", "data_dir"):
        if raw[key]:
            values[key] = Path(raw[key])
    if raw["port"]:
        values["port"] = _parse_int(ENV_VAR_NAMES["port"], raw["port"], minimum=1, maximum=65535)
    if raw["llm_enabled"]:
        values["llm_enabled"] = _parse_bool(ENV_VAR_NAMES["llm_enabled"], raw["llm_enabled"])
    if raw["llm_timeout_seconds"]:
        values["llm_timeout_seconds"] = _parse_int(
            ENV_VAR_NAMES["llm_timeout_seconds"], raw["llm_timeout_seconds"], minimum=1
        )

    return Settings(**values)  # type: ignore[arg-type]
