import asyncio
import sqlite3
import threading
import time
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Literal

import pytest
import uvicorn
from mcp import Client, MCPError
from mcp_types import ElicitResult

import server

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()
PROTOCOLS = ["auto", "legacy"]  # the newest one and the one before ask in different ways

PERSONAL = {
    "amount": 16.98,
    "subcategory": "Hobby",
    "occurred_on": "2027-01-01",
    "description": "Libreria",
}
GROCERIES = {
    "amount": 42.5,
    "subcategory": "Supermercato",
    "payer": "Anna",
    "occurred_on": "2027-01-01",
    "description": "Eurospin",
}
PAYBACK = {"payer": "Bruno", "amount": 1100, "occurred_on": "2027-01-02"}


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "expenses.db"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(SCHEMA)
        connection.executescript("""
            INSERT INTO categories VALUES (1, 'Spesa', 0.6398, '🛒'), (2, 'Svago', 0.5, '🎉');
            INSERT INTO subcategories VALUES (1, 'Supermercato', 1, '🛒'), (2, 'Hobby', 2, '🎨');
        """)
    return path


@pytest.fixture
def env(database, tmp_path):
    backups = tmp_path / "backups"
    backups.mkdir()
    return {
        "EXPENSES_DB": str(database),
        "BACKUP_DIR": str(backups),
        "REFERENCE_PERSON_NAME": "Anna",
        "OTHER_PERSON_NAME": "Bruno",
    }


@pytest.fixture
def read(database):
    """Read rows straight from the file, without the server."""

    def run(sql):
        with closing(sqlite3.connect(database)) as connection:
            return connection.execute(sql).fetchall()

    return run


type Tap = Literal["accept", "decline", "cancel"]


class Chat:
    """A chat that calls tools as Hermes does, and taps every card in the same way."""

    def __init__(self, env, chat="shared", tap: Tap = "accept", protocol="auto", url=None):
        settings = server.Settings.from_env(env)
        self.server = f"{url}/{chat}/mcp" if url else server.build_server(settings, chat)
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


# Cards


def test_card_of_personal_expense(env):
    phone = Chat(env, "other")
    phone.call("add_personal_expense", **PERSONAL)
    assert phone.cards == ["🔒 PERSONALE\n🎨 Hobby · Libreria\n16,98 EUR · 01/01/2027"]


def test_card_of_shared_expense(env):
    phone = Chat(env)
    phone.call("add_shared_expense", **GROCERIES)
    assert phone.cards == [
        "👥 CONDIVISA\n🛒 Supermercato · Eurospin\n"
        "42,50 EUR · 01/01/2027 · pagato da Anna\nAnna 27,19 / Bruno 15,31"
    ]


def test_card_of_settlement(env):
    phone = Chat(env)
    phone.call("add_settlement", **PAYBACK)
    assert phone.cards == ["🤝 RIMBORSO\nBruno → Anna\n1.100,00 EUR · 02/01/2027"]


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


# Reading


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


def test_query_returns_rows(env):
    phone = Chat(env)
    phone.call("add_shared_expense", **GROCERIES)
    reply = phone.call("query_expenses", sql="SELECT description, amount FROM expenses")
    assert reply == "description | amount\nEurospin | 42.5"


def test_query_without_rows_says_so(env):
    assert Chat(env).call("query_expenses", sql="SELECT * FROM expenses") == "No rows."


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM categories",
        "DROP TABLE categories",
        "INSERT INTO settlements (occurred_on, amount, person) VALUES ('2027-01-01', 1, 'other')",
        "ATTACH DATABASE '/tmp/other.db' AS other",
        "PRAGMA query_only = OFF",
        "SELECT 1; DELETE FROM categories",
    ],
)
def test_query_cannot_change_anything(env, read, sql):
    Chat(env).call("query_expenses", sql=sql)
    assert read("SELECT COUNT(*) FROM categories") == [(2,)]
    assert read("SELECT COUNT(*) FROM settlements") == [(0,)]


def test_query_error_is_explained(env):
    assert "no such column: price" in Chat(env).call(
        "query_expenses", sql="SELECT price FROM expenses"
    )


def test_query_stops_at_the_row_limit(env):
    numbers = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n LIMIT 500)"
    lines = Chat(env).call("query_expenses", sql=f"{numbers} SELECT i FROM n").splitlines()
    assert lines[0] == "i"
    assert lines[-2:] == ["100", "(only the first 100 rows)"]


