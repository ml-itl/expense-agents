"""MCP server with the expense tools of each chat. Nothing is saved until a person approves it."""

import asyncio
import logging
import os
import sqlite3
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager, closing
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from time import monotonic
from typing import Annotated, Any, Self

import uvicorn
from mcp.server.mcpserver import (
    AcceptedElicitation,
    Elicit,
    ElicitationResult,
    MCPServer,
    Resolve,
)
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field, StringConstraints
from starlette.applications import Starlette
from starlette.routing import Mount

logger = logging.getLogger(__name__)

SHARED = "shared"
# The database stores who paid as a role. Names live only in the settings.
REFERENCE = "reference"
OTHER = "other"
# The group, and the private chat of each person. Each one has its own address.
CHATS = (SHARED, REFERENCE, OTHER)

CURRENCY = "EUR"
CENT = Decimal("0.01")
MAX_AMOUNT = 10**8  # what the amount column can hold
QUERY_ROWS = 100
QUERY_SECONDS = 5
BACKUP_CHECK_SECONDS = 3600

# Positive when the other person owes the reference person.
BALANCE = """
SELECT (SELECT TOTAL(CASE person WHEN 'reference' THEN share_other ELSE -share_reference END)
        FROM expenses)
     + (SELECT TOTAL(CASE person WHEN 'reference' THEN amount ELSE -amount END) FROM settlements)
"""
ADD_EXPENSE = """
INSERT INTO expenses (person, amount, occurred_on, subcategory_id, share_factor, description)
VALUES (?, ?, ?, ?, ?, ?)
"""
ADD_SETTLEMENT = "INSERT INTO settlements (person, amount, occurred_on) VALUES (?, ?, ?)"

Amount = Annotated[
    float, Field(ge=0.01, lt=MAX_AMOUNT, allow_inf_nan=False, description="Total, as a number")
]
Day = Annotated[date, Field(description="YYYY-MM-DD")]
Description = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    Field(description="Shop, or else what was paid for, in the words of the message"),
]


class Approval(BaseModel):
    """An empty form, which Hermes shows as a card with two buttons: allow once and deny."""


@dataclass(frozen=True)
class Proposal:
    """A write that waits for a person: what the card says, and what is saved."""

    card: str
    sql: str
    values: tuple[Any, ...]


@dataclass(frozen=True)
class Settings:
    """Who the two people are, and where the expenses are.

    Parameters
    ----------
    database : Path
        The expenses database, which must exist.
    backups : Path
        The folder that gets a copy of the database every day.
    reference : str
        Name of the person whose part the share factors give.
    other : str
        Name of the person who owes the rest.
    """

    database: Path
    backups: Path
    reference: str
    other: str

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        """Read the settings, or stop with a message naming the problem.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables. Blank ones count as missing.

        Returns
        -------
        Settings
            The checked settings.

        Raises
        ------
        SystemExit
            If a variable is missing or wrong.
        """
        names = ("EXPENSES_DB", "BACKUP_DIR", "REFERENCE_PERSON_NAME", "OTHER_PERSON_NAME")
        values = [env.get(name, "").strip() for name in names]
        if missing := [name for name, value in zip(names, values, strict=True) if not value]:
            raise SystemExit(f"Missing settings: {', '.join(missing)}")
        database, backups, reference, other = values
        if reference == other:
            raise SystemExit("The two people must have different names")
        if not Path(database).is_file():
            raise SystemExit(f"There is no database at {database}")
        if not Path(backups).is_dir():
            raise SystemExit(f"There is no folder for the backups at {backups}")
        return cls(Path(database), Path(backups), reference, other)

    def connect(self, mode: str = "ro") -> sqlite3.Connection:
        """Open the database, read-only unless the mode is ``rw``. It is never created."""
        connection = sqlite3.connect(f"{self.database.absolute().as_uri()}?mode={mode}", uri=True)
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def read(self, sql: str, *values: Any) -> list[tuple[Any, ...]]:
        """Return the rows of a query written by us."""
        with closing(self.connect()) as connection:
            return connection.execute(sql, values).fetchall()


def to_money(amount: float | Decimal) -> Decimal:
    """Round an amount half-up to the cent, as the database does."""
    return Decimal(str(amount)).quantize(CENT, ROUND_HALF_UP)


def format_number(amount: Decimal) -> str:
    """Write an amount the Italian way."""
    return f"{amount:,.2f}".translate(str.maketrans(",.", ".,"))


