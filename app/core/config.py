import pydantic
import pydantic_settings


class Settings(pydantic_settings.BaseSettings):
    app_name: str = "Saleor FastAPI Backend"
    app_version: str = "0.1.0"

    environment: str = "development"
    # 仅用于 SQL echo/开发日志；FastAPI 的 debug 固定关闭，避免泄露堆栈。
    debug: bool = True

    api_v1_prefix: str = "/api/v1"

    log_level: str = "INFO"

    # 订单支付超时与后台扫描间隔
    order_payment_timeout_minutes: int = pydantic.Field(default=30, ge=1)
    order_timeout_sweep_seconds: int = pydantic.Field(default=60, ge=1)

    # 密钥必须有环境变量提供，不给默认值
    jwt_secret_key: pydantic.SecretStr
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_user: str = "root"
    db_password: pydantic.SecretStr
    db_name: str = "saleor_backend"

    model_config = pydantic_settings.SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )


settings = Settings()