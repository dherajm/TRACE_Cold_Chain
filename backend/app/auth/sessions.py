"""In-memory demo sessions (Technical Design §8.6, §9; FR-AUTH-03, FR-AUTH-04, FR-AUTH-06).

An opaque random token maps to (user_id, role, expires_at): login time plus 8
hours, fixed. Sessions are never written to the database; a restart clears
them. Logout deletes the session. The caller supplies the time, so expiry is
testable.
"""

import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.models.common import Role

SESSION_HOURS = 8


@dataclass(frozen=True)
class Session:
    user_id: str
    role: Role
    expires_at: datetime


class SessionStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, Session] = {}

    def create(self, user_id: str, role: Role, now: datetime) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[token] = Session(user_id, role, now + timedelta(hours=SESSION_HOURS))
        return token

    def get(self, token: str | None, now: datetime) -> Session | None:
        if not token:
            return None
        with self._lock:
            session = self._sessions.get(token)
            if session is not None and session.expires_at <= now:
                del self._sessions[token]
                return None
            return session

    def delete(self, token: str) -> bool:
        with self._lock:
            return self._sessions.pop(token, None) is not None
