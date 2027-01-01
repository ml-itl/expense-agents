"""A copy of the database for each day."""

import asyncio
import logging
import sqlite3
from contextlib import closing
from datetime import date

from expense_mcp.config import Settings
from expense_mcp.db import connect

logger = logging.getLogger(__name__)

CHECK_SECONDS = 3600


def back_up(settings: Settings, today: date) -> None:
    """Copy the database into the backup folder, unless today has a copy already.

    Parameters
    ----------
    settings : Settings
        Gives the database and the folder.
    today : date
        The day in the name of the copy.
    """
    copy = settings.backups / f"expenses-{today}.db"
    if copy.exists():
        return
    # Renamed only when complete, so a file with the final name is always good.
    partial = copy.with_suffix(".tmp")
    partial.unlink(missing_ok=True)
    # It only reads, but SQLite 3.45 cannot copy computed columns on a read-only connection.
    with closing(connect(settings, "rw")) as connection:
        connection.execute("VACUUM INTO ?", (str(partial),))
    partial.rename(copy)
    logger.info("Backup saved: %s", copy.name)


async def back_up_daily(settings: Settings) -> None:
    """Make the backup of each day, for as long as the server runs."""
    while True:
        try:
            back_up(settings, date.today())
        except sqlite3.Error, OSError:
            logger.exception("The backup failed")  # tried again at the next check
        await asyncio.sleep(CHECK_SECONDS)
