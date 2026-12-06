"""MCP server definition: tools and plain HTTP routes. Keep business logic out of here."""

from mcp.server import MCPServer
from mcp.server.auth.provider import OAuthAuthorizationServerProvider
from mcp.server.auth.settings import AuthSettings
from starlette.requests import Request
from starlette.responses import JSONResponse


def hello(name: str) -> str:
    """Greet the caller. Used to check that the MCP connection works."""
    return f"Hello, {name}! The logistics MCP server is up."


async def health(request: Request) -> JSONResponse:
    """Liveness probe for Docker."""
    return JSONResponse({"status": "ok"})


def build_server(
    auth: AuthSettings | None = None,
    provider: OAuthAuthorizationServerProvider | None = None,
) -> MCPServer:
    """Create the server. With `auth` and `provider`, /mcp needs an OAuth access token."""
    server = MCPServer(name="logistics", auth=auth, auth_server_provider=provider)
    server.tool()(hello)
    server.custom_route("/health", methods=["GET"])(health)
    return server
