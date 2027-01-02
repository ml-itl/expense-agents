"""A chat that stands in for Hermes, and the calls it makes."""

import asyncio
from typing import Literal

from mcp import Client
from mcp_types import ElicitResult

from expense_mcp.config import Settings
from expense_mcp.tools import build_server

PROTOCOLS = ["auto", "legacy"]  # the newest one and the one before ask in different ways

PERSONAL = {
    "kind": "personal",
    "amount": 16.98,
    "subcategory": "Hobby",
    "payer": "Anna",
    "occurred_on": "2027-01-01",
    "description": "Libreria",
}
GROCERIES = {
    "kind": "shared",
    "amount": 42.5,
    "subcategory": "Supermercato",
    "payer": "Anna",
    "occurred_on": "2027-01-01",
    "description": "Eurospin",
}
PAYBACK = {"payer": "Bruno", "amount": 1100, "occurred_on": "2027-01-02"}


type Tap = Literal["accept", "decline", "cancel"]


class Chat:
    """A chat that calls tools as Hermes does, and taps every card in the same way."""

    def __init__(self, env, tap: Tap = "accept", protocol="auto", url=None):
        settings = Settings.from_env(env)
        self.server = f"{url}/mcp" if url else build_server(settings)
        self.tap = tap
        self.protocol = protocol
        self.cards = []
        self.before_tap = lambda: None

    async def _answer(self, _, params):
        self.cards.append(params.message)
        self.before_tap()
        return ElicitResult(action=self.tap, content={} if self.tap == "accept" else None)

    def _run(self, action, **options):
        async def connect():
            async with Client(self.server, mode=self.protocol, **options) as client:
                return await action(client)

        return asyncio.run(connect())

    def call(self, tool, **args):
        """Return the text the model reads."""
        result = self._run(
            lambda client: client.call_tool(tool, args), elicitation_callback=self._answer
        )
        return result.content[0].text

    def list_tools(self):
        return {tool.name: tool for tool in self._run(lambda client: client.list_tools()).tools}
