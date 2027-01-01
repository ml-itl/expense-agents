from tests.fakes import GROCERIES, PAYBACK, PERSONAL, Chat


def test_card_of_personal_expense(env):
    phone = Chat(env, "other")
    phone.call("add_personal_expense", **PERSONAL)
    assert phone.cards == ["🔒 PERSONALE\n🎨 Hobby · Libreria\n16,98 EUR · 01/01/2027"]


def test_card_of_shared_expense(env):
    phone = Chat(env)
    phone.call("add_shared_expense", **GROCERIES)
    assert phone.cards == [
        "👥 CONDIVISA\n🛒 Supermercato · Eurospin\n"
        "42,50 EUR · 01/01/2027 · pagato da Anna\nAnna 27,19 / Bruno 15,31"
    ]


def test_card_of_settlement(env):
    phone = Chat(env)
    phone.call("add_settlement", **PAYBACK)
    assert phone.cards == ["🤝 RIMBORSO\nBruno → Anna\n1.100,00 EUR · 02/01/2027"]
