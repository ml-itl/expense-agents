import pytest

from expense_mcp.config import Settings


def test_missing_settings_are_named():
    with pytest.raises(SystemExit, match="EXPENSES_DB, BACKUP_DIR"):
        Settings.from_env({"REFERENCE_PERSON_NAME": "Anna", "OTHER_PERSON_NAME": "Bruno"})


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
        Settings.from_env(env | wrong)
