"""
memory/conversation.py — 多轮对话历史管理

职责：
  - 维护每个会话的对话历史（用于构造 initial_state 的 history 参数）
  - 窗口截断：保留最近 N 轮，避免超出 LLM 上下文窗口
  - 持久化接口：阶段二用内存存储，阶段三可替换为 Redis

设计说明：
  ConversationMemory 是 API 层的辅助工具，不是 AgentState 的一部分。
  它负责跨请求（跨 HTTP 调用）保存历史，而 AgentState.messages 只在
  单次 agent_app.invoke() 内部流转。
"""
from collections import deque
from dataclasses import dataclass, field
from typing import Literal


@dataclass
class ConversationMemory:
    """
    单会话的对话历史管理器。

    Args:
        max_turns: 保留的最大对话轮数（一问一答算一轮）。
                   超出后自动丢弃最早的轮次。
    """
    max_turns: int = 10
    _history: deque = field(default_factory=deque, init=False, repr=False)

    def __post_init__(self):
        # deque 的 maxlen 按消息条数计算（每轮=user+assistant 2条）
        self._history = deque(maxlen=self.max_turns * 2)

    def add_user(self, content: str) -> None:
        """记录用户消息。"""
        self._history.append({"role": "user", "content": content})

    def add_assistant(self, content: str) -> None:
        """记录助手回复。"""
        self._history.append({"role": "assistant", "content": content})

    def get_history(self) -> list[dict]:
        """
        返回对话历史列表，格式为 [{"role": "user/assistant", "content": "..."}]。
        直接传给 initial_state(history=...) 使用。
        """
        return list(self._history)

    def last_user_message(self) -> str | None:
        """返回最近一条用户消息，用于日志记录。"""
        for msg in reversed(self._history):
            if msg["role"] == "user":
                return msg["content"]
        return None

    def turn_count(self) -> int:
        """已完成的完整对话轮数（user+assistant 各一条算一轮）。"""
        return len(self._history) // 2

    def clear(self) -> None:
        """清空对话历史（新话题开始时调用）。"""
        self._history.clear()

    def is_empty(self) -> bool:
        return len(self._history) == 0


# ── 会话管理器 ────────────────────────────────────────────────────────────────

class SessionManager:
    """
    管理多个会话的 ConversationMemory。

    阶段二：内存字典存储（进程重启后丢失，适合开发/测试）
    阶段三：可替换为 Redis 后端（见 memory/redis_session.py）

    用法：
        manager = SessionManager()
        memory = manager.get_or_create("session-abc-123")
        memory.add_user("我想去北京")
        ...
    """

    def __init__(self, max_turns_per_session: int = 10):
        self._sessions: dict[str, ConversationMemory] = {}
        self._max_turns = max_turns_per_session

    def get_or_create(self, session_id: str) -> ConversationMemory:
        """获取已有会话，不存在则创建。"""
        if session_id not in self._sessions:
            self._sessions[session_id] = ConversationMemory(max_turns=self._max_turns)
        return self._sessions[session_id]

    def delete(self, session_id: str) -> None:
        """删除会话（用户主动清除历史时调用）。"""
        self._sessions.pop(session_id, None)

    def active_count(self) -> int:
        """当前活跃会话数（监控用）。"""
        return len(self._sessions)


# 全局单例（API 层直接 import 使用）
session_manager = SessionManager()
