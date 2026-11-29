import app.db.session
import app.models  # noqa: F401  # 触发模型注册


def test_payment_tables_are_registered():
    assert "payments" in app.db.session.Base.metadata.tables