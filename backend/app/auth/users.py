"""Demo users (Technical Design §9; FR-AUTH-02, FR-AUTH-03, FR-AUTH-09). Demo only: not production security.

`TRACE_DEMO_USERS` lists `user_id:role` pairs; each password comes from
`TRACE_DEMO_PASSWORD_<USER_ID>` (upper-cased, other characters as `_`). Secrets
come only from the environment, never the repository. Invalid or missing
configuration means no one can sign in. Passwords are compared in constant
time, and an unknown user and a wrong password fail identically.
"""

import hmac
import re
from collections.abc import Mapping
from dataclasses import dataclass

from app.models.common import Role


@dataclass(frozen=True)
class DemoUser:
    user_id: str
    role: Role
    password: str

    def __repr__(self) -> str:  # never print the password
        return f"DemoUser(user_id={self.user_id!r}, role={self.role.value!r})"


def password_variable(user_id: str) -> str:
    return "TRACE_DEMO_PASSWORD_" + re.sub(r"[^A-Z0-9]", "_", user_id.upper())


def load_users(environ: Mapping[str, str]) -> dict[str, DemoUser]:
    users: dict[str, DemoUser] = {}
    for item in filter(None, (part.strip() for part in environ.get("TRACE_DEMO_USERS", "").split(","))):
        user_id, _, role = item.partition(":")
        password = environ.get(password_variable(user_id), "")
        if not user_id or role not in Role.__members__.values() or not password or user_id in users:
            return {}  # invalid configuration: no one can sign in (FR-AUTH-09)
        users[user_id] = DemoUser(user_id, Role(role), password)
    return users


def check_password(users: Mapping[str, DemoUser], user_id: str, password: str) -> DemoUser | None:
    user = users.get(user_id)
    expected = user.password if user is not None else "\0" * max(len(password), 1)
    matches = hmac.compare_digest(expected.encode("utf-8"), password.encode("utf-8"))
    return user if user is not None and matches else None
