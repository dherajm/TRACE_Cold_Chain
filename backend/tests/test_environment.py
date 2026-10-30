"""M1: the Python environment and test harness initialize (CLAUDE.md §12 step 1)."""

import socket
import sys

import pydantic
import pytest

from tests.conftest import NetworkAccessBlocked


def test_python_version_is_at_least_3_11() -> None:
    assert sys.version_info >= (3, 11)


def test_pydantic_is_v2() -> None:
    assert pydantic.VERSION.split(".")[0] == "2"


def test_app_package_is_importable() -> None:
    import app.config
    import app.models.common
    import app.models.errors
    import app.models.provenance
    import app.models.versions  # noqa: F401


def test_network_connections_are_blocked() -> None:
    with pytest.raises(NetworkAccessBlocked):
        socket.create_connection(("192.0.2.1", 80), timeout=1)
