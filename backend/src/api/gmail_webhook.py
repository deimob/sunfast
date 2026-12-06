"""Webhook that Google Pub/Sub calls when a watched Gmail mailbox changes."""

from mcp.server.mcpserver import MCPServer
from starlette.requests import Request
from starlette.responses import Response

from services.gmail_push import InvalidNotification, parse_notification, token_matches

PATH = "/api/webhooks/gmail"
MAX_BODY_BYTES = 16384


async def _read_body(request: Request) -> bytes | None:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            return None
    return body


def register_gmail_webhook(server: MCPServer, token: str) -> None:
    """Accept notifications that carry `?token=<token>`; everything else is refused."""

    @server.custom_route(PATH, methods=["POST"])
    async def gmail_webhook(request: Request) -> Response:
        if not token_matches(request.query_params.get("token", ""), token):
            return Response(status_code=401)
        body = await _read_body(request)
        if body is None:
            return Response(status_code=413)
        try:
            parse_notification(body)
        except InvalidNotification:
            return Response(status_code=400)
        # 204 tells Pub/Sub to stop retrying. Nothing is fetched from Gmail here.
        return Response(status_code=204)
