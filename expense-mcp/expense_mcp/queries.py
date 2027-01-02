"""Read-only SQL for the model."""

import sqlite3
from contextlib import closing
from time import monotonic

from mcp.server.mcpserver.exceptions import ToolError

from expense_mcp.config import Settings
from expense_mcp.db import connect

MAX_ROWS = 100
TIMEOUT_SECONDS = 5
_CHECK_EVERY = 10_000  # SQLite steps between two looks at the clock


def run_query(settings: Settings, sql: str) -> str:
    """Run one SELECT written by the model.

    The connection is read-only and cannot open other files, so a bad query changes nothing.

    Parameters
    ----------
    settings : Settings
        Gives the database.
    sql : str
        The query.

    Returns
    -------
    str
        A header and one line per row.

    Raises
    ------
    ToolError
        If SQLite refuses the query, or it takes too long.
    """
    deadline = monotonic() + TIMEOUT_SECONDS
    with closing(connect(settings)) as connection:
        connection.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        connection.set_progress_handler(lambda: monotonic() > deadline, _CHECK_EVERY)
        try:
            cursor = connection.execute(sql)
            rows = cursor.fetchmany(MAX_ROWS + 1)
        except sqlite3.Error as error:
            raise ToolError(str(error)) from error
    if not rows:
        return "No rows."
    lines = [" | ".join(column[0] for column in cursor.description)]
    lines += [" | ".join(map(str, row)) for row in rows[:MAX_ROWS]]
    if len(rows) > MAX_ROWS:
        lines.append(f"(only the first {MAX_ROWS} rows)")
    return "\n".join(lines)


def describe_queries(settings: Settings) -> str:
    """Tell the model what it can read, with the tables as they are in the database."""
    return f"""Read the expenses with one SQLite SELECT statement, to answer questions about spending.

- person is who paid: 'reference' is {settings.reference}, 'other' is {settings.other}.
- share_reference is the part of {settings.reference}, share_other the part of {settings.other}.
- An expense is personal when the person who paid bears all of it:
  (person = 'reference' AND share_factor = 1) OR (person = 'other' AND share_factor = 0).
  Every other expense is shared.
- Join subcategories and categories to get their names. Use ROUND(SUM(amount), 2).

{_read_schema(settings)}"""


def _read_schema(settings: Settings) -> str:
    """Return the CREATE TABLE statements, as they are in the database."""
    with closing(connect(settings)) as connection:
        rows = connection.execute("SELECT sql FROM sqlite_master WHERE type = 'table'")
        return "\n".join(sql for (sql,) in rows)
