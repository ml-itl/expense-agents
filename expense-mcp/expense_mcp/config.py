"""Settings from env vars, and the roles of the two people."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

# The database stores who paid as a role. Names live only in the settings.
type Role = Literal["reference", "other"]
REFERENCE: Role = "reference"
OTHER: Role = "other"

CURRENCY = "EUR"


@dataclass(frozen=True)
class Settings:
    """Who the two people are, and where the expenses are.

    Parameters
    ----------
    database : Path
        The expenses database, which must exist.
    backups : Path
        The folder that gets a copy of the database every day.
    reference : str
        Name of the person whose part the share factors give.
    other : str
        Name of the person who owes the rest.
    """

    database: Path
    backups: Path
    reference: str
    other: str

    @property
    def roles(self) -> dict[str, Role]:
        """The role of each person by name, the reference person first."""
        return {self.reference: REFERENCE, self.other: OTHER}

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        """Read the settings, or stop with a message naming the problem.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables. Blank ones count as missing.

        Returns
        -------
        Settings
            The checked settings.

        Raises
        ------
        SystemExit
            If a variable is missing or wrong.
        """
        names = ("EXPENSES_DB", "BACKUP_DIR", "REFERENCE_PERSON_NAME", "OTHER_PERSON_NAME")
        values = [env.get(name, "").strip() for name in names]
        if missing := [name for name, value in zip(names, values, strict=True) if not value]:
            raise SystemExit(f"Missing settings: {', '.join(missing)}")
        database, backups, reference, other = values
        if reference == other:
            raise SystemExit("The two people must have different names")
        if not Path(database).is_file():
            raise SystemExit(f"There is no database at {database}")
        if not Path(backups).is_dir():
            raise SystemExit(f"There is no folder for the backups at {backups}")
        return cls(Path(database), Path(backups), reference, other)
