"""Authentication: Authenticator ABC, Principal, ApiKeyAuth, DevAuth.

Keys are stored as SHA-256 digests — the raw key is never kept in memory after registration.
Keys shorter than 16 characters are rejected. Keys are never logged or echoed.

Usage::

    auth = ApiKeyAuth.from_env()          # reads agentforge_API_KEYS env var (comma-separated)
    auth = ApiKeyAuth({"key1": "alice", "key2": "bob-approver"})   # user_id or "user:roles"
"""
from __future__ import annotations

import hashlib
import logging
import os
import warnings
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("agentforge.server")

_MIN_KEY_LEN = 16


@dataclass(frozen=True)
class Principal:
    """An authenticated caller."""
    user_id: str
    roles: frozenset[str] = field(default_factory=frozenset)

    def has_role(self, role: str) -> bool:
        return role in self.roles

    @property
    def is_approver(self) -> bool:
        return "approver" in self.roles


class Authenticator(ABC):
    """Plug in your own by subclassing and implementing `authenticate_token`."""

    @abstractmethod
    async def authenticate_token(self, token: str) -> Principal | None:
        """Return a Principal for a valid token, None otherwise."""


class ApiKeyAuth(Authenticator):
    """API-key authentication. Keys are stored as SHA-256(key); the raw value is discarded.

    Key string format: `user_id` or `user_id:role1,role2`.
    Example: ``{"supersecretkey": "alice:user,approver"}``.
    """

    def __init__(self, keys: dict[str, str]) -> None:
        """``keys``: mapping of *raw* API key to ``"user_id"`` or ``"user_id:role1,role2"``."""
        self._map: dict[str, Principal] = {}
        for raw_key, spec in keys.items():
            if len(raw_key) < _MIN_KEY_LEN:
                raise ValueError(
                    f"API key for {spec!r} is too short (minimum {_MIN_KEY_LEN} characters)."
                )
            digest = _digest(raw_key)
            if ":" in spec:
                uid, roles_part = spec.split(":", 1)
                roles: frozenset[str] = frozenset(r.strip() for r in roles_part.split(",") if r.strip())
            else:
                uid, roles = spec, frozenset({"user"})
            if not roles:
                roles = frozenset({"user"})
            self._map[digest] = Principal(user_id=uid.strip(), roles=roles)

    async def authenticate_token(self, token: str) -> Principal | None:
        return self._map.get(_digest(token))

    @classmethod
    def from_env(cls, env_var: str = "agentforge_API_KEYS") -> "ApiKeyAuth":
        """Read key=spec pairs from an environment variable.

        Entries can be separated by semicolons or commas.
        Roles within a spec may also be comma-separated (e.g. key=user:role1,role2).

        Example::

            agentforge_API_KEYS=secretkey1=alice,secretkey2=bob:user,approver
        """
        raw = os.environ.get(env_var, "")
        keys: dict[str, str] = {}
        parts = raw.split(";") if ";" in raw else raw.split(",")
        current_k: str | None = None
        for part in parts:
            part = part.strip()
            if not part:
                continue
            if "=" in part:
                k, v = part.split("=", 1)
                current_k = k.strip()
                keys[current_k] = v.strip()
            elif current_k is not None:
                keys[current_k] = f"{keys[current_k]},{part}"
            else:
                raise ValueError(
                    f"Bad entry in {env_var}: {part!r}. Expected format: key=user_id or key=user_id:role1,role2"
                )
        return cls(keys)

    def add_key(self, raw_key: str, spec: str) -> None:
        """Register an additional key at runtime."""
        if len(raw_key) < _MIN_KEY_LEN:
            raise ValueError(f"Key too short (minimum {_MIN_KEY_LEN} characters).")
        digest = _digest(raw_key)
        if ":" in spec:
            uid, roles_part = spec.split(":", 1)
            roles: frozenset[str] = frozenset(r.strip() for r in roles_part.split(",") if r.strip())
        else:
            uid, roles = spec, frozenset({"user"})
        self._map[digest] = Principal(user_id=uid.strip(), roles=roles or frozenset({"user"}))


class DevAuth(Authenticator):
    """Single-user auth for local development. Warns if bound to a non-loopback address."""

    def __init__(self, user_id: str = "dev", roles: frozenset[str] | None = None) -> None:
        self._principal = Principal(
            user_id=user_id,
            roles=roles if roles is not None else frozenset({"user", "approver"}),
        )

    async def authenticate_token(self, token: str) -> Principal | None:  # noqa: ARG002
        return self._principal  # accepts any token

    def warn_if_public(self, host: str) -> None:
        if host not in ("127.0.0.1", "localhost", "::1"):
            warnings.warn(
                f"DevAuth is enabled and the server is bound to {host!r}. "
                "DevAuth accepts any token — do not expose this to the internet.",
                stacklevel=3,
            )


def _digest(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def principal_from_dict(d: dict[str, Any]) -> Principal:
    return Principal(user_id=d["user_id"], roles=frozenset(d.get("roles", ["user"])))