def run_query(settings: Settings, sql: str) -> str:
    """Run one SELECT written by the model.

    The connection is read-only and cannot open other files, so a bad query changes nothing.

    Parameters
    ----------
    settings : Settings
        Gives the database.
    sql : str
        The query.

    Returns
    -------
    str
        A header and one line per row.

    Raises
    ------
    ToolError
        If SQLite refuses the query, or it takes too long.
    """
    deadline = monotonic() + QUERY_SECONDS
    with closing(settings.connect()) as connection:
        connection.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        connection.set_progress_handler(lambda: monotonic() > deadline, 10_000)
        try:
            cursor = connection.execute(sql)
            rows = cursor.fetchmany(QUERY_ROWS + 1)
        except sqlite3.Error as error:
            raise ToolError(str(error)) from error
    if not rows:
        return "No rows."
    lines = [" | ".join(column[0] for column in cursor.description)]
    lines += [" | ".join(map(str, row)) for row in rows[:QUERY_ROWS]]
    if len(rows) > QUERY_ROWS:
        lines.append(f"(only the first {QUERY_ROWS} rows)")
    return "\n".join(lines)


def describe_queries(settings: Settings) -> str:
    """Tell the model what it can read, with the tables as they are in the database."""
    tables = "\n".join(
        sql for (sql,) in settings.read("SELECT sql FROM sqlite_master WHERE type = 'table'")
    )
    return f"""Read the expenses with one SQLite SELECT statement, to answer questions about spending.

- person is who paid: 'reference' is {settings.reference}, 'other' is {settings.other}.
- share_reference is the part of {settings.reference}, share_other the part of {settings.other}.
- An expense is personal when the person who paid bears all of it:
  (person = 'reference' AND share_factor = 1) OR (person = 'other' AND share_factor = 0).
  Every other expense is shared.
- Join subcategories and categories to get their names. Use ROUND(SUM(amount), 2).

{tables}"""


def ask_about(propose: Callable[..., Proposal]) -> Resolve:
    """Ask a person about a proposal. The library discards the answer if the card changes."""

    def ask(proposal: Annotated[Proposal, Resolve(propose)]) -> Elicit[Approval]:
        return Elicit(proposal.card, Approval)

    return Resolve(ask)


