"""Shared test configuration. Tests are deterministic and offline (NFR-10)."""

import socket
import threading
from collections.abc import Iterator

import pytest

_REAL_CONNECT = socket.socket.connect
_REAL_SOCKETPAIR = socket.socketpair
_LOOPBACK_HOSTS = ("127.0.0.1", "::1")
_state = threading.local()


class NetworkAccessBlocked(RuntimeError):
    pass


def _blocked(*args: object, **kwargs: object) -> None:
    raise NetworkAccessBlocked("tests must not make network connections")


def _connect(sock: socket.socket, address: object) -> None:
    # Only the loopback connection made inside socket.socketpair() is allowed.
    if getattr(_state, "in_socketpair", False) and isinstance(address, tuple) and address[0] in _LOOPBACK_HOSTS:
        return _REAL_CONNECT(sock, address)
    _blocked()


def _socketpair(*args: object, **kwargs: object) -> tuple[socket.socket, socket.socket]:
    """On Windows, socketpair() connects two sockets over loopback; asyncio uses it for its self-pipe."""
    _state.in_socketpair = True
    try:
        return _REAL_SOCKETPAIR(*args, **kwargs)  # type: ignore[arg-type]
    finally:
        _state.in_socketpair = False


@pytest.fixture(autouse=True)
def network_blocker(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fail any outbound connection attempt (Technical Design §14.3)."""
    monkeypatch.setattr(socket.socket, "connect", _connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket, "socketpair", _socketpair)
    yield
