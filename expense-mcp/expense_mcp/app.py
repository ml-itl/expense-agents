"""The web app: one MCP server per chat, and the daily backup."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager

from starlette.applications import Starlette
from starlette.routing import Mount

from expense_mcp.backups import back_up_daily
from expense_mcp.config import Settings
from expense_mcp.tools import CHATS, build_server


def build_app(settings: Settings) -> Starlette:
    """Build the web app, which has one MCP server per chat.

    The address decides the chat, and only the settings of an agent have the address. So the model
    cannot reach the tools of another chat.

    Parameters
    ----------
    settings : Settings
        Gives the people, the database and the backup folder.

    Returns
    -------
    Starlette
        App with a server under ``/<chat>/mcp`` for each chat.
    """
    # Compose does not publish the port, so any host name is fine.
    apps = {
        chat: build_server(settings, chat).streamable_http_app(host="0.0.0.0") for chat in CHATS
    }

    @asynccontextmanager
    async def run(_: Starlette) -> AsyncGenerator[None]:
        async with AsyncExitStack() as stack:
            for app in apps.values():
                await stack.enter_async_context(app.router.lifespan_context(app))
            backups = asyncio.create_task(back_up_daily(settings))
            yield
            backups.cancel()

    return Starlette(routes=[Mount(f"/{chat}", app) for chat, app in apps.items()], lifespan=run)
