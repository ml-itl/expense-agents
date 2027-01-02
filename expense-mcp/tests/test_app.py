import pytest

from tests.fakes import PERSONAL, PROTOCOLS, Chat


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_address_serves_the_tools(env, url, read, protocol):
    remote = Chat(env, protocol=protocol, url=url)
    assert set(remote.list_tools()) == set(Chat(env).list_tools())
    assert remote.call("add_expense", **PERSONAL) == "Saved."
    assert len(remote.cards) == 1
    assert read("SELECT description FROM expenses") == [("Libreria",)]
