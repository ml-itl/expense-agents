import asyncio
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from expense_mcp.backups import back_up, back_up_daily
from expense_mcp.config import Settings
from tests.fakes import PERSONAL, Chat


@pytest.fixture
def backups(env):
    return Path(env["BACKUP_DIR"])


def test_backup_has_what_was_saved(env, backups):
    Chat(env, "reference").call("add_personal_expense", **PERSONAL)
    back_up(Settings.from_env(env), date(2027, 1, 2))
    [copy] = backups.iterdir()
    assert copy.name == "expenses-2027-01-02.db"
    with closing(sqlite3.connect(copy)) as connection:
        assert connection.execute("SELECT amount FROM expenses").fetchall() == [(16.98,)]
        # One plain file, which is safe to copy and to open anywhere.
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("delete",)


def test_each_day_keeps_its_first_backup(env, backups):
    settings = Settings.from_env(env)
    back_up(settings, date(2027, 1, 2))
    Chat(env, "reference").call("add_personal_expense", **PERSONAL)
    back_up(settings, date(2027, 1, 2))
    back_up(settings, date(2027, 1, 3))
    amounts = {}
    for copy in backups.iterdir():
        with closing(sqlite3.connect(copy)) as connection:
            amounts[copy.name] = connection.execute("SELECT amount FROM expenses").fetchall()
    assert amounts == {"expenses-2027-01-02.db": [], "expenses-2027-01-03.db": [(16.98,)]}


def test_interrupted_backup_is_made_again(env, backups):
    (backups / "expenses-2027-01-02.tmp").write_text("half a file")
    back_up(Settings.from_env(env), date(2027, 1, 2))
    assert [copy.name for copy in backups.iterdir()] == ["expenses-2027-01-02.db"]


def test_backup_is_made_at_the_start(url, backups):
    assert [copy.name for copy in backups.iterdir()] == [f"expenses-{date.today()}.db"]


def test_failed_backup_does_not_stop_the_server(env, caplog):
    settings = Settings.from_env(env)
    Path(env["BACKUP_DIR"]).rmdir()

    async def run():
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(back_up_daily(settings), 0.2)

    asyncio.run(run())
    assert "The backup failed" in caplog.text
