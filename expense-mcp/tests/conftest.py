import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
import uvicorn

from expense_mcp.app import build_app
from expense_mcp.config import Settings

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()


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


@pytest.fixture
def url(env):
    """Serve the app on a free port, as in the container."""
    app = build_app(Settings.from_env(env))
    web = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    thread = threading.Thread(target=web.run)
    thread.start()
    while not web.started:
        assert thread.is_alive()
        time.sleep(0.01)
    yield f"http://127.0.0.1:{web.servers[0].sockets[0].getsockname()[1]}"
    web.should_exit = True
    thread.join()
