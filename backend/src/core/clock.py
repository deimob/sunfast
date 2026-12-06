"""The only source of "now" (AGENTS.md directive 17)."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    """Current time as naive UTC, the way the database stores it."""
    return datetime.now(UTC).replace(tzinfo=None)
