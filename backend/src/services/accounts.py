"""Accounts, access codes and sign-in checks."""

import secrets
from functools import cache

import bcrypt
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from core.clock import utcnow
from core.config import MissingSettingError
from core.models import Company, LoginFailure, OAuthToken, SecuritySetting, User

ROLES = ("client", "team")
MIN_CODE_LENGTH = 10
MAX_CODE_LENGTH = 72  # bcrypt ignores everything after 72 bytes
MAX_COMPANY_NAME_LENGTH = 200  # the width of companies.name


class AccountError(ValueError):
    """An account operation cannot be done; the message is safe to show."""


class LoginLocked(Exception):
    """Too many failed sign-ins for this email."""


def get_settings(session: Session) -> SecuritySetting:
    settings = session.get(SecuritySetting, 1)
    if settings is None:
        raise MissingSettingError("The security_settings row is missing; run the migrations")
    return settings


def _hash_code(code: str) -> str:
    return bcrypt.hashpw(code.encode(), bcrypt.gensalt()).decode()


@cache
def _dummy_hash() -> str:
    return _hash_code("not-a-real-code")


def _normalise_email(email: str) -> str:
    return email.strip().lower()


def _get(session: Session, email: str) -> User:
    user = session.scalar(select(User).where(User.email == _normalise_email(email)))
    if user is None:
        raise AccountError("No user has that email")
    return user


def _checked_code(code: str | None) -> str:
    code = secrets.token_urlsafe(12) if code is None else code.strip()
    if not MIN_CODE_LENGTH <= len(code.encode()) <= MAX_CODE_LENGTH:
        raise AccountError(f"The code must be {MIN_CODE_LENGTH} to {MAX_CODE_LENGTH} characters")
    return code


def add_company(session: Session, name: str) -> None:
    """Add a client company so users can be created for it."""
    name = " ".join(name.split())
    if not name:
        raise AccountError("A company name is required")
    if len(name) > MAX_COMPANY_NAME_LENGTH:
        raise AccountError(f"The name must be at most {MAX_COMPANY_NAME_LENGTH} characters")
    if session.scalar(select(Company.id).where(Company.name == name)) is not None:
        raise AccountError(f"A company named {name!r} already exists")
    session.add(Company(name=name))
    session.commit()


def create_user(
    session: Session,
    email: str,
    name: str,
    role: str,
    company: str | None = None,
    code: str | None = None,
) -> str:
    """Create a user and return their access code (generated when not given).

    A client needs the name of an existing company; a team member has none.
    """
    email = _normalise_email(email)
    name = name.strip()
    if "@" not in email or not name:
        raise AccountError("A valid email and a name are required")
    if role not in ROLES:
        raise AccountError(f"The role must be one of: {', '.join(ROLES)}")
    if (role == "client") != bool(company):
        raise AccountError("A client needs a company; a team member has none")
    company_id = None
    if company:
        company_id = session.scalar(select(Company.id).where(Company.name == company))
        if company_id is None:
            raise AccountError(f"No company is named {company!r}")
    if session.scalar(select(User.id).where(User.email == email)) is not None:
        raise AccountError("A user with that email already exists")
    code = _checked_code(code)
    session.add(
        User(email=email, name=name, role=role, company_id=company_id, code_hash=_hash_code(code))
    )
    session.commit()
    return code


def reset_code(session: Session, email: str, code: str | None = None) -> str:
    """Replace the user's code and end all their sessions."""
    user = _get(session, email)
    code = _checked_code(code)
    user.code_hash = _hash_code(code)
    session.execute(delete(OAuthToken).where(OAuthToken.user_id == user.id))
    session.commit()
    return code


def set_active(session: Session, email: str, active: bool) -> None:
    """Allow or block a user. Blocking ends all their sessions."""
    user = _get(session, email)
    user.is_active = active
    if not active:
        session.execute(delete(OAuthToken).where(OAuthToken.user_id == user.id))
    session.commit()


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.email)))


def verify_login(session: Session, email: str, code: str) -> User | None:
    """Return the user when email and code match; None when they do not.

    Raises LoginLocked after too many failures, even if this attempt is correct.
    """
    settings = get_settings(session)
    email = _normalise_email(email)[:254]
    now = utcnow()
    record = session.get(LoginFailure, email)
    if record is not None and (now - record.window_start).total_seconds() >= (
        settings.login_lockout_seconds
    ):
        session.delete(record)
        record = None
    if record is not None and record.failures >= settings.login_max_failures:
        raise LoginLocked

    user = session.scalar(select(User).where(User.email == email))
    # Always run one bcrypt check so timing does not reveal which emails exist.
    matches = bcrypt.checkpw(
        code.encode()[:MAX_CODE_LENGTH], (user.code_hash if user else _dummy_hash()).encode()
    )
    if user is not None and user.is_active and matches:
        if record is not None:
            session.delete(record)
        session.commit()
        return user

    if record is None:
        session.add(LoginFailure(email=email, failures=1, window_start=now))
    else:
        record.failures += 1
    session.commit()
    return None
