"""The web app: the MCP server, and the daily backup."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.routing import Mount

from expense_mcp.backups import back_up_daily
from expense_mcp.config import Settings
from expense_mcp.tools import build_server


def build_app(settings: Settings) -> Starlette:
    """Build the web app.

    Parameters
    ----------
    settings : Settings
        Gives the people, the database and the backup folder.

    Returns
    -------
    Starlette
        App with the server under ``/mcp``.
    """
    # Compose does not publish the port, so any host name is fine.
    server = build_server(settings).streamable_http_app(host="0.0.0.0")

    @asynccontextmanager
    async def run(_: Starlette) -> AsyncGenerator[None]:
        async with server.router.lifespan_context(server):
            backups = asyncio.create_task(back_up_daily(settings))
            yield
            backups.cancel()

    return Starlette(routes=[Mount("/", server)], lifespan=run)
