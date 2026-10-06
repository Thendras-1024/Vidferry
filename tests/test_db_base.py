from app.db import base


def test_postgres_pool_disables_prepared_statements_and_closes(monkeypatch):
    created = []

    class Pool:
        @staticmethod
        def check_connection(_connection):
            return None

        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.closed = False
            created.append(self)

        def close(self):
            self.closed = True

    monkeypatch.setattr(base, "DATABASE_URL", "postgresql://test")
    monkeypatch.setattr(base, "ConnectionPool", Pool)
    monkeypatch.setattr(base, "_database_pool", None)

    pool = base._postgres_pool()

    assert base._postgres_pool() is pool
    assert len(created) == 1
    assert pool.kwargs["kwargs"] == {
        "row_factory": base.tuple_row,
        "prepare_threshold": None,
    }
    assert pool.kwargs["open"] is True
    assert pool.kwargs["check"] is Pool.check_connection

    base.close_database_pool()

    assert pool.closed is True
    assert base._database_pool is None
