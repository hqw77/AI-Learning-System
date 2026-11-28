"""FastAPI 应用入口.

装配顺序: lifespan(建连接池) -> CORS -> 路由 -> 全局异常处理.
service 层只抛自定义异常, 状态码与业务 code 的映射全部收在这一个文件;
兜底 handler 保证异常也返回带 code 的 JSON, 而不是裸的 "Internal Server Error"
(那种响应前端没法提示).
"""

from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.routes import health, knowledge, quiz, report, user
from app.core.config import get_settings
from app.core.db import close_mysql_pool, init_mysql
from app.core.exceptions import (
    AuthenticationError,
    ContentFilterError,
    KnowledgeBaseError,
    QuizGenerationError,
    ReportGenerationError,
)
from app.models.common import ApiResponse

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info("app_starting", host=settings.app_host, port=settings.app_port)
    # 建池失败就让启动失败: 带病启动只会在首个请求上暴露, 更难排查
    if settings.mysql_auto_init:
        await init_mysql()
    yield
    # yield 之后才是停机阶段: 必须等请求都结束再关池, 提前关会让在途请求拿到死连接
    await close_mysql_pool()
    logger.info("app_shutting_down")



# 用 lifespan 而不是已弃用的 @app.on_event: 建池/关池写在同一函数里, 不容易漏掉一边
app = FastAPI(
    title="AI 闯关学习系统",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS 全开: 本地前端与小程序真机调试来源不固定, 没做白名单.
# 已知限制: 部署到公网后任何站点都能跨域调用; 以后若改用 Cookie 鉴权, "*" 必须收紧.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 路由统一挂 /api/v1: 版本号留在路径里, 以后要挂 v2 不用改各 router 的 prefix
app.include_router(health.router, prefix="/api/v1")
app.include_router(quiz.router, prefix="/api/v1")
app.include_router(report.router, prefix="/api/v1")
app.include_router(user.router, prefix="/api/v1")
app.include_router(knowledge.router, prefix="/api/v1")


# 全局异常处理: service 层只抛类型(见 core/exceptions.py), 由这里翻成 (状态码, 业务 code).
# 没注册的类型会冒到下面的兜底 500/5000, 前端只能给通用提示, 所以新增异常时别忘了在这里补一条.
@app.exception_handler(AuthenticationError)
async def auth_error_handler(request: Request, exc: AuthenticationError):
    return JSONResponse(
        status_code=401,
        content=ApiResponse.error(code=4010, message=str(exc)).model_dump(),
    )


@app.exception_handler(ContentFilterError)
async def content_filter_handler(request: Request, exc: ContentFilterError):
    return JSONResponse(
        status_code=400,
        content=ApiResponse.error(code=4000, message=str(exc)).model_dump(),
    )


@app.exception_handler(QuizGenerationError)
async def quiz_error_handler(request: Request, exc: QuizGenerationError):
    return JSONResponse(
        status_code=500,
        content=ApiResponse.error(code=5001, message=str(exc)).model_dump(),
    )


@app.exception_handler(ReportGenerationError)
async def report_error_handler(request: Request, exc: ReportGenerationError):
    return JSONResponse(
        status_code=500,
        content=ApiResponse.error(code=5002, message=str(exc)).model_dump(),
    )


@app.exception_handler(KnowledgeBaseError)
async def knowledge_base_error_handler(request: Request, exc: KnowledgeBaseError):
    return JSONResponse(
        status_code=400,
        content=ApiResponse.error(code=4001, message=str(exc)).model_dump(),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """兜底: 未预期异常也返回带 code 的 500, 并记完整堆栈(path/method)便于排查. """
    logger.error(
        "unhandled_exception",
        path=request.url.path,
        method=request.method,
        error=str(exc),
        exc_info=True,
    )
    return JSONResponse(
        status_code=500,
        content=ApiResponse.error(code=5000, message="服务器内部错误，请稍后重试").model_dump(),
    )


if __name__ == "__main__":
    # 直接 python app/main.py 起服务时走这里; reload 只在传字符串导入路径时生效
    import uvicorn

    settings = get_settings()
    # app_debug 同时控制 reload: 生产环境务必在 .env 里关掉
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.app_debug,
    )
