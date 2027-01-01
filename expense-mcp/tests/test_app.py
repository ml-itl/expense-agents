import pytest

from tests.fakes import PERSONAL, PROTOCOLS, Chat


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
