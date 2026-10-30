"""Shared test configuration. Tests are deterministic and offline (NFR-10)."""

import socket
from collections.abc import Iterator

import pytest


class NetworkAccessBlocked(RuntimeError):
    pass


def _blocked(*args: object, **kwargs: object) -> None:
    raise NetworkAccessBlocked("tests must not make network connections")


@pytest.fixture(autouse=True)
def network_blocker(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fail any outbound connection attempt (Technical Design §14.3)."""
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    yield
