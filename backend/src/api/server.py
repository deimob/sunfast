"""MCP server definition: tools and plain HTTP routes. Keep business logic out of here."""

from mcp.server import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse

mcp = MCPServer(name="logistics")


@mcp.tool()
def hello(name: str) -> str:
    """Greet the caller. Used to check that the MCP connection works."""
    return f"Hello, {name}! The logistics MCP server is up."


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    """Liveness probe for Docker."""
    return JSONResponse({"status": "ok"})
