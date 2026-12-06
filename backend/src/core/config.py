"""Deployment configuration read from the environment. No defaults (AGENTS.md directive 16)."""

import os


class MissingSettingError(RuntimeError):
    """A required environment variable is not set."""


def require_list(name: str) -> list[str]:
    """Return the comma-separated values of a required environment variable."""
    values = [value.strip() for value in os.environ.get(name, "").split(",") if value.strip()]
    if not values:
        raise MissingSettingError(f"Environment variable {name} is required")
    return values


def require(name: str) -> str:
    """Return the value of a required environment variable."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise MissingSettingError(f"Environment variable {name} is required")
    return value
