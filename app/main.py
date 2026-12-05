import asyncio
import contextlib
import logging

import fastapi
import fastapi.exceptions

import app.api.v1.router
import app.core.config
import app.core.exception_handlers
import app.core.exceptions
import app.core.logging
import app.core.middleware
import app.modules.orders.timeout

logger = logging.getLogger(__name__)


@contextlib.asynccontextmanager
async def lifespan(application: fastapi.FastAPI):
    # 测试环境不启动后台扫描，测试用例直接调用 cancel_expired_orders()。
    task: asyncio.Task | None = None
    if app.core.config.settings.environment != "test":
        task = asyncio.create_task(
            app.modules.orders.timeout.run_timeout_sweeper()
        )

    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


def create_application() -> fastapi.FastAPI:
    application = fastapi.FastAPI(
        title=app.core.config.settings.app_name,
        version=app.core.config.settings.app_version,
        lifespan=lifespan,
        # FastAPI 的 debug 会绕过统一异常处理器并返回 traceback；
        # settings.debug 仅用于 SQL echo/开发日志。
        debug=False,
        description="基于 FastAPI 的电商后端 API。",
    )

    # 注册异常处理
    app.core.exception_handlers.register_exception_handlers(application)

    # 注册中间件
    app.core.middleware.register_middlewares(application)

    # 注册 API 路由
    application.include_router(
        app.api.v1.router.api_router,
        prefix=app.core.config.settings.api_v1_prefix,
    )

    @application.get("/", summary="根路径")
    async def root():
        logger.info("Root endpoint accessed")

        return {
            "message": "欢迎使用 Saleor FastAPI Backend！",
        }

    return application


application = create_application()

# 初始化日志
app.core.logging.setup_logging(
    log_level=app.core.config.settings.log_level
)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(application, host="0.0.0.0", port=8000)