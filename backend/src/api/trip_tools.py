"""Tools that let Claude read trips and quotes for the signed-in user. All read-only."""

from collections.abc import Callable
from typing import Any

from anyio import to_thread
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from sqlalchemy.orm import Session, sessionmaker

from core.clock import utcnow
from core.config import MissingSettingError
from services import quotes, transport_requests, trips
from services.access import AccessError, viewer_for

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
CREATES_RECORD = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


def register_trip_tools(server: MCPServer, sessions: sessionmaker[Session]) -> None:
    async def run(function: Callable[..., dict[str, Any]], *args: Any) -> dict[str, Any]:
        """Run a read as the signed-in user, turning known problems into clean tool errors."""
        token = get_access_token()
        if token is None or token.subject is None:
            raise ToolError("You are not signed in.")
        user_id = int(token.subject)

        def work() -> dict[str, Any]:
            with sessions() as session:
                viewer = viewer_for(session, user_id)
                if viewer is None:
                    raise AccessError("Your account is not active.")
                return function(session, viewer, *args)

        try:
            return await to_thread.run_sync(work)
        except AccessError as error:
            raise ToolError(str(error)) from None
        except MissingSettingError:
            raise ToolError("Pricing is not set up yet. Contact the administrator.") from None

    @server.tool(annotations=READ_ONLY)
    async def list_trips(status: str | None = None, company: str | None = None) -> dict[str, Any]:
        """List trips, newest first, with status, route, dates and price.

        Optional `status` filters by trip status. `company` is for team members only; clients
        always see just their own company. Show the result to the user as a table.
        """
        return await run(trips.list_trips, status, company)

    @server.tool(annotations=READ_ONLY)
    async def get_trip(folio: str) -> dict[str, Any]:
        """Get one trip by folio: status, route, unit, driver, tracking link and its documents.

        Documents come with links the user can open. Do not invent links or folios.
        """
        return await run(trips.get_trip, folio)

    @server.tool(annotations=READ_ONLY)
    async def get_quote(origin: str, destination: str, equipment: str) -> dict[str, Any]:
        """Get the current price to move a load between two places with a type of equipment.

        Names may be partial. If the answer says no price is available, tell the user to
        ask the team; never estimate a price yourself.
        """
        today = utcnow().date()
        return await run(
            lambda session, viewer: quotes.get_quote(
                session, viewer, origin, destination, equipment, today
            )
        )

    @server.tool(annotations=CREATES_RECORD)
    async def request_transport(
        origin: str,
        destination: str,
        equipment: str,
        product: str,
        load_date: str,
        company: str | None = None,
    ) -> dict[str, Any]:
        """Request a trip. It is registered immediately, at today's current price for the route.

        Only call this when the user has clearly asked to place the request, and ask for any
        detail they have not given (route, equipment, product, load date as YYYY-MM-DD); never
        guess one. `company` is for team members only. Repeating the same request does not
        create a second trip.

        Always confirm to the user, in the same reply, with the folio, status, route, equipment,
        product, load date and price exactly as returned. If `created` is false, say the request
        already existed. Say only what the result states: no notice, email or message is sent to
        the team or to the user, so never claim one was, and never invent a reference.
        """
        today = utcnow().date()
        return await run(
            lambda session, viewer: transport_requests.request_transport(
                session, viewer, origin, destination, equipment, product, load_date, company, today
            )
        )
