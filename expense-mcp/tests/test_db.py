import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal

import pytest

from expense_mcp.config import Settings
from expense_mcp.db import find_subcategory, save_entry
from expense_mcp.models import Expense
from tests.fakes import GROCERIES, PAYBACK, PERSONAL, Chat

# Rounding


@pytest.mark.parametrize(
    ("chat", "tool", "args", "table"),
    [
        ("shared", "add_shared_expense", GROCERIES, "expenses"),
        ("reference", "add_personal_expense", PERSONAL, "expenses"),
        ("shared", "add_settlement", PAYBACK, "settlements"),
    ],
)
def test_amount_is_rounded_half_up(env, read, chat, tool, args, table):
    phone = Chat(env, chat)
    phone.call(tool, **args | {"amount": 2.675})  # as a float, a little less than the half
    assert "\n2,68 EUR" in phone.cards[0]
    assert read(f"SELECT amount FROM {table}") == [(2.68,)]


def test_card_and_database_round_the_shares_in_the_same_way(env, read):
    phone = Chat(env)
    phone.call("add_shared_expense", **GROCERIES | {"subcategory": "Hobby", "amount": 10.01})
    assert phone.cards[0].endswith("Anna 5,01 / Bruno 5,00")
    assert read("SELECT share_reference, share_other FROM expenses") == [(5.01, 5)]


def test_card_and_database_use_the_same_share_factor(env, database, read):
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE categories SET share_factor = 0.33333333")
    phone = Chat(env)
    phone.call("add_shared_expense", **GROCERIES | {"amount": 30_000})
    assert phone.cards[0].endswith("Anna 9.999,00 / Bruno 20.001,00")
    assert read("SELECT share_reference, share_other FROM expenses") == [(9999, 20001)]


# Saving


def test_expense_can_be_read_after_it_is_saved(env):
    settings = Settings.from_env(env)
    expense = Expense(
        person="other",
        amount=Decimal("42.50"),
        occurred_on=date(2027, 1, 2),
        subcategory=find_subcategory(settings, "Hobby"),
        share_factor=Decimal(0),
        description="Colori",
    )
    save_entry(settings, expense)
    assert expense.amount == Decimal("42.50")
    assert expense.subcategory.name == "Hobby"


# Failures


def test_failed_save_does_not_log_the_expense(env, database, caplog):
    phone = Chat(env, "other")

    def break_table():
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("ALTER TABLE expenses RENAME COLUMN amount TO price")

    phone.before_tap = break_table
    assert phone.call("add_personal_expense", **PERSONAL).startswith("Error executing tool")
    assert "no column named amount" in caplog.text
    assert PERSONAL["description"] not in caplog.text


# Balance


def test_balance_counts_shared_expenses_and_paybacks(env):
    phone = Chat(env)
    assert phone.call("get_balance") == "Nobody owes anything."
    phone.call("add_shared_expense", **GROCERIES)
    assert phone.call("get_balance") == "Bruno owes Anna 15.31 EUR."
    phone.call("add_settlement", **PAYBACK | {"amount": 20})
    assert phone.call("get_balance") == "Anna owes Bruno 4.69 EUR."


@pytest.mark.parametrize("chat", ["reference", "other"])
def test_personal_expenses_do_not_change_the_balance(env, chat):
    phone = Chat(env, chat)
    phone.call("add_personal_expense", **PERSONAL)
    assert phone.call("get_balance") == "Nobody owes anything."


def test_balance_counts_what_the_reference_person_owes(env):
    phone = Chat(env)
    phone.call("add_shared_expense", **GROCERIES | {"payer": "Bruno"})
    assert phone.call("get_balance") == "Anna owes Bruno 27.19 EUR."
