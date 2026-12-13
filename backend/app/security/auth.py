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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from app.security.policy import config_dir

logger = logging.getLogger(__name__)
MIN_KEY_LENGTH = 16


@dataclass(frozen=True)
class User:
    username: str
    role: str
    attributes: Dict[str, str] = field(default_factory=dict)   # e.g. provider_id, used by clinical row filters


@dataclass(frozen=True)
class _Account:
    username: str
    role: str
    api_key: str
    attributes: Dict[str, str] = field(default_factory=dict)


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
        accounts.append(_Account(str(entry["username"]), str(entry["role"]), key,
                                 {str(k): str(v) for k, v in (entry.get("attributes") or {}).items()}))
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
    return User(match.username, match.role, match.attributes) if match else None


def demo_user(username: Optional[str], path: Optional[Path] = None) -> Optional[User]:
    """
    Role switcher of the local demo dashboard: look a demo user up by name, without a key. Only works when the server was
    started with DEMO_MODE=true (scripts/demo_clinical.sh does that and listens on this computer only). Off by default.
    """
    from app.core.config import settings

    if not settings.DEMO_MODE or not username:
        return None
    path = Path(path) if path else config_dir() / "users.yaml"
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    for entry in data.get("users") or []:
        if entry.get("username") == username:
            return User(str(entry["username"]), str(entry["role"]),
                        {str(k): str(v) for k, v in (entry.get("attributes") or {}).items()})
    return None
