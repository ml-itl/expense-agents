"""The tools of each chat. Nothing is saved until a person approves it on a card.

Each write tool has a function that checks the arguments and prepares a proposal. The library runs
it first, then asks the person, and only then runs the tool, which saves that proposal.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from mcp.server.mcpserver import (
    AcceptedElicitation,
    Elicit,
    ElicitationResult,
    MCPServer,
    Resolve,
)
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field, StringConstraints

from expense_mcp.cards import render_personal_expense, render_settlement, render_shared_expense
from expense_mcp.config import CURRENCY, OTHER, REFERENCE, Role, Settings
from expense_mcp.db import (
    compute_balance,
    find_subcategory,
    list_subcategories,
    save_entry,
    to_money,
)
from expense_mcp.models import MAX_AMOUNT, Expense, Settlement, Subcategory
from expense_mcp.queries import describe_queries, run_query

# The group, and the private chat of each person, which has the role of its owner.
type Chat = Literal["shared"] | Role
SHARED: Literal["shared"] = "shared"
CHATS: tuple[Chat, ...] = (SHARED, REFERENCE, OTHER)
# With these factors the payer bears the whole expense, which makes it personal.
PERSONAL_FACTOR: dict[Role, Decimal] = {REFERENCE: Decimal(1), OTHER: Decimal(0)}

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
    entry: Expense | Settlement


def build_server(settings: Settings, chat: Chat) -> MCPServer:
    """Build the server with the tools of one chat.

    Parameters
    ----------
    settings : Settings
        Gives the people and the database.
    chat : {"shared", "reference", "other"}
        ``shared`` for the group, or the role of the person who owns the private chat.

    Returns
    -------
    MCPServer
        The server, ready to run.
    """
    server = MCPServer("expenses")
    if chat == SHARED:
        _add_shared_tools(server, settings)
    else:
        _add_personal_tools(server, settings, chat)
    _add_read_tools(server, settings)
    return server


def _add_shared_tools(server: MCPServer, settings: Settings) -> None:
    """Add the tools that only the group has."""
    # The lists guide the model. The functions below check the values, and explain what is wrong.
    SubcategoryName = Annotated[
        str, Field(json_schema_extra={"enum": [*list_subcategories(settings)]})
    ]
    PersonName = Annotated[str, Field(json_schema_extra={"enum": [*settings.roles]})]

    def propose_shared_expense(
        amount: float, subcategory: str, payer: str, occurred_on: date, description: str
    ) -> Proposal:
        role = _get_role(settings, payer)
        label = _get_subcategory(settings, subcategory)
        expense = Expense(
            person=role,
            amount=to_money(amount),
            occurred_on=occurred_on,
            subcategory=label,
            share_factor=label.category.share_factor,
            description=_join_lines(description),
        )
        return Proposal(render_shared_expense(settings, expense), expense)

    def propose_settlement(payer: str, amount: float, occurred_on: date) -> Proposal:
        settlement = Settlement(
            person=_get_role(settings, payer), amount=to_money(amount), occurred_on=occurred_on
        )
        return Proposal(render_settlement(settings, settlement), settlement)

    @server.tool()
    def add_shared_expense(
        amount: Amount,
        subcategory: SubcategoryName,
        payer: PersonName,
        occurred_on: Day,
        description: Description,
        proposal: Annotated[Proposal, Resolve(propose_shared_expense)],
        answer: Annotated[ElicitationResult[Approval], _ask_about(propose_shared_expense)],
    ) -> str:
        """Propose a shared expense. A person approves it on a card before it is saved."""
        return _save_if_approved(settings, proposal, answer)

    @server.tool()
    def add_settlement(
        payer: PersonName,
        amount: Amount,
        occurred_on: Day,
        proposal: Annotated[Proposal, Resolve(propose_settlement)],
        answer: Annotated[ElicitationResult[Approval], _ask_about(propose_settlement)],
    ) -> str:
        """Propose a payback: money the payer gives back to the other. It is not an expense."""
        return _save_if_approved(settings, proposal, answer)


def _add_personal_tools(server: MCPServer, settings: Settings, owner: Role) -> None:
    """Add the tools that only the private chat of one person has."""
    SubcategoryName = Annotated[
        str, Field(json_schema_extra={"enum": [*list_subcategories(settings)]})
    ]

    def propose_personal_expense(
        amount: float, subcategory: str, occurred_on: date, description: str
    ) -> Proposal:
        expense = Expense(
            person=owner,
            amount=to_money(amount),
            occurred_on=occurred_on,
            subcategory=_get_subcategory(settings, subcategory),
            share_factor=PERSONAL_FACTOR[owner],
            description=_join_lines(description),
        )
        return Proposal(render_personal_expense(expense), expense)

    @server.tool()
    def add_personal_expense(
        amount: Amount,
        subcategory: SubcategoryName,
        occurred_on: Day,
        description: Description,
        proposal: Annotated[Proposal, Resolve(propose_personal_expense)],
        answer: Annotated[ElicitationResult[Approval], _ask_about(propose_personal_expense)],
    ) -> str:
        """Propose a personal expense of the person in this chat. They approve it on a card."""
        return _save_if_approved(settings, proposal, answer)


def _add_read_tools(server: MCPServer, settings: Settings) -> None:
    """Add the tools that every chat has."""

    @server.tool()
    def get_balance() -> str:
        """Tell who owes whom now, from all the shared expenses and paybacks."""
        balance = compute_balance(settings)
        if not balance:
            return "Nobody owes anything."
        debtor, creditor = settings.other, settings.reference
        if balance < 0:
            debtor, creditor = creditor, debtor
        return f"{debtor} owes {creditor} {abs(balance)} {CURRENCY}."

    @server.tool(description=describe_queries(settings))
    def query_expenses(
        sql: Annotated[str, Field(description="One SQLite SELECT statement")],
    ) -> str:
        return run_query(settings, sql)


def _ask_about(propose: Callable[..., Proposal]) -> Resolve:
    """Ask a person about a proposal. The library discards the answer if the card changes."""

    def ask(proposal: Annotated[Proposal, Resolve(propose)]) -> Elicit[Approval]:
        return Elicit(proposal.card, Approval)

    return Resolve(ask)


def _save_if_approved(
    settings: Settings, proposal: Proposal, answer: ElicitationResult[Approval]
) -> str:
    """Save a proposal if the person approved it, and return what to tell the model."""
    if not isinstance(answer, AcceptedElicitation):
        return "Not approved. Nothing was saved."
    save_entry(settings, proposal.entry)
    return "Saved."


def _get_role(settings: Settings, name: str) -> Role:
    """Return the role of a person, or tell the model which names it can use."""
    role = settings.roles.get(name)
    if role is None:
        raise ToolError(f"Unknown payer. Use one of: {', '.join(settings.roles)}")
    return role


def _get_subcategory(settings: Settings, name: str) -> Subcategory:
    """Return a subcategory, or tell the model which names it can use."""
    subcategory = find_subcategory(settings, name)
    if subcategory is None:
        names = "; ".join(list_subcategories(settings))
        raise ToolError(f"Unknown subcategory. Use one of: {names}")
    return subcategory


def _join_lines(text: str) -> str:
    """Put a text on one line, with single spaces."""
    return " ".join(text.split())
