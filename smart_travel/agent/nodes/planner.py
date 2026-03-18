"""
agent/nodes/planner.py — 行程规划节点

职责：
  - 将 LLM 与 ALL_TOOLS 绑定，让 LLM 自主决定调用哪些工具、调用几次
  - 处理 LangGraph ToolNode 的工具调用循环（invoke → tool_call → tool_result → invoke）
  - 从最终 LLM 响应中解析出 itinerary JSON
  - 重规划时注入上次的 warnings 作为修正上下文

写入 state 字段：messages, itinerary, tool_results
"""
import json
import logging
from typing import Any

from langchain_core.messages import SystemMessage, AIMessage, HumanMessage

from smart_travel.agent.state import AgentState, TravelIntent
from smart_travel.prompts.planner import PLANNER_SYSTEM, build_retry_prompt

logger = logging.getLogger(__name__)


def _get_llm_with_tools():
    """延迟初始化，绑定工具后返回。"""
    from langchain_openai import ChatOpenAI
    from smart_travel.config import settings
    from smart_travel.tools import ALL_TOOLS

    llm = ChatOpenAI(
        model=settings.llm_model,
        openai_api_key=settings.llm_api_key,
        openai_api_base=settings.llm_api_base,
        temperature=settings.llm_temperature,
        max_tokens=4096,
        timeout=120,
    )
    return llm.bind_tools(ALL_TOOLS)


def _build_context_message(intent: TravelIntent, retry_count: int, warnings: list[str]) -> str:
    """将 intent 转换为规划器可读的上下文描述。"""
    lines = ["## 用户旅行需求"]

    if intent.get("departure_city") and intent.get("destination_city"):
        lines.append(f"- 路线：{intent['departure_city']} → {intent['destination_city']}")
    elif intent.get("destination_city"):
        lines.append(f"- 目的地：{intent['destination_city']}")

    if intent.get("start_date"):
        end = intent.get("end_date", "")
        lines.append(f"- 日期：{intent['start_date']}" + (f" 至 {end}" if end else ""))
    if intent.get("num_days"):
        lines.append(f"- 天数：{intent['num_days']} 天")

    if intent.get("budget_total"):
        lines.append(f"- 总预算：¥{intent['budget_total']}")
    if intent.get("budget_hotel_per_night"):
        lines.append(f"- 住宿预算：¥{intent['budget_hotel_per_night']}/晚")

    pref = intent.get("transport_preference", "any")
    pref_label = {"flight": "仅航班", "train": "仅高铁/动车", "any": "不限"}.get(pref, pref)
    lines.append(f"- 交通偏好：{pref_label}")

    if intent.get("hotel_feature"):
        lines.append(f"- 住宿特色：{intent['hotel_feature']}")
    if intent.get("cuisine_preference"):
        lines.append(f"- 餐饮偏好：{intent['cuisine_preference']}")
    if intent.get("attraction_types"):
        lines.append(f"- 景点类型：{', '.join(intent['attraction_types'])}")
    if intent.get("num_travelers", 1) > 1:
        lines.append(f"- 出行人数：{intent['num_travelers']} 人")

    return "\n".join(lines)


def _extract_itinerary(content: str) -> list[dict]:
    """
    从 LLM 最终响应中提取 itinerary 列表。

    LLM 可能输出：
      1. 纯 JSON {"itinerary": [...]}
      2. Markdown 包裹的 JSON
      3. 只有 itinerary 数组 [...]
      4. 混合了说明文字的 JSON
    """
    text = content.strip()

    # 去除 Markdown code fence
    if "```" in text:
        import re
        match = re.search(r"```(?:json)?\s*([\s\S]+?)\s*```", text)
        if match:
            text = match.group(1).strip()

    try:
        data = json.loads(text)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("itinerary", [])
    except json.JSONDecodeError:
        pass

    # 尝试找到第一个 JSON 对象或数组
    import re
    json_match = re.search(r'(\{[\s\S]*\}|\[[\s\S]*\])', text)
    if json_match:
        try:
            data = json.loads(json_match.group(1))
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                return data.get("itinerary", [])
        except json.JSONDecodeError:
            pass

    logger.warning("planner: could not extract itinerary from response, returning empty")
    return []


def planner_node(state: AgentState) -> dict:
    """
    行程规划节点。

    LangGraph 的工具调用机制：
      此节点返回包含 tool_calls 的 AIMessage 后，
      LangGraph 自动路由到 ToolNode 执行工具，
      工具结果作为 ToolMessage 追加到 messages，
      然后 graph 再次调用此节点处理工具结果。
      循环直到 LLM 不再发出 tool_calls，输出最终文本。

    因此此节点会被调用多次（每轮工具循环调用一次）。
    """
    llm_with_tools = _get_llm_with_tools()
    intent: TravelIntent = state.get("intent") or {}
    retry_count: int = state.get("retry_count", 0)
    warnings: list[str] = state.get("warnings", [])

    # 选择 system prompt：首次规划 vs 重规划
    if retry_count > 0 and warnings:
        system_content = build_retry_prompt(warnings)
        logger.info("planner: retry #%d, fixing warnings: %s", retry_count, warnings)
    else:
        system_content = PLANNER_SYSTEM

    # 构造上下文消息（将 intent 转换为自然语言描述注入）
    context_text = _build_context_message(intent, retry_count, warnings)

    # 构建消息列表：system + 意图上下文 + 对话历史（含工具调用结果）
    messages_to_send = (
        [SystemMessage(content=system_content)]
        + [HumanMessage(content=context_text)]
        + state["messages"]
    )

    response = llm_with_tools.invoke(messages_to_send)

    # 如果 LLM 还有 tool_calls，直接返回——LangGraph 会路由到 ToolNode
    if hasattr(response, "tool_calls") and response.tool_calls:
        logger.debug("planner: LLM issued %d tool calls", len(response.tool_calls))
        return {"messages": [response]}

    # LLM 不再调用工具，说明规划完成——解析 itinerary
    itinerary = _extract_itinerary(response.content)
    logger.info("planner: extracted itinerary with %d days", len(itinerary))

    return {
        "messages": [response],
        "itinerary": itinerary,
    }
