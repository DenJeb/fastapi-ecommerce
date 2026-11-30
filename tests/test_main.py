import fastapi.testclient
import pytest
import sqlalchemy.exc

import app.core.config
import app.db.dependencies
import app.main

client = fastapi.testclient.TestClient(app.main.application)


class _FailingSession:
    async def execute(self, *args, **kwargs):
        raise sqlalchemy.exc.SQLAlchemyError("database is down")

def test_root():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "message": "欢迎使用 Saleor FastAPI Backend！",
    }
    assert response.headers["X-Request-ID"]


def test_health_check():
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "OK",
        "database": "OK",
    }


def test_health_check_database_failure():
    app.main.application.dependency_overrides[
        app.db.dependencies.get_db_session
    ] = lambda: _FailingSession()

    try:
        response = client.get("/api/v1/health")
    finally:
        app.main.application.dependency_overrides.clear()

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "HTTP_ERROR"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]


def test_http_exception_handler():
    response = client.get("/does-not-exist")

    assert response.status_code == 404
    body = response.json()
    assert body["error"] == {
        "code": "HTTP_ERROR",
        "message": "资源不存在。",
        "details": None,
        "request_id": response.headers["X-Request-ID"],
    }


@pytest.mark.parametrize("debug_setting", [False, True])
def test_application_never_enables_fastapi_debug(
    monkeypatch, debug_setting
):
    monkeypatch.setattr(
        app.core.config.settings, "debug", debug_setting
    )
    application = app.main.create_application()

    @application.get("/test-unexpected")
    async def unexpected_error():
        raise RuntimeError("should-not-leak")

    with fastapi.testclient.TestClient(
        application, raise_server_exceptions=False
    ) as test_client:
        response = test_client.get("/test-unexpected")

    assert application.debug is False
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "should-not-leak" not in response.text
    assert "Traceback" not in response.text