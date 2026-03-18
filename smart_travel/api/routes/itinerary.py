"""
api/routes/itinerary.py — 行程查询接口

端点：
  GET /itinerary/{session_id} — 获取该会话最近一次规划的完整结构化结果

设计说明：
  Agent 的最终输出保存在 AgentState 中，但 state 本身在每次 invoke 后就消失了。
  阶段三用一个简单的内存缓存（session_id → last_result）存储最近一次规划结果。
  阶段四可替换为数据库持久化（表 itinerary_results）。
"""
import logging
from typing import Optional

from fastapi import APIRouter

from smart_travel.api.exceptions import SessionNotFoundError
from smart_travel.api.schemas import ItineraryResponse
from smart_travel.memory.conversation import session_manager

logger = logging.getLogger(__name__)
router = APIRouter(tags=["行程"])

# 内存缓存：session_id → 最近一次 Agent 完整 state 的关键字段
# 由 chat 路由在 Agent 完成后写入
_itinerary_cache: dict[str, dict] = {}


def save_itinerary_result(session_id: str, result: dict) -> None:
    """
    由 chat 路由调用，在 Agent 完成后缓存关键结果。

    Args:
        session_id: 会话 ID
        result:     agent_app.ainvoke() 的完整返回 state
    """
    _itinerary_cache[session_id] = {
        "final_answer": result.get("final_answer", ""),
        "itinerary":    result.get("itinerary", []),
        "total_cost":   result.get("total_cost", 0.0),
        "warnings":     result.get("warnings", []),
    }
    logger.debug("itinerary cached for session %s", session_id)


def clear_itinerary_cache(session_id: str) -> None:
    """会话被删除时同步清除缓存。"""
    _itinerary_cache.pop(session_id, None)


@router.get(
    "/itinerary/{session_id}",
    response_model=ItineraryResponse,
    summary="获取最近一次规划的结构化行程",
)
async def get_itinerary(session_id: str) -> ItineraryResponse:
    """
    返回该会话最近一次 Agent 规划的完整结果。

    - `final_answer`: Markdown 格式的行程单全文
    - `itinerary`:    按天结构化的行程数据（JSON）
    - `total_cost`:   估算总费用（元）
    - `warnings`:     评估器产生的警告列表
    - `turn_count`:   当前会话的对话轮数
    """
    if session_id not in _itinerary_cache:
        raise SessionNotFoundError(
            f"会话 {session_id!r} 暂无行程数据，请先发送规划请求"
        )

    cached = _itinerary_cache[session_id]
    memory = session_manager._sessions.get(session_id)

    return ItineraryResponse(
        session_id=session_id,
        final_answer=cached["final_answer"],
        itinerary=cached["itinerary"],
        total_cost=cached["total_cost"],
        warnings=cached["warnings"],
        turn_count=memory.turn_count() if memory else 0,
    )
