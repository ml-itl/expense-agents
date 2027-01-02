import pytest

from tests.fakes import GROCERIES, PAYBACK, PERSONAL, Chat

# Rounding


@pytest.mark.parametrize(
    ("tool", "args", "table"),
    [
        ("add_expense", GROCERIES, "expenses"),
        ("add_expense", PERSONAL, "expenses"),
        ("add_settlement", PAYBACK, "settlements"),
    ],
)
def test_amount_is_rounded_half_up(env, read, tool, args, table):
    phone = Chat(env)
    phone.call(tool, **args | {"amount": 2.675})  # as a float, a little less than the half
    assert "\n2,68 EUR" in phone.cards[0]
    assert read(f"SELECT amount FROM {table}") == [(2.68,)]


def test_card_and_database_round_the_shares_in_the_same_way(env, read):
    phone = Chat(env)
    phone.call("add_expense", **GROCERIES | {"subcategory": "Hobby", "amount": 10.01})
    assert phone.cards[0].endswith("Anna 5,01 / Bruno 5,00")
    assert read("SELECT share_reference, share_other FROM expenses") == [(5.01, 5)]


# Balance


def test_balance_counts_shared_expenses_and_paybacks(env):
    phone = Chat(env)
    assert phone.call("get_balance") == "Nobody owes anything."
    phone.call("add_expense", **GROCERIES)
    assert phone.call("get_balance") == "Bruno owes Anna 15.31 EUR."
    phone.call("add_settlement", **PAYBACK | {"amount": 20})
    assert phone.call("get_balance") == "Anna owes Bruno 4.69 EUR."


@pytest.mark.parametrize("payer", ["Anna", "Bruno"])
def test_personal_expenses_do_not_change_the_balance(env, payer):
    phone = Chat(env)
    phone.call("add_expense", **PERSONAL | {"payer": payer})
    assert phone.call("get_balance") == "Nobody owes anything."


def test_balance_counts_what_the_reference_person_owes(env):
    phone = Chat(env)
    phone.call("add_expense", **GROCERIES | {"payer": "Bruno"})
    assert phone.call("get_balance") == "Anna owes Bruno 27.19 EUR."
