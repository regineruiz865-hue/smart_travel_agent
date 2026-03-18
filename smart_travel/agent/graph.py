"""
agent/graph.py — LangGraph 图的组装与编译

职责：
  - 注册所有节点
  - 定义路由函数（纯逻辑，不含业务代码）
  - 编译并导出 agent_app 单例

图的拓扑结构：

  START
    │
    ▼
  intent_parser ──(needs_clarification=True)──► END
    │
    │ (needs_clarification=False)
    ▼
  planner ◄──────────────────────────────────────────────┐
    │                                                     │
    ▼                                                     │ (plan_valid=False
  tools  ←── LangGraph ToolNode，自动处理工具调用循环        │  && retry<max)
    │                                                     │
    ▼                                                     │
  evaluator ──(plan_valid=False && retry<max)────────────┘
    │
    │ (plan_valid=True OR retry>=max)
    ▼
  summarizer
    │
    ▼
   END

工具调用循环的实现：
  LangGraph 的 ToolNode 会自动处理 planner 输出的 AIMessage.tool_calls：
    1. planner 返回含 tool_calls 的 AIMessage → 路由到 tools
    2. ToolNode 执行工具，追加 ToolMessage 到 messages
    3. 路由回 planner（planner 看到 ToolMessage，继续推理）
    4. planner 不再发出 tool_calls → 路由到 evaluator
"""
import logging

from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode

from smart_travel.agent.state import AgentState
from smart_travel.agent.nodes import (
    intent_parser_node,
    planner_node,
    evaluator_node,
    summarizer_node,
)
from smart_travel.tools import ALL_TOOLS
from smart_travel.config import settings

logger = logging.getLogger(__name__)


# ── 路由函数 ──────────────────────────────────────────────────────────────────
# 路由函数只读取 state，不修改，不含业务逻辑

def _route_after_intent(state: AgentState) -> str:
    """
    意图解析后的路由：
      - 关键信息缺失 → END（返回追问给用户）
      - 解析成功      → planner（开始规划）
    """
    if state.get("needs_clarification"):
        logger.debug("routing: intent → END (needs clarification)")
        return "end"
    logger.debug("routing: intent → planner")
    return "planner"


def _route_after_planner(state: AgentState) -> str:
    """
    规划节点后的路由：
      - LLM 发出了工具调用 → tools（执行工具）
      - LLM 完成规划       → evaluator（校验行程）

    LangGraph 检查最后一条 message 是否包含 tool_calls。
    """
    messages = state.get("messages") or []
    if not messages:
        return "evaluator"

    last_message = messages[-1]
    # AIMessage 有 tool_calls 属性，且非空时，说明 LLM 还在调用工具
    tool_calls = getattr(last_message, "tool_calls", None)
    if tool_calls:
        logger.debug("routing: planner → tools (%d calls)", len(tool_calls))
        return "tools"

    logger.debug("routing: planner → evaluator")
    return "evaluator"


def _route_after_evaluator(state: AgentState) -> str:
    """
    评估节点后的路由：
      - 行程有效           → summarizer（生成最终行程单）
      - 行程有问题且可重试  → planner（重规划）
      - 超过最大重试次数   → summarizer（带警告输出）
    """
    plan_valid: bool = state.get("plan_valid", False)
    retry_count: int = state.get("retry_count", 0)

    if plan_valid:
        logger.debug("routing: evaluator → summarizer (plan valid)")
        return "summarizer"

    if retry_count < settings.max_retries:
        logger.info(
            "routing: evaluator → planner (retry %d/%d)",
            retry_count, settings.max_retries,
        )
        return "planner"

    logger.warning(
        "routing: evaluator → summarizer (max retries %d reached, forcing output)",
        settings.max_retries,
    )
    return "summarizer"


# ── 图的构建 ──────────────────────────────────────────────────────────────────

def build_graph() -> StateGraph:
    """
    构建并编译 LangGraph StateGraph。

    Returns:
        编译后的 CompiledGraph，可直接调用 .invoke() / .stream() / .ainvoke()
    """
    workflow = StateGraph(AgentState)

    # 注册节点
    workflow.add_node("intent_parser", intent_parser_node)
    workflow.add_node("planner", planner_node)
    workflow.add_node("tools", ToolNode(ALL_TOOLS))   # LangGraph 内置，自动处理 tool_calls
    workflow.add_node("evaluator", evaluator_node)
    workflow.add_node("summarizer", summarizer_node)

    # 入口
    workflow.set_entry_point("intent_parser")

    # 有条件的边
    workflow.add_conditional_edges(
        "intent_parser",
        _route_after_intent,
        {"end": END, "planner": "planner"},
    )
    workflow.add_conditional_edges(
        "planner",
        _route_after_planner,
        {"tools": "tools", "evaluator": "evaluator"},
    )
    workflow.add_conditional_edges(
        "evaluator",
        _route_after_evaluator,
        {"summarizer": "summarizer", "planner": "planner"},
    )

    # 无条件的边
    workflow.add_edge("tools", "planner")      # 工具结果返回给 planner 继续推理
    workflow.add_edge("summarizer", END)

    return workflow.compile()


# 全局单例：模块级别编译一次，后续 import 直接复用
# 避免在每次请求时重复编译（compile 有一定开销）
agent_app = build_graph()
