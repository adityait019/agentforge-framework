"""Provenance tracking schema recording framework revision, models, and eval context."""
from __future__ import annotations

import os
import subprocess
from datetime import datetime, timezone
from pydantic import BaseModel, Field


def get_git_commit() -> str:
    """Safely resolve active git commit hash."""
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL)
        return out.decode().strip()
    except Exception:
        return "unknown"


class ProvenanceRecord(BaseModel):
    """Immutable metadata guaranteeing evaluation reproducibility."""
    framework_version: str = "0.7.2"
    git_commit: str = Field(default_factory=get_git_commit)
    model: str = "deterministic-mock"
    provider: str = "deterministic"
    environment: str = Field(default_factory=lambda: os.getenv("ENV", "local"))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