def build_server(settings: Settings, chat: str) -> MCPServer:
    """Build the server with the tools of one chat.

    Each write tool has a function that checks the arguments and prepares a proposal. The library
    runs it first, then asks the person, and only then runs the tool, which saves that proposal.

    Parameters
    ----------
    settings : Settings
        Gives the people and the database.
    chat : str
        ``shared`` for the group, or the role of the person who owns the private chat.

    Returns
    -------
    MCPServer
        The server, ready to run.
    """
    server = MCPServer("expenses")
    roles = {settings.reference: REFERENCE, settings.other: OTHER}
    names = [name for (name,) in settings.read("SELECT name FROM subcategories ORDER BY name")]
    # The lists guide the model. The functions below check the values, and explain what is wrong.
    Subcategory = Annotated[str, Field(json_schema_extra={"enum": names})]
    Person = Annotated[str, Field(json_schema_extra={"enum": list(roles)})]

    def get_role(name: str) -> str:
        if name not in roles:
            raise ToolError(f"Unknown payer. Use one of: {', '.join(roles)}")
        return roles[name]

    def get_subcategory(name: str) -> tuple[int, str, Decimal]:
        """Return the id, the label for the card and the share factor."""
        rows = settings.read(
            "SELECT s.id, s.emoji, c.share_factor FROM subcategories s "
            "JOIN categories c ON c.id = s.category_id WHERE s.name = ?",
            name,
        )
        if not rows:
            raise ToolError(f"Unknown subcategory. Use one of: {'; '.join(names)}")
        [(row_id, emoji, factor)] = rows
        return row_id, f"{emoji} {name}".strip(), Decimal(str(factor))

    def save(proposal: Proposal, answer: ElicitationResult[Approval]) -> str:
        if not isinstance(answer, AcceptedElicitation):
            return "Not approved. Nothing was saved."
        with closing(settings.connect("rw")) as connection, connection:
            connection.execute(proposal.sql, proposal.values)
        return "Saved."

    def propose_personal_expense(
        amount: float, subcategory: str, occurred_on: date, description: str
    ) -> Proposal:
        money = to_money(amount)
        row_id, label, _ = get_subcategory(subcategory)
        text = " ".join(description.split())
        factor = 1 if chat == REFERENCE else 0  # the payer bears all of it
        return Proposal(
            f"🔒 PERSONALE\n{label} · {text}\n"
            f"{format_number(money)} {CURRENCY} · {occurred_on:%d/%m/%Y}",
            ADD_EXPENSE,
            (chat, float(money), occurred_on.isoformat(), row_id, factor, text),
        )

    def propose_shared_expense(
        amount: float, subcategory: str, payer: str, occurred_on: date, description: str
    ) -> Proposal:
        money = to_money(amount)
        role = get_role(payer)
        row_id, label, factor = get_subcategory(subcategory)
        text = " ".join(description.split())
        share = to_money(money * factor)
        return Proposal(
            f"👥 CONDIVISA\n{label} · {text}\n"
            f"{format_number(money)} {CURRENCY} · {occurred_on:%d/%m/%Y} · pagato da {payer}\n"
            f"{settings.reference} {format_number(share)} / "
            f"{settings.other} {format_number(money - share)}",
            ADD_EXPENSE,
            (role, float(money), occurred_on.isoformat(), row_id, float(factor), text),
        )

    def propose_settlement(payer: str, amount: float, occurred_on: date) -> Proposal:
        money = to_money(amount)
        role = get_role(payer)
        payee = settings.other if role == REFERENCE else settings.reference
        return Proposal(
            f"🤝 RIMBORSO\n{payer} → {payee}\n"
            f"{format_number(money)} {CURRENCY} · {occurred_on:%d/%m/%Y}",
            ADD_SETTLEMENT,
            (role, float(money), occurred_on.isoformat()),
        )

    def add_personal_expense(
        amount: Amount,
        subcategory: Subcategory,
        occurred_on: Day,
        description: Description,
        proposal: Annotated[Proposal, Resolve(propose_personal_expense)],
        answer: Annotated[ElicitationResult[Approval], ask_about(propose_personal_expense)],
    ) -> str:
        """Propose a personal expense of the person in this chat. They approve it on a card."""
        return save(proposal, answer)

    def add_shared_expense(
        amount: Amount,
        subcategory: Subcategory,
        payer: Person,
        occurred_on: Day,
        description: Description,
        proposal: Annotated[Proposal, Resolve(propose_shared_expense)],
        answer: Annotated[ElicitationResult[Approval], ask_about(propose_shared_expense)],
    ) -> str:
        """Propose a shared expense. A person approves it on a card before it is saved."""
        return save(proposal, answer)

    def add_settlement(
        payer: Person,
        amount: Amount,
        occurred_on: Day,
        proposal: Annotated[Proposal, Resolve(propose_settlement)],
        answer: Annotated[ElicitationResult[Approval], ask_about(propose_settlement)],
    ) -> str:
        """Propose a payback: money the payer gives back to the other. It is not an expense."""
        return save(proposal, answer)

    def get_balance() -> str:
        """Tell who owes whom now, from all the shared expenses and paybacks."""
        balance = to_money(settings.read(BALANCE)[0][0])
        if not balance:
            return "Nobody owes anything."
        people = (settings.other, settings.reference)
        debtor, creditor = people if balance > 0 else reversed(people)
        return f"{debtor} owes {creditor} {abs(balance)} {CURRENCY}."

    def query_expenses(
        sql: Annotated[str, Field(description="One SQLite SELECT statement")],
    ) -> str:
        return run_query(settings, sql)

    writes = [add_shared_expense, add_settlement]
    for tool in writes if chat == SHARED else [add_personal_expense]:
        server.tool()(tool)
    server.tool()(get_balance)
    server.tool(description=describe_queries(settings))(query_expenses)
    return server


def back_up(settings: Settings, today: date) -> None:
    """Copy the database into the backup folder, unless today has a copy already.

    Parameters
    ----------
    settings : Settings
        Gives the database and the folder.
    today : date
        The day in the name of the copy.
    """
    copy = settings.backups / f"expenses-{today}.db"
    if copy.exists():
        return
    # Renamed only when complete, so a file with the final name is always good.
    partial = copy.with_suffix(".tmp")
    partial.unlink(missing_ok=True)
    with closing(settings.connect()) as connection:
        connection.execute("VACUUM INTO ?", (str(partial),))
    partial.rename(copy)
    logger.info("Backup saved: %s", copy.name)


async def back_up_daily(settings: Settings) -> None:
    """Make the backup of each day, for as long as the server runs."""
    while True:
        try:
            back_up(settings, date.today())
        except (sqlite3.Error, OSError):
            logger.exception("The backup failed")  # tried again at the next check
        await asyncio.sleep(BACKUP_CHECK_SECONDS)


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


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    uvicorn.run(
        build_app(Settings.from_env()), host="0.0.0.0", port=8000, access_log=False, log_config=None
    )
