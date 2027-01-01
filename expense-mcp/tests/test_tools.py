import sqlite3
from contextlib import closing

import pytest
from mcp import MCPError

from tests.fakes import GROCERIES, PAYBACK, PERSONAL, PROTOCOLS, Chat

# Which tools each chat has


def test_group_has_only_shared_tools(env):
    assert set(Chat(env, "shared").list_tools()) == {
        "add_shared_expense",
        "add_settlement",
        "get_balance",
        "query_expenses",
    }


@pytest.mark.parametrize("chat", ["reference", "other"])
def test_private_chat_has_only_personal_tools(env, chat):
    tools = Chat(env, chat).list_tools()
    assert set(tools) == {"add_personal_expense", "get_balance", "query_expenses"}


def test_model_cannot_choose_whose_personal_expense_it_is(env):
    schema = Chat(env, "other").list_tools()["add_personal_expense"].input_schema
    assert set(schema["properties"]) == set(PERSONAL)


def test_model_reads_the_names_it_can_use(env):
    schema = Chat(env).list_tools()["add_shared_expense"].input_schema
    assert schema["properties"]["subcategory"]["enum"] == ["Hobby", "Supermercato"]
    assert schema["properties"]["payer"]["enum"] == ["Anna", "Bruno"]


# Saving


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize(("chat", "factor"), [("reference", 1), ("other", 0)])
def test_approved_personal_expense_is_borne_by_its_owner(env, read, chat, factor, protocol):
    reply = Chat(env, chat, protocol=protocol).call("add_personal_expense", **PERSONAL)
    assert reply == "Saved."
    columns = "person, amount, subcategory_id, occurred_on, description, share_factor"
    assert read(f"SELECT {columns} FROM expenses") == [
        (chat, 16.98, 2, "2027-01-01", "Libreria", factor)
    ]


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_approved_shared_expense_is_split_by_its_category(env, read, protocol):
    assert Chat(env, protocol=protocol).call("add_shared_expense", **GROCERIES) == "Saved."
    columns = "person, amount, share_factor, share_reference, share_other"
    assert read(f"SELECT {columns} FROM expenses") == [("reference", 42.5, 0.6398, 27.19, 15.31)]


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_approved_settlement_is_saved(env, read, protocol):
    assert Chat(env, protocol=protocol).call("add_settlement", **PAYBACK) == "Saved."
    assert read("SELECT person, amount, occurred_on FROM settlements") == [
        ("other", 1100, "2027-01-02")
    ]


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("tap", ["decline", "cancel"])
@pytest.mark.parametrize(
    ("chat", "tool", "args"),
    [
        ("reference", "add_personal_expense", PERSONAL),
        ("shared", "add_shared_expense", GROCERIES),
        ("shared", "add_settlement", PAYBACK),
    ],
)
def test_nothing_is_saved_without_approval(env, read, chat, tool, args, tap, protocol):
    phone = Chat(env, chat, tap, protocol)
    assert phone.call(tool, **args) == "Not approved. Nothing was saved."
    assert len(phone.cards) == 1
    assert read("SELECT id FROM expenses UNION ALL SELECT id FROM settlements") == []


def test_client_that_cannot_ask_saves_nothing(env, read):
    phone = Chat(env)
    refusal = pytest.RaisesExc(MCPError, match="elicitation")
    with pytest.RaisesGroup(refusal, flatten_subgroups=True):
        phone._run(lambda client: client.call_tool("add_shared_expense", GROCERIES))
    assert read("SELECT * FROM expenses") == []


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_saved_shares_are_always_those_of_the_last_card(env, database, read, protocol):
    """The category changes while the card is open."""
    phone = Chat(env, protocol=protocol)

    def change_category():
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("UPDATE categories SET share_factor = 0.5")

    phone.before_tap = change_category
    phone.call("add_shared_expense", **GROCERIES)
    [(reference, other)] = read("SELECT share_reference, share_other FROM expenses")
    shares = f"Anna {reference:.2f} / Bruno {other:.2f}".replace(".", ",")
    assert phone.cards[-1].endswith(shares)


@pytest.mark.parametrize(
    ("wrong", "hint"),
    [
        ({"subcategory": "Spesa"}, "Unknown subcategory"),
        ({"payer": "Carla"}, "Unknown payer. Use one of: Anna, Bruno"),
        ({"description": "  "}, "description"),
        ({"amount": 0}, "amount"),
        ({"amount": 100_000_000}, "amount"),
        ({"occurred_on": "ieri"}, "occurred_on"),
    ],
)
def test_invalid_call_is_explained_and_shows_no_card(env, read, wrong, hint):
    phone = Chat(env)
    assert hint in phone.call("add_shared_expense", **GROCERIES | wrong)
    assert phone.cards == []
    assert read("SELECT * FROM expenses") == []


def test_description_takes_one_line(env, read):
    Chat(env).call("add_shared_expense", **GROCERIES | {"description": " Eurospin\n\ncentro "})
    assert read("SELECT description FROM expenses") == [("Eurospin centro",)]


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
