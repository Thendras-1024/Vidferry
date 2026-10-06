from flask import Flask
from psycopg_pool import PoolTimeout

from app.auth import middleware


def test_auth_middleware_returns_retryable_response_when_pool_is_exhausted(monkeypatch):
    app = Flask(__name__)
    app.config["AUTH_TEST_BYPASS"] = False

    def resolve_session(_token):
        raise PoolTimeout("pool exhausted")

    monkeypatch.setattr(middleware, "resolve_session", resolve_session)
    middleware.register_auth_middleware(app)

    @app.get("/protected")
    def protected():
        return {"ok": True}

    response = app.test_client().get("/protected", headers={"Cookie": "vidferry_session=test"})

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"
    assert response.get_json() == {
        "code": 503,
        "msg": "数据库暂时繁忙，请稍后重试",
        "data": {"errorCode": "DATABASE_BUSY"},
    }
