"""The MCP SDK's OAuth provider interface, backed by the database."""

from collections.abc import Callable
from functools import partial
from typing import Any

from anyio import to_thread
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from sqlalchemy.orm import Session, sessionmaker

from services import oauth_store


class SqliteOAuthProvider:
    """Registers clients, sends users to /login, and issues and checks tokens."""

    def __init__(self, sessions: sessionmaker[Session], public_url: str) -> None:
        self.sessions = sessions
        self.login_url = f"{public_url}/login"

    async def _run(self, function: Callable[..., Any], *args: Any) -> Any:
        def call() -> Any:
            with self.sessions() as session:
                return function(session, *args)

        return await to_thread.run_sync(partial(call))

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return await self._run(oauth_store.get_client, client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        await self._run(oauth_store.save_client, client_info)

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        request_id = await self._run(oauth_store.create_auth_request, client.client_id, params)
        return f"{self.login_url}?request={request_id}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        return await self._run(oauth_store.load_code, client.client_id, authorization_code)

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        return await self._run(oauth_store.exchange_code, authorization_code)

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        return await self._run(oauth_store.load_refresh_token, client.client_id, refresh_token)

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        return await self._run(oauth_store.exchange_refresh_token, refresh_token, scopes)

    async def load_access_token(self, token: str) -> AccessToken | None:
        return await self._run(oauth_store.load_access_token, token)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        await self._run(oauth_store.revoke_token, token.token)
