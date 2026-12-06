"""ASGI entry point: `uvicorn --factory main:create_app`."""

from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette

from api.gmail_webhook import register_gmail_webhook
from api.login import register_login_routes
from api.server import build_server
from core.config import require, require_list
from core.database import session_factory
from core.oauth_provider import SqliteOAuthProvider


def create_app() -> Starlette:
    """Build the Streamable HTTP app. The MCP endpoint is served at /mcp."""
    public_url = require("PUBLIC_URL").rstrip("/")
    sessions = session_factory()
    server = build_server(
        auth=AuthSettings(
            issuer_url=public_url,
            resource_server_url=f"{public_url}/mcp",
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=True),
            # Every token comes from this server and there is a single resource.
            validate_token_resource=False,
        ),
        provider=SqliteOAuthProvider(sessions, public_url),
        sessions=sessions,
    )
    register_login_routes(server, sessions)
    register_gmail_webhook(server, require("GMAIL_WEBHOOK_TOKEN"))
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=require_list("MCP_ALLOWED_HOSTS"),
    )
    return server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )
