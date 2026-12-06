"""ASGI entry point: `uvicorn --factory main:create_app`."""

from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette

from api.server import mcp
from core.auth import ApiKeyMiddleware
from core.config import require_list
from core.database import session_factory


def create_app() -> Starlette:
    """Build the Streamable HTTP app. The MCP endpoint is served at /mcp."""
    sessions = session_factory()
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=require_list("MCP_ALLOWED_HOSTS"),
    )
    app = mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )
    app.add_middleware(ApiKeyMiddleware, sessions=sessions)
    return app
