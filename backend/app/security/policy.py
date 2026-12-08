"""
Loading the RBAC policies from config/rbac_policies.yaml into plain Python objects.

A policy is data, not code: adding a role means editing the YAML, and the same checks
(app/security/permissions.py) then apply to it. Unknown keys or a malformed file raise an error at start-up
instead of silently granting access ("fail closed").
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Set

import yaml

ALLOWED_KEYS = {"description", "tables", "denied_columns", "masked_columns", "aggregate_only", "row_filters"}


class PolicyError(ValueError):
    """The policy file is missing or malformed."""


@dataclass(frozen=True)
class Policy:
    role: str
    description: str = ""
    tables: Optional[frozenset] = None                 # None = every table ("*")
    denied_columns: Dict[str, frozenset] = field(default_factory=dict)
    masked_columns: Dict[str, frozenset] = field(default_factory=dict)
    aggregate_only: bool = False
    row_filters: Dict[str, str] = field(default_factory=dict)

    @property
    def is_unrestricted(self) -> bool:
        """True only for a role with every table and no column, row or aggregate rule (e.g. admin)."""
        return (self.tables is None and not self.denied_columns and not self.masked_columns
                and not self.aggregate_only and not self.row_filters)

    def allows_table(self, table: str) -> bool:
        return self.tables is None or table.lower() in self.tables

    def allowed_tables(self, all_tables) -> Set[str]:
        return {t for t in all_tables if self.allows_table(t)}

    def restricted_tables(self) -> Set[str]:
        """Tables with denied or masked columns (SELECT * is refused on these)."""
        return {t for t, cols in {**self.denied_columns, **self.masked_columns}.items() if cols}


def config_dir() -> Path:
    """config/ at the repository root (local runs) or /app/config (Docker, mounted by docker-compose)."""
    from app.core.config import settings

    if settings.RBAC_CONFIG_DIR:
        return Path(settings.RBAC_CONFIG_DIR)
    env = os.getenv("RBAC_CONFIG_DIR")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    for candidate in (here.parents[3] / "config", here.parents[2] / "config"):
        if (candidate / "rbac_policies.yaml").exists():
            return candidate
    return here.parents[3] / "config"


def _lower_map(raw, role: str, key: str) -> Dict[str, frozenset]:
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        raise PolicyError(f"role '{role}': {key} must map table -> list of columns")
    out = {}
    for table, cols in raw.items():
        if not isinstance(cols, list) or not all(isinstance(c, str) for c in cols):
            raise PolicyError(f"role '{role}': {key}.{table} must be a list of column names")
        out[str(table).lower()] = frozenset(c.lower() for c in cols)
    return out


def parse_policies(data) -> Dict[str, Policy]:
    if not isinstance(data, dict) or not isinstance(data.get("roles"), dict) or not data["roles"]:
        raise PolicyError("policy file must contain a non-empty 'roles' mapping")
    policies: Dict[str, Policy] = {}
    for role, spec in data["roles"].items():
        spec = spec or {}
        unknown = set(spec) - ALLOWED_KEYS
        if unknown:
            raise PolicyError(f"role '{role}': unknown keys {sorted(unknown)}")
        tables = spec.get("tables")
        if tables == "*":
            table_set = None
        elif isinstance(tables, list) and all(isinstance(t, str) for t in tables):
            table_set = frozenset(t.lower() for t in tables)
        else:
            # No 'tables' key means no tables, not all tables: forgetting a line must not grant access
            raise PolicyError(f"role '{role}': 'tables' must be \"*\" or a list of table names")
        row_filters = spec.get("row_filters") or {}
        if not isinstance(row_filters, dict) or not all(isinstance(v, str) for v in row_filters.values()):
            raise PolicyError(f"role '{role}': row_filters must map table -> SQL condition")
        policies[str(role)] = Policy(
            role=str(role),
            description=str(spec.get("description") or "").strip(),
            tables=table_set,
            denied_columns=_lower_map(spec.get("denied_columns"), role, "denied_columns"),
            masked_columns=_lower_map(spec.get("masked_columns"), role, "masked_columns"),
            aggregate_only=bool(spec.get("aggregate_only", False)),
            row_filters={str(k).lower(): v for k, v in row_filters.items()},
        )
    return policies


def load_policies(path: Optional[Path] = None) -> Dict[str, Policy]:
    path = Path(path) if path else config_dir() / "rbac_policies.yaml"
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except OSError as exc:
        raise PolicyError(f"cannot read policy file {path}: {exc}") from exc
    return parse_policies(data)


_cache: Optional[Dict[str, Policy]] = None


def get_policy(role: str) -> Optional[Policy]:
    """The policy for a role, or None if the role does not exist (callers must then refuse)."""
    global _cache
    if _cache is None:
        _cache = load_policies()
    return _cache.get(role)


def reset_cache() -> None:
    global _cache
    _cache = None
