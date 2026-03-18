"""
api/routes/health.py — 健康检查与会话管理接口

端点：
  GET  /health              — 服务状态检查（数据库连通性 + 活跃会话数）
  GET  /session/{session_id}  — 查询会话是否存在
  DELETE /session/{session_id} — 清除会话历史（用户主动重置对话）
"""
import logging

from fastapi import APIRouter

from smart_travel.api.exceptions import SessionNotFoundError, DatabaseUnavailableError
from smart_travel.api.schemas import HealthResponse
from smart_travel.db.connection import check_connection
from smart_travel.memory.conversation import session_manager
from smart_travel import __version__

logger = logging.getLogger(__name__)
router = APIRouter(tags=["运维"])


@router.get("/health", response_model=HealthResponse, summary="健康检查")
async def health_check() -> HealthResponse:
    """
    检查服务整体健康状态。

    - db_connected: 数据库文件是否可访问且表结构完整
    - active_sessions: 当前内存中的活跃会话数
    """
    try:
        db_ok = check_connection()
    except RuntimeError as e:
        logger.error("health check: DB unavailable: %s", e)
        db_ok = False

    return HealthResponse(
        status="ok" if db_ok else "degraded",
        db_connected=db_ok,
        active_sessions=session_manager.active_count(),
        version=__version__,
    )


@router.get("/session/{session_id}", summary="查询会话状态")
async def get_session(session_id: str) -> dict:
    """
    检查会话是否存在，返回基本信息。
    不会创建新会话。
    """
    # 只查不创建：直接访问内部字典
    if session_id not in session_manager._sessions:
        raise SessionNotFoundError(f"会话 {session_id!r} 不存在")

    memory = session_manager._sessions[session_id]
    return {
        "session_id": session_id,
        "exists": True,
        "turn_count": memory.turn_count(),
    }


@router.delete("/session/{session_id}", summary="清除会话历史")
async def delete_session(session_id: str) -> dict:
    """
    删除指定会话的所有对话历史。
    用户主动开启新话题时调用，清除上一轮的对话上下文。
    """
    session_manager.delete(session_id)
    logger.info("session deleted: %s", session_id)
    return {"session_id": session_id, "deleted": True}
