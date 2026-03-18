"""
agent/nodes/intent_parser.py — 意图解析节点

职责：
  - 从对话历史中提取结构化 TravelIntent
  - 关键字段缺失时设置 needs_clarification=True 并生成追问
  - JSON 解析失败时降级处理，不抛出异常

写入 state 字段：intent, needs_clarification, clarification_question, messages
"""
import json
import logging
from datetime import date

from langchain_core.messages import AIMessage, SystemMessage

from smart_travel.agent.state import AgentState, TravelIntent
from smart_travel.prompts.intent import INTENT_SYSTEM, INTENT_FALLBACK_QUESTION

logger = logging.getLogger(__name__)


def _get_llm():
    """延迟初始化 LLM，避免模块导入时就读取配置（方便测试时 mock）。"""
    from langchain_openai import ChatOpenAI
    from smart_travel.config import settings

    return ChatOpenAI(
        model=settings.llm_model,
        openai_api_key=settings.llm_api_key,
        openai_api_base=settings.llm_api_base,
        temperature=0,          # 解析任务：确定性优先，temperature=0
        max_tokens=512,
        timeout=30,
    )


def _inject_today(system_prompt: str) -> str:
    """在 system prompt 末尾注入今天的日期，帮助 LLM 处理相对日期。"""
    today = date.today().strftime("%Y-%m-%d")
    return system_prompt + f"\n\n[今天是 {today}]"


def _parse_response(raw: str) -> dict:
    """
    解析 LLM 返回的 JSON 字符串。

    处理常见的 LLM 输出问题：
      - 包含 ```json ... ``` Markdown 包裹
      - 首尾有多余空白
      - 包含 BOM 或其他不可见字符
    """
    # 去除 Markdown code fence
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        # 去掉第一行（```json 或 ```）和最后一行（```）
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    return json.loads(text.strip())


def _build_intent(data: dict) -> TravelIntent:
    """从解析后的字典构造 TravelIntent，只保留已知字段。"""
    known_fields = {
        "departure_city", "destination_city", "start_date", "end_date",
        "num_days", "budget_total", "budget_hotel_per_night",
        "transport_preference", "hotel_feature", "cuisine_preference",
        "attraction_types", "num_travelers",
    }
    intent: TravelIntent = {}
    for field in known_fields:
        if field in data:
            intent[field] = data[field]  # type: ignore[literal-required]

    # 默认值补全
    intent.setdefault("transport_preference", "any")
    intent.setdefault("attraction_types", [])
    intent.setdefault("num_travelers", 1)

    # 从 start_date/end_date 推算 num_days（如果 LLM 没算）
    if "num_days" not in intent and intent.get("start_date") and intent.get("end_date"):
        try:
            from datetime import datetime
            d1 = datetime.strptime(intent["start_date"], "%Y-%m-%d")
            d2 = datetime.strptime(intent["end_date"], "%Y-%m-%d")
            intent["num_days"] = (d2 - d1).days + 1
        except ValueError:
            pass

    return intent


def intent_parser_node(state: AgentState) -> dict:
    """
    意图解析节点。

    Returns:
        包含以下键的字典（LangGraph 会将其 merge 进 AgentState）：
          - messages: [AIMessage]  （追加到对话历史）
          - intent
          - needs_clarification
          - clarification_question
    """
    llm = _get_llm()
    system = _inject_today(INTENT_SYSTEM)

    try:
        response = llm.invoke(
            [SystemMessage(content=system)] + state["messages"]
        )
        data = _parse_response(response.content)

        needs_clarification: bool = data.get("needs_clarification", False)
        clarification_question: str = data.get("clarification_question", "")
        intent = _build_intent(data)

        # 如果需要追问，把追问内容作为 AIMessage 追加到消息历史
        ai_msg = AIMessage(content=clarification_question) if needs_clarification else AIMessage(content="")

        logger.debug(
            "intent_parser: destination=%s, needs_clarification=%s",
            intent.get("destination_city"),
            needs_clarification,
        )

        return {
            "messages": [ai_msg] if needs_clarification else [],
            "intent": intent,
            "needs_clarification": needs_clarification,
            "clarification_question": clarification_question,
        }

    except json.JSONDecodeError as e:
        # JSON 解析失败：LLM 输出了非 JSON 内容，触发降级追问
        logger.warning("intent_parser JSON decode error: %s", e)
        fallback_msg = AIMessage(content=INTENT_FALLBACK_QUESTION)
        return {
            "messages": [fallback_msg],
            "intent": None,
            "needs_clarification": True,
            "clarification_question": INTENT_FALLBACK_QUESTION,
        }

    except Exception as e:
        # 其他异常（网络超时等）：同样降级，不崩溃
        logger.error("intent_parser unexpected error: %s", e, exc_info=True)
        fallback_msg = AIMessage(content=INTENT_FALLBACK_QUESTION)
        return {
            "messages": [fallback_msg],
            "intent": None,
            "needs_clarification": True,
            "clarification_question": INTENT_FALLBACK_QUESTION,
        }
