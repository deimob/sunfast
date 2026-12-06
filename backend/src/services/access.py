"""Who is asking, and what they may see."""

import unicodedata
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import User


class AccessError(ValueError):
    """A request cannot be answered; the message is safe to show to the user."""


@dataclass(frozen=True)
class Viewer:
    """The signed-in user. Clients see only their company; the team sees everything."""

    user_id: int
    role: str
    company_id: int | None

    @property
    def is_team(self) -> bool:
        return self.role == "team"


def viewer_for(session: Session, user_id: int) -> Viewer | None:
    """The viewer for an active user, or None if the user is missing or blocked."""
    row = session.execute(
        select(User.role, User.company_id).where(User.id == user_id, User.is_active)
    ).first()
    return Viewer(user_id, row.role, row.company_id) if row else None


def plain(text: str) -> str:
    """Lowercase and strip accents, so 'Tránsito' matches 'transito'."""
    decomposed = unicodedata.normalize("NFKD", text.strip().casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))
