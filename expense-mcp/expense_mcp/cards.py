"""Text of the approval cards, in Italian."""

from datetime import date
from decimal import Decimal

from expense_mcp.config import CURRENCY, REFERENCE, Settings
from expense_mcp.db import Expense, Settlement, split_amount


def render_personal_expense(settings: Settings, expense: Expense) -> str:
    """Describe a personal expense that waits for approval, and say whose it is."""
    owner = settings.reference if expense.person == REFERENCE else settings.other
    return (
        f"🔒 PERSONALE di {owner}\n{_format_subject(expense)}\n"
        f"{_format_price(expense.amount, expense.occurred_on)}"
    )


def render_shared_expense(settings: Settings, expense: Expense) -> str:
    """Describe a shared expense that waits for approval, with the part of each person."""
    payer = settings.reference if expense.person == REFERENCE else settings.other
    share_reference, share_other = split_amount(expense.amount, expense.share_factor)
    return (
        f"👥 CONDIVISA\n{_format_subject(expense)}\n"
        f"{_format_price(expense.amount, expense.occurred_on)} · pagato da {payer}\n"
        f"{settings.reference} {_format_number(share_reference)} / "
        f"{settings.other} {_format_number(share_other)}"
    )


def render_settlement(settings: Settings, settlement: Settlement) -> str:
    """Describe a payback that waits for approval."""
    payer, payee = settings.reference, settings.other
    if settlement.person != REFERENCE:
        payer, payee = payee, payer
    return f"🤝 RIMBORSO\n{payer} → {payee}\n{_format_price(settlement.amount, settlement.occurred_on)}"


def _format_subject(expense: Expense) -> str:
    label = f"{expense.subcategory.emoji} {expense.subcategory.name}".strip()
    return f"{label} · {expense.description}"


def _format_price(amount: Decimal, day: date) -> str:
    return f"{_format_number(amount)} {CURRENCY} · {day:%d/%m/%Y}"


def _format_number(amount: Decimal) -> str:
    """Write an amount the Italian way."""
    return f"{amount:,.2f}".translate(str.maketrans(",.", ".,"))