def test_query_stops_at_the_time_limit(env, monkeypatch):
    monkeypatch.setattr(server, "QUERY_SECONDS", 0.1)
    endless = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n)"
    reply = Chat(env).call("query_expenses", sql=f"{endless} SELECT COUNT(*) FROM n")
    assert "interrupted" in reply


def test_model_reads_tables_and_names_for_its_queries(env):
    description = Chat(env).list_tools()["query_expenses"].description
    assert "CREATE TABLE expenses" in description
    assert "'reference' is Anna, 'other' is Bruno" in description


# Settings


def test_missing_settings_are_named():
    with pytest.raises(SystemExit, match="EXPENSES_DB, BACKUP_DIR"):
        server.Settings.from_env({"REFERENCE_PERSON_NAME": "Anna", "OTHER_PERSON_NAME": "Bruno"})


@pytest.mark.parametrize(
    ("wrong", "problem"),
    [
        ({"BACKUP_DIR": "/nowhere"}, "/nowhere"),
        ({"OTHER_PERSON_NAME": "Anna"}, "different"),
        ({"EXPENSES_DB": "/nowhere/expenses.db"}, "/nowhere/expenses.db"),
    ],
)
def test_wrong_settings_stop_the_server(env, wrong, problem):
    with pytest.raises(SystemExit, match=problem):
        server.Settings.from_env(env | wrong)


# The address of each chat


@pytest.fixture
def url(env):
    """Serve the app on a free port, as in the container."""
    app = server.build_app(server.Settings.from_env(env))
    web = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    thread = threading.Thread(target=web.run)
    thread.start()
    while not web.started:
        assert thread.is_alive()
        time.sleep(0.01)
    yield f"http://127.0.0.1:{web.servers[0].sockets[0].getsockname()[1]}"
    web.should_exit = True
    thread.join()


@pytest.mark.parametrize(
    ("chat", "tool"),
    [
        ("shared", "add_shared_expense"),
        ("reference", "add_personal_expense"),
        ("other", "add_personal_expense"),
    ],
)
def test_each_address_has_the_tools_of_its_chat(env, url, chat, tool):
    tools = Chat(env, chat, url=url).list_tools()
    assert set(tools) == set(Chat(env, chat).list_tools())
    assert tool in tools


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_address_decides_who_bears_a_personal_expense(env, url, read, protocol):
    for chat in ("reference", "other"):
        remote = Chat(env, chat, protocol=protocol, url=url)
        assert remote.call("add_personal_expense", **PERSONAL) == "Saved."
        assert len(remote.cards) == 1
    assert read("SELECT person, share_factor FROM expenses") == [("reference", 1), ("other", 0)]


# Backups


@pytest.fixture
def backups(env):
    return Path(env["BACKUP_DIR"])


def test_backup_has_what_was_saved(env, backups):
    Chat(env, "reference").call("add_personal_expense", **PERSONAL)
    server.back_up(server.Settings.from_env(env), date(2027, 1, 2))
    [copy] = backups.iterdir()
    assert copy.name == "expenses-2027-01-02.db"
    with closing(sqlite3.connect(copy)) as connection:
        assert connection.execute("SELECT amount FROM expenses").fetchall() == [(16.98,)]
        # One plain file, which is safe to copy and to open anywhere.
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("delete",)


def test_each_day_keeps_its_first_backup(env, backups):
    settings = server.Settings.from_env(env)
    server.back_up(settings, date(2027, 1, 2))
    Chat(env, "reference").call("add_personal_expense", **PERSONAL)
    server.back_up(settings, date(2027, 1, 2))
    server.back_up(settings, date(2027, 1, 3))
    amounts = {}
    for copy in backups.iterdir():
        with closing(sqlite3.connect(copy)) as connection:
            amounts[copy.name] = connection.execute("SELECT amount FROM expenses").fetchall()
    assert amounts == {"expenses-2027-01-02.db": [], "expenses-2027-01-03.db": [(16.98,)]}


def test_interrupted_backup_is_made_again(env, backups):
    (backups / "expenses-2027-01-02.tmp").write_text("half a file")
    server.back_up(server.Settings.from_env(env), date(2027, 1, 2))
    assert [copy.name for copy in backups.iterdir()] == ["expenses-2027-01-02.db"]


def test_backup_is_made_at_the_start(url, backups):
    assert [copy.name for copy in backups.iterdir()] == [f"expenses-{date.today()}.db"]


def test_failed_backup_does_not_stop_the_server(env, caplog):
    settings = server.Settings.from_env(env)
    Path(env["BACKUP_DIR"]).rmdir()

    async def run():
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(server.back_up_daily(settings), 0.2)

    asyncio.run(run())
    assert "The backup failed" in caplog.text
