"""
agent/state.py — Agent 状态定义

AgentState 是整个 LangGraph 图的唯一数据载体。
所有节点函数的输入和输出都基于这个结构。

设计原则：
  - 每个字段都有明确的"写入方"：哪个节点负责写，哪些节点只读
  - Optional 字段表示"尚未产生"，节点不应假设它们已存在
  - messages 使用 add_messages reducer，保证多轮追加而非覆盖
  - 控制流字段（retry_count、plan_valid 等）由 evaluator 维护，
    graph.py 的路由函数只读取，不修改

字段写入责任表：
  ┌─────────────────────────┬──────────────────────────────────┐
  │ 字段                    │ 写入节点                          │
  ├─────────────────────────┼──────────────────────────────────┤
  │ messages                │ 所有节点（add_messages 追加）      │
  │ intent                  │ intent_parser                     │
  │ needs_clarification     │ intent_parser                     │
  │ clarification_question  │ intent_parser                     │
  │ tool_results            │ planner（经 ToolNode 填充）        │
  │ itinerary               │ planner                           │
  │ total_cost              │ evaluator                         │
  │ warnings                │ evaluator                         │
  │ plan_valid              │ evaluator                         │
  │ retry_count             │ evaluator                         │
  │ final_answer            │ summarizer                        │
  └─────────────────────────┴──────────────────────────────────┘
"""
from typing import Annotated, Optional
from typing_extensions import TypedDict

from langgraph.graph.message import add_messages


# ── 子结构 ────────────────────────────────────────────────────────────────────

class TravelIntent(TypedDict, total=False):
    """从用户输入中解析出的结构化旅行意图。

    total=False 表示所有字段都是可选的，因为 LLM 解析可能只提取到部分信息。
    路由逻辑会检查关键字段（departure_city、destination_city、start_date）
    是否存在，缺失时触发追问。
    """
    departure_city: str          # 出发城市，如"上海"
    destination_city: str        # 目的地城市，如"北京"
    start_date: str              # 出发日期，格式 YYYY-MM-DD
    end_date: str                # 返程日期，格式 YYYY-MM-DD
    num_days: int                # 行程天数（可从日期推算）
    budget_total: Optional[int]  # 总预算（元），None 表示用户未提及
    budget_hotel_per_night: Optional[int]  # 每晚住宿预算上限
    transport_preference: str    # "flight" | "train" | "any"
    hotel_feature: Optional[str] # 住宿特色关键词，如"停车"、"民宿"
    cuisine_preference: Optional[str]      # 菜系偏好，如"粤菜"
    attraction_types: list[str]  # 景点类型偏好，如 ["历史古迹", "商业街区"]
    num_travelers: int           # 出行人数，默认 1


class DayPlan(TypedDict, total=False):
    """单日行程计划。"""
    date: str                    # 日期，格式 YYYY-MM-DD
    transport: Optional[dict]    # 当日出行交通（第一天为出发交通）
    hotel: Optional[dict]        # 当晚住宿
    attractions: list[dict]      # 当日景点列表（含计划游览时间）
    restaurants: list[dict]      # 当日餐厅列表（含用餐时段）
    notes: str                   # 当日备注（如"建议早出发"）


# ── 主状态 ────────────────────────────────────────────────────────────────────

class AgentState(TypedDict):
    # ── 对话上下文 ─────────────────────────────────────────────────────────
    # add_messages reducer：每次节点返回 messages 时追加，而非覆盖
    # 这是多轮对话记忆的核心机制
    messages: Annotated[list, add_messages]

    # ── 意图解析结果（intent_parser 写入）──────────────────────────────────
    intent: Optional[TravelIntent]
    needs_clarification: bool       # True → graph 走 END，返回追问
    clarification_question: str     # 追问的具体文本

    # ── 工具调用原始结果（planner + ToolNode 填充）─────────────────────────
    # 保留原始工具结果，方便 evaluator 和 summarizer 引用细节
    tool_results: dict              # {"transport": [...], "hotels": [...], ...}

    # ── 规划输出（planner 写入）────────────────────────────────────────────
    itinerary: list[DayPlan]        # 按天的行程列表

    # ── 评估结果（evaluator 写入）──────────────────────────────────────────
    total_cost: float               # 估算总费用（元）
    warnings: list[str]             # 时序冲突、预算超标等警告
    plan_valid: bool                # True → 进入 summarizer；False → 重规划

    # ── 最终输出（summarizer 写入）─────────────────────────────────────────
    final_answer: str               # 面向用户的自然语言行程单

    # ── 控制流 ─────────────────────────────────────────────────────────────
    retry_count: int                # 当前重规划次数，evaluator 递增


# ── 状态初始化助手 ────────────────────────────────────────────────────────────

def initial_state(user_message: str, history: list[dict] | None = None) -> AgentState:
    """
    构造初始 AgentState，用于每轮对话的入口。

    Args:
        user_message: 用户当前输入
        history:      历史消息列表，格式为 [{"role": "user/assistant", "content": "..."}]

    用法：
        state = initial_state("我想从上海去北京玩三天")
        result = agent_app.invoke(state)
    """
    from langchain_core.messages import HumanMessage, AIMessage

    msgs = []
    for h in (history or []):
        if h.get("role") == "user":
            msgs.append(HumanMessage(content=h["content"]))
        elif h.get("role") == "assistant":
            msgs.append(AIMessage(content=h["content"]))
    msgs.append(HumanMessage(content=user_message))

    return AgentState(
        messages=msgs,
        intent=None,
        needs_clarification=False,
        clarification_question="",
        tool_results={},
        itinerary=[],
        total_cost=0.0,
        warnings=[],
        plan_valid=False,
        final_answer="",
        retry_count=0,
    )
