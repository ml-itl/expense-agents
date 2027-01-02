from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateTable

from expense_mcp.models import Base


def test_models_match_the_tables_of_the_old_bot(read):
    models = {
        str(CreateTable(table).compile(dialect=sqlite.dialect()))
        for table in Base.metadata.tables.values()
    }
    tables = {sql for (sql,) in read("SELECT sql FROM sqlite_master WHERE type = 'table'")}
    assert {" ".join(sql.split()) for sql in models} == {" ".join(sql.split()) for sql in tables}
