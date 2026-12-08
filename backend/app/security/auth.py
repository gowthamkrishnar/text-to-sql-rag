"""
Demo authentication: an API key (header X-API-Key) identifies a user, and the user has one role.

The mapping user -> role lives in config/users.yaml; the keys themselves come from environment variables
(.env), so no secret is committed. Keys are compared with hmac.compare_digest (constant time).

The client never says which role it has: the role is looked up from the key on the server. That is why
"I am the admin" inside a question changes nothing.

Production: replace this with OAuth 2.0 / OpenID Connect sign-in and short-lived signed JWTs; read the role
from a verified token claim, and rotate / revoke credentials centrally.
"""
from __future__ import annotations

import hmac
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import yaml

from app.security.policy import config_dir

logger = logging.getLogger(__name__)
MIN_KEY_LENGTH = 16


@dataclass(frozen=True)
class User:
    username: str
    role: str


@dataclass(frozen=True)
class _Account:
    username: str
    role: str
    api_key: str


def load_accounts(path: Optional[Path] = None) -> List[_Account]:
    path = Path(path) if path else config_dir() / "users.yaml"
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    accounts = []
    for entry in data.get("users") or []:
        key = os.getenv(str(entry.get("api_key_env", "")), "").strip()
        if len(key) < MIN_KEY_LENGTH:
            logger.info("Demo user %s is disabled: set %s (at least %d characters) to enable it.",
                        entry.get("username"), entry.get("api_key_env"), MIN_KEY_LENGTH)
            continue
        accounts.append(_Account(str(entry["username"]), str(entry["role"]), key))
    return accounts


def authenticate(api_key: Optional[str], accounts: Optional[List[_Account]] = None) -> Optional[User]:
    """The user owning this key, or None. Every account is compared, so timing does not reveal a match."""
    if not api_key:
        return None
    accounts = load_accounts() if accounts is None else accounts
    match = None
    for acc in accounts:
        if hmac.compare_digest(acc.api_key.encode(), api_key.encode()):
            match = acc
    return User(match.username, match.role) if match else None
