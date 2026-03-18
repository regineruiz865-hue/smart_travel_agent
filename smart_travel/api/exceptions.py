"""
api/exceptions.py — 自定义异常 + 统一错误处理

设计思路：
  - 业务异常用具名异常类，便于在路由里精确捕获
  - FastAPI 的 exception_handler 把所有异常统一格式化成 JSON 响应
  - Agent 内部异常不直接暴露给客户端，只返回友好提示 + 错误码
"""
import logging
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


# ── 业务异常 ──────────────────────────────────────────────────────────────────

class SmartTravelError(Exception):
    """所有业务异常的基类。"""
    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class SessionNotFoundError(SmartTravelError):
    status_code = 404
    error_code = "SESSION_NOT_FOUND"


class AgentTimeoutError(SmartTravelError):
    status_code = 504
    error_code = "AGENT_TIMEOUT"


class AgentInvocationError(SmartTravelError):
    status_code = 500
    error_code = "AGENT_ERROR"


class DatabaseUnavailableError(SmartTravelError):
    status_code = 503
    error_code = "DB_UNAVAILABLE"


class InvalidRequestError(SmartTravelError):
    status_code = 400
    error_code = "INVALID_REQUEST"


# ── 注册到 FastAPI ─────────────────────────────────────────────────────────────

def register_exception_handlers(app: FastAPI) -> None:
    """在 app 上注册全局异常处理器，统一返回格式。"""

    @app.exception_handler(SmartTravelError)
    async def smart_travel_error_handler(
        request: Request, exc: SmartTravelError
    ) -> JSONResponse:
        logger.warning(
            "SmartTravelError [%s]: %s | path=%s",
            exc.error_code, exc.message, request.url.path,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.error_code, "message": exc.message},
        )

    @app.exception_handler(Exception)
    async def generic_error_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.error(
            "Unhandled exception | path=%s | %s: %s",
            request.url.path, type(exc).__name__, exc,
            exc_info=True,
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": "INTERNAL_ERROR",
                "message": "服务器内部错误，请稍后重试",
            },
        )
