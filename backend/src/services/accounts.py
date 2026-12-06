"""Client accounts and their API keys."""

import hashlib
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import User

KEY_PREFIX = "sfk_"


class AccountError(ValueError):
    """An account operation cannot be done; the message is safe to show."""


def _hash_key(key: str) -> str:
    # A plain hash is enough: keys are 256 random bits, not human passwords.
    return hashlib.sha256(key.encode()).hexdigest()


def _new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def _normalise_email(email: str) -> str:
    return email.strip().lower()


def _get(session: Session, email: str) -> User:
    user = session.scalar(select(User).where(User.email == _normalise_email(email)))
    if user is None:
        raise AccountError("No user has that email")
    return user


def create_user(session: Session, email: str, name: str) -> str:
    """Create a user and return the API key. The key cannot be read again."""
    email = _normalise_email(email)
    name = name.strip()
    if "@" not in email or not name:
        raise AccountError("A valid email and a name are required")
    if session.scalar(select(User.id).where(User.email == email)) is not None:
        raise AccountError("A user with that email already exists")
    key = _new_key()
    session.add(User(email=email, name=name, api_key_hash=_hash_key(key)))
    session.commit()
    return key


def rotate_key(session: Session, email: str) -> str:
    """Replace the user's key; the old one stops working at once."""
    user = _get(session, email)
    key = _new_key()
    user.api_key_hash = _hash_key(key)
    session.commit()
    return key


def set_active(session: Session, email: str, active: bool) -> None:
    """Allow or block a user without deleting the record."""
    _get(session, email).is_active = active
    session.commit()


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.email)))


def find_active_user_id(session: Session, key: str) -> int | None:
    """Return the id of the active user who owns this key, or None."""
    return session.scalar(
        select(User.id).where(User.api_key_hash == _hash_key(key), User.is_active)
    )
