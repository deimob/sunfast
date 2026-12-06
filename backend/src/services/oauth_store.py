"""OAuth state in the database: clients, pending sign-ins, codes and tokens.

All functions are synchronous and take a Session; the async provider calls them in a thread.
Codes and tokens are stored only as hashes.
"""

import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlparse

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from core.clock import utcnow
from core.models import AuthCode, AuthRequest, OAuthClient, User
from core.models import OAuthToken as TokenRow
from services.accounts import get_settings


def _hash(secret: str) -> str:
    # Plain hash is enough: these are 256 random bits.
    return hashlib.sha256(secret.encode()).hexdigest()


def _purge_expired(session: Session) -> None:
    now = utcnow()
    for table in (AuthRequest, AuthCode, TokenRow):
        session.execute(delete(table).where(table.expires_at < now))


def save_client(session: Session, client: OAuthClientInformationFull) -> None:
    session.add(OAuthClient(client_id=client.client_id, info=client.model_dump_json()))
    session.commit()


def get_client(session: Session, client_id: str) -> OAuthClientInformationFull | None:
    row = session.get(OAuthClient, client_id)
    return OAuthClientInformationFull.model_validate_json(row.info) if row else None


def create_auth_request(session: Session, client_id: str, params: AuthorizationParams) -> str:
    """Remember an authorization request; returns the id that goes in the login link."""
    _purge_expired(session)
    request_id = secrets.token_urlsafe(32)
    lifetime = get_settings(session).auth_request_seconds
    session.add(
        AuthRequest(
            id=request_id,
            client_id=client_id,
            params=params.model_dump_json(),
            expires_at=utcnow() + timedelta(seconds=lifetime),
        )
    )
    session.commit()
    return request_id


def get_auth_request(
    session: Session, request_id: str
) -> tuple[OAuthClientInformationFull, AuthorizationParams] | None:
    row = session.get(AuthRequest, request_id)
    if row is None or row.expires_at < utcnow():
        return None
    client = get_client(session, row.client_id)
    if client is None:
        return None
    return client, AuthorizationParams.model_validate_json(row.params)


def approve_auth_request(session: Session, request_id: str, user: User) -> str | None:
    """The user signed in: issue a one-time code and return the URL back to the client."""
    row = session.get(AuthRequest, request_id)
    if row is None or row.expires_at < utcnow():
        return None
    params = AuthorizationParams.model_validate_json(row.params)
    code = secrets.token_urlsafe(32)
    lifetime = get_settings(session).auth_code_seconds
    session.add(
        AuthCode(
            code_hash=_hash(code),
            client_id=row.client_id,
            user_id=user.id,
            params=row.params,
            expires_at=utcnow() + timedelta(seconds=lifetime),
        )
    )
    session.delete(row)
    session.commit()
    return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)


def load_code(session: Session, client_id: str, code: str) -> AuthorizationCode | None:
    row = session.get(AuthCode, _hash(code))
    if row is None or row.client_id != client_id or row.expires_at < utcnow():
        return None
    params = AuthorizationParams.model_validate_json(row.params)
    return AuthorizationCode(
        code=code,
        scopes=params.scopes or [],
        expires_at=row.expires_at.timestamp(),
        client_id=row.client_id,
        code_challenge=params.code_challenge,
        redirect_uri=params.redirect_uri,
        redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
        resource=params.resource,
        subject=str(row.user_id),
    )


def _issue_pair(
    session: Session, client_id: str, user_id: int, scopes: list[str], resource: str | None
) -> OAuthToken:
    settings = get_settings(session)
    now = utcnow()
    pair_id = secrets.token_hex(16)
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    for kind, token, seconds in (
        ("access", access, settings.access_token_seconds),
        ("refresh", refresh, settings.refresh_token_seconds),
    ):
        session.add(
            TokenRow(
                token_hash=_hash(token),
                kind=kind,
                pair_id=pair_id,
                client_id=client_id,
                user_id=user_id,
                scopes=" ".join(scopes),
                resource=resource,
                expires_at=now + timedelta(seconds=seconds),
            )
        )
    session.commit()
    return OAuthToken(
        access_token=access,
        expires_in=settings.access_token_seconds,
        scope=" ".join(scopes) or None,
        refresh_token=refresh,
    )


def exchange_code(session: Session, code: AuthorizationCode) -> OAuthToken:
    """Spend the one-time code and issue tokens."""
    session.execute(delete(AuthCode).where(AuthCode.code_hash == _hash(code.code)))
    return _issue_pair(session, code.client_id, int(code.subject or 0), code.scopes, code.resource)


def _load_token(session: Session, kind: str, token: str) -> TokenRow | None:
    row = session.get(TokenRow, _hash(token))
    if row is None or row.kind != kind or row.expires_at < utcnow():
        return None
    active = session.scalar(select(User.is_active).where(User.id == row.user_id))
    return row if active else None


def load_refresh_token(session: Session, client_id: str, token: str) -> RefreshToken | None:
    row = _load_token(session, "refresh", token)
    if row is None or row.client_id != client_id:
        return None
    return RefreshToken(
        token=token,
        client_id=row.client_id,
        scopes=row.scopes.split(),
        expires_at=int(row.expires_at.timestamp()),
        resource=row.resource,
        subject=str(row.user_id),
    )


def exchange_refresh_token(
    session: Session, refresh: RefreshToken, scopes: list[str]
) -> OAuthToken:
    """Rotate: the old pair stops working and a new one is issued."""
    row = session.get(TokenRow, _hash(refresh.token))
    session.execute(delete(TokenRow).where(TokenRow.pair_id == row.pair_id))
    return _issue_pair(
        session, refresh.client_id, int(refresh.subject or 0), scopes or refresh.scopes,
        refresh.resource,
    )


def load_access_token(session: Session, token: str) -> AccessToken | None:
    row = _load_token(session, "access", token)
    if row is None:
        return None
    return AccessToken(
        token=token,
        client_id=row.client_id,
        scopes=row.scopes.split(),
        expires_at=int(row.expires_at.timestamp()),
        resource=row.resource,
        subject=str(row.user_id),
    )


def revoke_token(session: Session, token: str) -> None:
    """Revoke the access/refresh pair this token belongs to."""
    row = session.get(TokenRow, _hash(token))
    if row is not None:
        session.execute(delete(TokenRow).where(TokenRow.pair_id == row.pair_id))
        session.commit()


def redirect_host(params: AuthorizationParams) -> str:
    """Where the browser will be sent after sign-in, shown to the person signing in."""
    return urlparse(str(params.redirect_uri)).netloc
