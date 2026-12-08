"""Where secrets and env vars are read from. Values are returned, never logged or stored.

A secret NAME is looked up, in order, in:
  1. the environment variable NAME
  2. the file named by the environment variable NAME_FILE (Docker/Kubernetes convention)
  3. the file <secrets_dir>/NAME (default /run/secrets, Docker secrets)
"""

import os
import re
from collections.abc import Mapping
from pathlib import Path

DEFAULT_SECRETS_DIR = Path("/run/secrets")
_VALID_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def is_valid_name(name: str) -> bool:
    return bool(_VALID_NAME.match(name))


def lookup_hint(name: str, secrets_dir: Path | str | None = None) -> str:
    """Human-readable list of places a secret is searched (names only)."""
    base = Path(secrets_dir) if secrets_dir is not None else DEFAULT_SECRETS_DIR
    return f"environment variable {name}, {name}_FILE, or {base / name}"


def get_secret(
    name: str,
    *,
    environ: Mapping[str, str] | None = None,
    secrets_dir: Path | str | None = None,
) -> str | None:
    """Return the secret's value, or None if it isn't available. Empty counts as missing."""
    if not is_valid_name(name):
        raise ValueError(f"Invalid secret name {name!r}")  # also blocks path traversal
    env = os.environ if environ is None else environ
    if value := env.get(name):
        return value

    candidates: list[Path] = []
    if file_ref := env.get(f"{name}_FILE"):
        candidates.append(Path(file_ref))
    candidates.append((Path(secrets_dir) if secrets_dir is not None else DEFAULT_SECRETS_DIR) / name)
    for path in candidates:
        try:
            if path.is_file() and (value := path.read_text(encoding="utf-8").strip()):
                return value
        except OSError:
            continue
    return None
