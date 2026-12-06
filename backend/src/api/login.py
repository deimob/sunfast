"""The sign-in page the user sees in their browser during the OAuth flow."""

from html import escape
from urllib.parse import parse_qs

from anyio import to_thread
from mcp.server.mcpserver import MCPServer
from sqlalchemy.orm import Session, sessionmaker
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from services import oauth_store
from services.accounts import LoginLocked, verify_login

MAX_FORM_BYTES = 4096
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
    ),
}
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Sign in</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:22rem;margin:4rem auto;padding:0 1rem}}
label,input,button{{display:block;width:100%;box-sizing:border-box;margin-top:.75rem}}
input,button{{padding:.5rem;font-size:1rem}}
.error{{color:#b00020}}
</style></head><body>
<h1>Sign in</h1>
{body}
</body></html>"""
FORM = """<p>{client} is asking to connect to your account.
You will be sent back to <strong>{host}</strong>.</p>
{error}
<form method="post" action="/login">
<input type="hidden" name="request" value="{request}">
<label>Email<input name="email" type="email" autocomplete="username" required></label>
<label>Code<input name="code" type="password" autocomplete="current-password" required></label>
<button type="submit">Continue</button>
</form>"""


def _page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(body=body), status_code=status, headers=HEADERS)


def _expired() -> HTMLResponse:
    return _page("<p>This sign-in link has expired. Go back to the app and try again.</p>", 400)


def _form(request_id: str, pending: tuple, error: str = "", status: int = 200) -> HTMLResponse:
    client, params = pending
    error_html = f'<p class="error" role="alert">{escape(error)}</p>' if error else ""
    return _page(
        FORM.format(
            client=escape(client.client_name or "An app"),
            host=escape(oauth_store.redirect_host(params)),
            error=error_html,
            request=escape(request_id),
        ),
        status,
    )


async def _read_form(request: Request) -> dict[str, str]:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_FORM_BYTES:
            return {}
    fields = parse_qs(body.decode(errors="replace"), max_num_fields=10)
    return {name: values[0] for name, values in fields.items()}


def register_login_routes(server: MCPServer, sessions: sessionmaker[Session]) -> None:
    def pending(request_id: str):
        with sessions() as session:
            return oauth_store.get_auth_request(session, request_id)

    def sign_in(request_id: str, email: str, code: str) -> str | None:
        with sessions() as session:
            user = verify_login(session, email, code)
            return oauth_store.approve_auth_request(session, request_id, user) if user else None

    @server.custom_route("/login", methods=["GET", "POST"])
    async def login(request: Request) -> Response:
        if request.method == "GET":
            request_id = request.query_params.get("request", "")
            found = await to_thread.run_sync(pending, request_id)
            return _form(request_id, found) if found else _expired()

        fields = await _read_form(request)
        request_id = fields.get("request", "")
        found = await to_thread.run_sync(pending, request_id)
        if found is None:
            return _expired()
        try:
            redirect = await to_thread.run_sync(
                sign_in, request_id, fields.get("email", ""), fields.get("code", "")
            )
        except LoginLocked:
            return _form(request_id, found, "Too many attempts. Try again later.", 429)
        if redirect is None:
            return _form(request_id, found, "Wrong email or code.", 401)
        return RedirectResponse(redirect, status_code=303, headers=HEADERS)
