"""Database tables."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from core.clock import utcnow


class Base(DeclarativeBase):
    pass


class Company(Base):
    """A client company. Its users see only its own trips."""

    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)


class User(Base):
    """A person who may sign in. Only the hash of their access code is stored.

    A client belongs to one company; a team member belongs to none and sees every company.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            (
                "(role = 'client' AND company_id IS NOT NULL)"
                " OR (role = 'team' AND company_id IS NULL)"
            ),
            name="ck_users_role_company",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    code_hash: Mapped[str] = mapped_column(String(100), deferred=True)
    role: Mapped[str] = mapped_column(String(10))
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class SecuritySetting(Base):
    """The one row of sign-in limits. Changed only by a migration."""

    __tablename__ = "security_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    access_token_seconds: Mapped[int]
    refresh_token_seconds: Mapped[int]
    auth_code_seconds: Mapped[int]
    auth_request_seconds: Mapped[int]
    login_max_failures: Mapped[int]
    login_lockout_seconds: Mapped[int]


class LoginFailure(Base):
    """Failed sign-ins for one email inside the current window."""

    __tablename__ = "login_failures"

    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    failures: Mapped[int]
    window_start: Mapped[datetime]


class OAuthClient(Base):
    """An app that registered itself (dynamic client registration)."""

    __tablename__ = "oauth_clients"

    client_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    info: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AuthRequest(Base):
    """A client waiting for its user to sign in. The id is the secret in the login link."""

    __tablename__ = "auth_requests"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("oauth_clients.client_id"))
    params: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime]


class AuthCode(Base):
    """A one-time code the client swaps for tokens."""

    __tablename__ = "auth_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("oauth_clients.client_id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    params: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime]


class OAuthToken(Base):
    """An access or refresh token. An access/refresh pair shares `pair_id`."""

    __tablename__ = "oauth_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    pair_id: Mapped[str] = mapped_column(String(32), index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("oauth_clients.client_id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    scopes: Mapped[str] = mapped_column(String(500))
    resource: Mapped[str | None] = mapped_column(String(500))
    expires_at: Mapped[datetime]
