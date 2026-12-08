"""Startup validation: is everything the spec's Config declares actually present?"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agentforge.errors import ConfigurationError
from agentforge.secret_sources import get_secret, lookup_hint
from agentforge.spec.schema import Config


@dataclass(frozen=True)
class ConfigCheck:
    """Result of checking a Config. Contains names and paths only, never values."""

    missing_env_vars: tuple[str, ...] = ()
    missing_secrets: tuple[str, ...] = ()
    missing_files: tuple[str, ...] = ()
    secrets_dir: str | None = None

    @property
    def ok(self) -> bool:
        return not (self.missing_env_vars or self.missing_secrets or self.missing_files)

    def problems(self) -> list[str]:
        out: list[str] = []
        if self.missing_env_vars:
            out.append("missing environment variables: " + ", ".join(self.missing_env_vars))
        for name in self.missing_secrets:
            out.append(f"missing secret {name} (looked in {lookup_hint(name, self.secrets_dir)})")
        if self.missing_files:
            out.append("missing config files: " + ", ".join(self.missing_files))
        return out

    def raise_if_failed(self, context: str | None = None) -> None:
        if not self.ok:
            prefix = "Invalid runtime configuration"
            if context:
                prefix += f" for {context}"
            raise ConfigurationError(prefix + ":\n  - " + "\n  - ".join(self.problems()))


def check_config(
    config: Config,
    *,
    environ: Mapping[str, str] | None = None,
    base_dir: Path | str | None = None,
    secrets_dir: Path | str | None = None,
) -> ConfigCheck:
    """Check every declared env var, secret and external file; report ALL problems at once.

    Empty values count as missing. Relative file paths are resolved against `base_dir`
    (default: the current working directory).
    """
    env = os.environ if environ is None else environ
    base = Path(base_dir) if base_dir is not None else Path.cwd()
    return ConfigCheck(
        missing_env_vars=tuple(n for n in config.env_vars if not env.get(n)),
        missing_secrets=tuple(
            n for n in config.secrets if get_secret(n, environ=env, secrets_dir=secrets_dir) is None
        ),
        missing_files=tuple(p for p in config.external_config if not (base / p).is_file()),
        secrets_dir=str(secrets_dir) if secrets_dir is not None else None,
    )
