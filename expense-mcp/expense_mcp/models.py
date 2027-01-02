"""The tables of the expenses database.

They belong to expense-tracker-bot, which creates them. This server never changes them.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Computed, ForeignKey, Numeric, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from expense_mcp.config import Role

MAX_AMOUNT = 10**8  # what the amount columns can hold
# split_amount in db.py computes the same, for the cards.
_SHARE_REFERENCE = (
    "(CAST(ROUND(amount * 100) AS INTEGER) * CAST(ROUND(share_factor * 10000) AS INTEGER)"
    " + 5000) / 10000 / 100.0"
)


class Base(DeclarativeBase):
    """Gives the models their common metadata, and the type of a role."""

    type_annotation_map = {Role: String(9)}


class Category(Base):
    """A group of subcategories that are split in the same way."""

    __tablename__ = "categories"
    __table_args__ = (CheckConstraint("share_factor BETWEEN 0 AND 1", name="factor_in_range"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    share_factor: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    emoji: Mapped[str] = mapped_column(String(16))


class Subcategory(Base):
    """The label given to an expense."""

    __tablename__ = "subcategories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    category_id: Mapped[int] = mapped_column(ForeignKey(Category.id))
    emoji: Mapped[str] = mapped_column(String(16))

    category: Mapped[Category] = relationship()


class Expense(Base):
    """A shared or personal expense.

    ``person`` is who paid. ``share_factor`` is the part the reference person owes, from 0 to 1. The
    database computes the two shares.
    """

    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint("amount > 0", name="expense_amount_positive"),
        CheckConstraint("share_factor BETWEEN 0 AND 1", name="expense_factor_in_range"),
        CheckConstraint("person IN ('reference', 'other')", name="known_expense_person"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    description: Mapped[str] = mapped_column(String(200))
    subcategory_id: Mapped[int] = mapped_column(ForeignKey(Subcategory.id))
    share_factor: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    share_reference: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), Computed(_SHARE_REFERENCE, persisted=False)
    )
    share_other: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), Computed("ROUND(amount - share_reference, 2)", persisted=False)
    )
    occurred_on: Mapped[date]
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    person: Mapped[Role]
    created_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())

    subcategory: Mapped[Subcategory] = relationship()


class Settlement(Base):
    """Money that ``person`` gives back to the other one."""

    __tablename__ = "settlements"
    __table_args__ = (
        CheckConstraint("amount > 0", name="settlement_amount_positive"),
        CheckConstraint("person IN ('reference', 'other')", name="known_settlement_person"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_on: Mapped[date]
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    person: Mapped[Role]
    created_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())
