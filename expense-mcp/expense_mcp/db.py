"""The expenses database: what is read and saved, and how amounts are rounded and split."""

import sqlite3
from contextlib import closing
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from sqlalchemy import NullPool, case, create_engine, func, select
from sqlalchemy.orm import Session, joinedload

from expense_mcp.config import OTHER, REFERENCE, Role, Settings
from expense_mcp.models import Expense, Settlement, Subcategory

CENT = Decimal("0.01")
MAX_AMOUNT = 10**8  # what the amount column can hold
# With these factors the payer bears the whole expense, which makes it personal.
PERSONAL_FACTOR: dict[Role, Decimal] = {REFERENCE: Decimal(1), OTHER: Decimal(0)}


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
    with _open_session(settings) as session:
        return [*session.scalars(select(Subcategory.name).order_by(Subcategory.name))]


def find_subcategory(settings: Settings, name: str) -> Subcategory | None:
    """Return the subcategory with exactly this name, and its category, if there is one."""
    query = select(Subcategory).where(Subcategory.name == name)
    with _open_session(settings) as session:
        return session.scalar(query.options(joinedload(Subcategory.category)))


def compute_balance(settings: Settings) -> Decimal:
    """Compute what the other person owes the reference person. Negative means the opposite."""
    owed = case((Expense.person == REFERENCE, Expense.share_other), else_=-Expense.share_reference)
    paid_back = case((Settlement.person == REFERENCE, Settlement.amount), else_=-Settlement.amount)
    totals = [select(func.coalesce(func.sum(it), 0)).scalar_subquery() for it in (owed, paid_back)]
    with _open_session(settings) as session:
        return to_money(session.scalars(select(totals[0] + totals[1])).one())


def read_schema(settings: Settings) -> str:
    """Return the CREATE TABLE statements, as they are in the database."""
    with closing(connect(settings)) as connection:
        rows = connection.execute("SELECT sql FROM sqlite_master WHERE type = 'table'")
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
    with _open_session(settings, "rw") as session, session.begin():
        session.add(entry)


def _open_session(settings: Settings, mode: Literal["ro", "rw"] = "ro") -> Session:
    """Open a session of SQLAlchemy. What it reads or saves can be used after it is closed."""
    engine = create_engine(
        "sqlite://",
        creator=lambda: connect(settings, mode),
        poolclass=NullPool,
        hide_parameters=True,  # an error in the log does not show what was being saved
    )
    return Session(engine, expire_on_commit=False)
