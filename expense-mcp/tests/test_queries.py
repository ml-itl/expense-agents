import pytest

from expense_mcp import queries
from tests.fakes import GROCERIES, Chat


def test_query_returns_rows(env):
    phone = Chat(env)
    phone.call("add_shared_expense", **GROCERIES)
    reply = phone.call("query_expenses", sql="SELECT description, amount FROM expenses")
    assert reply == "description | amount\nEurospin | 42.5"


def test_query_without_rows_says_so(env):
    assert Chat(env).call("query_expenses", sql="SELECT * FROM expenses") == "No rows."


@pytest.mark.parametrize(
    ("sql", "answer"),
    [
        ("DELETE FROM categories", "readonly database"),
        ("DROP TABLE categories", "readonly database"),
        (
            "INSERT INTO settlements (occurred_on, amount, person) VALUES ('2027-01-01', 1, 'other')",
            "readonly database",
        ),
        ("ATTACH DATABASE '/tmp/other.db' AS other", "too many attached databases"),
        ("PRAGMA query_only = OFF", "No rows."),  # accepted, but the file stays read-only
        ("SELECT 1; DELETE FROM categories", "one statement at a time"),
    ],
)
def test_query_cannot_change_anything(env, read, sql, answer):
    assert answer in Chat(env).call("query_expenses", sql=sql)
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
    monkeypatch.setattr(queries, "TIMEOUT_SECONDS", 0.1)
    endless = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n)"
    reply = Chat(env).call("query_expenses", sql=f"{endless} SELECT COUNT(*) FROM n")
    assert "interrupted" in reply


def test_model_reads_tables_and_names_for_its_queries(env):
    description = Chat(env).list_tools()["query_expenses"].description
    assert "CREATE TABLE expenses" in description
    assert "'reference' is Anna, 'other' is Bruno" in description
