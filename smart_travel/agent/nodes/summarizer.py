"""
agent/nodes/summarizer.py — 行程总结节点

职责：
  - 将 itinerary + total_cost + warnings 转换为用户可读的 Markdown 行程单
  - warnings 非空时在行程单顶部醒目展示
  - 把最终回答追加到 messages，供 API 层提取

写入 state 字段：messages, final_answer
"""
import json
import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from smart_travel.agent.state import AgentState
from smart_travel.prompts.summarizer import get_summarizer_prompt

logger = logging.getLogger(__name__)


def _get_llm():
    from langchain_openai import ChatOpenAI
    from smart_travel.config import settings

    return ChatOpenAI(
        model=settings.llm_model,
        openai_api_key=settings.llm_api_key,
        openai_api_base=settings.llm_api_base,
        temperature=0.3,        # 文案输出：允许适度创意但保持准确
        max_tokens=3000,
        timeout=60,
    )


def _build_data_message(state: AgentState) -> str:
    """将 state 中的行程数据序列化为供 LLM 阅读的 JSON 字符串。"""
    intent = state.get("intent") or {}
    payload = {
        "intent_summary": {
            "departure": intent.get("departure_city"),
            "destination": intent.get("destination_city"),
            "dates": f"{intent.get('start_date', '待定')} ~ {intent.get('end_date', '待定')}",
            "days": intent.get("num_days"),
            "budget": intent.get("budget_total"),
        },
        "itinerary": state.get("itinerary") or [],
        "total_cost": state.get("total_cost", 0),
        "warnings": [
            # 去掉 [阻塞]/[提示] 前缀，输出给用户时更友好
            w.replace("[阻塞] ", "⚠️ ").replace("[提示] ", "💡 ")
            for w in (state.get("warnings") or [])
        ],
    }
    return f"请根据以下行程数据生成行程单：\n\n```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```"


def summarizer_node(state: AgentState) -> dict:
    """
    行程总结节点。

    即使 plan_valid=False（超过重试次数被强制进入），
    也会生成行程单，同时在顶部显示警告提醒用户。
    """
    llm = _get_llm()
    warnings = state.get("warnings") or []
    system_prompt = get_summarizer_prompt(warnings)

    data_message = _build_data_message(state)

    logger.info(
        "summarizer: generating itinerary for %d days, %d warnings",
        len(state.get("itinerary") or []),
        len(warnings),
    )

    response = llm.invoke([
        SystemMessage(content=system_prompt),
        HumanMessage(content=data_message),
    ])

    final_answer: str = response.content

    return {
        "messages": [AIMessage(content=final_answer)],
        "final_answer": final_answer,
    }
