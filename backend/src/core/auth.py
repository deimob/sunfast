"""API key authentication for every HTTP request, as ASGI middleware."""

from anyio import to_thread
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from services.accounts import find_active_user_id

PUBLIC_PATHS = frozenset({"/health"})


class ApiKeyMiddleware:
    """Reject requests without a valid `Authorization: Bearer <key>` header.

    On success the caller's id is stored in `scope["user_id"]`.
    """

    def __init__(self, app: ASGIApp, sessions: sessionmaker[Session]) -> None:
        self.app = app
        self.sessions = sessions

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan" or (
            scope["type"] == "http" and scope["path"] in PUBLIC_PATHS
        ):
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return

        user_id = await to_thread.run_sync(self._user_id, Headers(scope=scope))
        if user_id is None:
            response = JSONResponse(
                {"code": "invalid_api_key", "message": "A valid API key is required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        await self.app({**scope, "user_id": user_id}, receive, send)

    def _user_id(self, headers: Headers) -> int | None:
        scheme, _, key = headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not key.strip():
            return None
        with self.sessions() as session:
            return find_active_user_id(session, key.strip())
