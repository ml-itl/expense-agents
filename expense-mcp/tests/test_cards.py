import pytest

from tests.fakes import GROCERIES, PAYBACK, PERSONAL, Chat


@pytest.mark.parametrize("payer", ["Anna", "Bruno"])
def test_card_of_personal_expense_says_whose_it_is(env, payer):
    phone = Chat(env)
    phone.call("add_expense", **PERSONAL | {"payer": payer})
    assert phone.cards == [f"🔒 PERSONALE di {payer}\n🎨 Hobby · Libreria\n16,98 EUR · 01/01/2027"]


@pytest.mark.parametrize("payer", ["Anna", "Bruno"])
def test_card_of_shared_expense(env, payer):
    phone = Chat(env)
    phone.call("add_expense", **GROCERIES | {"payer": payer})
    assert phone.cards == [
        "👥 CONDIVISA\n🛒 Supermercato · Eurospin\n"
        f"42,50 EUR · 01/01/2027 · pagato da {payer}\nAnna 27,19 / Bruno 15,31"
    ]


@pytest.mark.parametrize(("payer", "payee"), [("Anna", "Bruno"), ("Bruno", "Anna")])
def test_card_of_settlement(env, payer, payee):
    phone = Chat(env)
    phone.call("add_settlement", **PAYBACK | {"payer": payer})
    assert phone.cards == [f"🤝 RIMBORSO\n{payer} → {payee}\n1.100,00 EUR · 02/01/2027"]
