"""The expenses database: what is read and saved, and how amounts are rounded and split.

The tables belong to expense-tracker-bot, which creates them. This server never changes them.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from expense_mcp.config import OTHER, REFERENCE, Role, Settings

CENT = Decimal("0.01")
MAX_AMOUNT = 10**8  # what the amount column can hold
# With these factors the payer bears the whole expense, which makes it personal.
PERSONAL_FACTOR: dict[Role, Decimal] = {REFERENCE: Decimal(1), OTHER: Decimal(0)}

_BALANCE = """
SELECT (SELECT TOTAL(CASE person WHEN 'reference' THEN share_other ELSE -share_reference END)
        FROM expenses)
     + (SELECT TOTAL(CASE person WHEN 'reference' THEN amount ELSE -amount END) FROM settlements)
"""
_SUBCATEGORY = """
SELECT s.id, s.emoji, c.share_factor
FROM subcategories s JOIN categories c ON c.id = s.category_id
WHERE s.name = ?
"""
_ADD_EXPENSE = """
INSERT INTO expenses (person, amount, occurred_on, subcategory_id, share_factor, description)
VALUES (?, ?, ?, ?, ?, ?)
"""
_ADD_SETTLEMENT = "INSERT INTO settlements (person, amount, occurred_on) VALUES (?, ?, ?)"


@dataclass(frozen=True)
class Subcategory:
    """The label given to an expense, with the share factor of its category."""

    id: int
    name: str
    emoji: str
    share_factor: Decimal


@dataclass(frozen=True)
class Expense:
    """A shared or personal expense.

    Parameters
    ----------
    person : {"reference", "other"}
        Who paid.
    amount : Decimal
        The total in euros, rounded to the cent.
    occurred_on : date
        Day of the expense.
    subcategory : Subcategory
        Its label.
    share_factor : Decimal
        The part the reference person owes, from 0 to 1.
    description : str
        What was paid for, on one line.
    """

    person: Role
    amount: Decimal
    occurred_on: date
    subcategory: Subcategory
    share_factor: Decimal
    description: str


@dataclass(frozen=True)
class Settlement:
    """Money one person gives back to the other.

    Parameters
    ----------
    person : {"reference", "other"}
        Who gives the money.
    amount : Decimal
        How much in euros, rounded to the cent.
    occurred_on : date
        Day of the payback.
    """

    person: Role
    amount: Decimal
    occurred_on: date


def to_money(amount: float | Decimal) -> Decimal:
    """Round an amount half-up to the cent, as the database does."""
    return Decimal(str(amount)).quantize(CENT, ROUND_HALF_UP)


def split_amount(amount: Decimal, factor: Decimal) -> tuple[Decimal, Decimal]:
    """Split an amount between the two people.

    Parameters
    ----------
    amount : Decimal
        The total.
    factor : Decimal
        The part the reference person owes, from 0 to 1.

    Returns
    -------
    tuple[Decimal, Decimal]
        The reference person's share, rounded half-up to the cent, and the other person's exact
        remainder.
    """
    share = to_money(amount * factor)
    return share, amount - share


def connect(settings: Settings, mode: Literal["ro", "rw"] = "ro") -> sqlite3.Connection:
    """Open the database, read-only unless the mode is ``rw``. It is never created."""
    uri = f"{settings.database.absolute().as_uri()}?mode={mode}"
    connection = sqlite3.connect(uri, uri=True)
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def list_subcategories(settings: Settings) -> list[str]:
    """Return the name of every subcategory, in alphabetical order."""
    return [name for (name,) in _read(settings, "SELECT name FROM subcategories ORDER BY name")]


def find_subcategory(settings: Settings, name: str) -> Subcategory | None:
    """Return the subcategory with exactly this name, if there is one."""
    rows = _read(settings, _SUBCATEGORY, name)
    if not rows:
        return None
    [(row_id, emoji, factor)] = rows
    return Subcategory(row_id, name, emoji, Decimal(str(factor)))


def compute_balance(settings: Settings) -> Decimal:
    """Compute what the other person owes the reference person. Negative means the opposite."""
    [(balance,)] = _read(settings, _BALANCE)
    return to_money(balance)


def read_schema(settings: Settings) -> str:
    """Return the CREATE TABLE statements, as they are in the database."""
    rows = _read(settings, "SELECT sql FROM sqlite_master WHERE type = 'table'")
    return "\n".join(sql for (sql,) in rows)


def save_entry(settings: Settings, entry: Expense | Settlement) -> None:
    """Save an expense or a payback that a person has approved.

    Parameters
    ----------
    settings : Settings
        Gives the database.
    entry : Expense or Settlement
        What to save.
    """
    values: tuple[Any, ...] = (entry.person, float(entry.amount), entry.occurred_on.isoformat())
    sql = _ADD_SETTLEMENT
    if isinstance(entry, Expense):
        sql = _ADD_EXPENSE
        values += (entry.subcategory.id, float(entry.share_factor), entry.description)
    with closing(connect(settings, "rw")) as connection, connection:
        connection.execute(sql, values)


def _read(settings: Settings, sql: str, *values: Any) -> list[tuple[Any, ...]]:
    with closing(connect(settings)) as connection:
        return connection.execute(sql, values).fetchall()
