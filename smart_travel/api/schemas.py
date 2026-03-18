"""
api/schemas.py — API 层的请求 / 响应数据模型

所有进出 HTTP 接口的数据结构在此集中定义。
原则：
  - 请求模型做输入校验（字段类型、长度限制）
  - 响应模型做输出格式化（字段重命名、文档注释）
  - 不在这里放业务逻辑
"""
from typing import Optional
from pydantic import BaseModel, Field, field_validator


# ── 请求模型 ──────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    """POST /chat 的请求体。"""

    session_id: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="会话唯一标识，由客户端生成并维护（如 UUID）",
        examples=["user-abc-20240501"],
    )
    message: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="用户当前输入的消息",
        examples=["我想从上海去北京玩三天，预算3000元"],
    )
    user_id: Optional[str] = Field(
        default=None,
        max_length=128,
        description="用户 ID，用于加载/保存历史偏好；匿名用户可不传",
    )

    @field_validator("session_id", "message")
    @classmethod
    def strip_whitespace(cls, v: str) -> str:
        return v.strip()


class ClearSessionRequest(BaseModel):
    """DELETE /session/{session_id} 的请求体（可选扩展）。"""
    session_id: str


# ── SSE 事件模型 ──────────────────────────────────────────────────────────────

class SSEEvent(BaseModel):
    """
    Server-Sent Events 的单条事件结构。

    客户端通过 event 字段区分事件类型：
      - "node"    : Agent 某个节点执行完毕，携带中间状态（供调试/进度展示）
      - "answer"  : 最终行程单文本（流式逐 token 推送）
      - "done"    : 本轮对话结束信号
      - "error"   : 服务端错误
    """
    event: str
    data: dict | str


# ── 响应模型 ──────────────────────────────────────────────────────────────────

class NodeProgressEvent(BaseModel):
    """node 事件的 data 结构，供前端展示规划进度。"""
    node: str                    # 节点名称，如 "intent_parser"
    status: str                  # "running" | "done"
    summary: Optional[str] = None  # 简短的人类可读描述


class ChatDoneEvent(BaseModel):
    """done 事件的 data 结构。"""
    session_id: str
    turn: int                    # 本轮是第几轮对话
    total_cost: Optional[float] = None  # Agent 估算的总费用


class ErrorEvent(BaseModel):
    """error 事件的 data 结构。"""
    code: str                    # 错误码，如 "AGENT_TIMEOUT"
    message: str                 # 人类可读的错误描述


class HealthResponse(BaseModel):
    """GET /health 响应。"""
    status: str = "ok"
    db_connected: bool
    active_sessions: int
    version: str


class ItineraryResponse(BaseModel):
    """GET /itinerary/{session_id} 响应：返回最近一次规划的结构化结果。"""
    session_id: str
    final_answer: Optional[str] = None
    itinerary: list[dict] = Field(default_factory=list)
    total_cost: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    turn_count: int = 0
