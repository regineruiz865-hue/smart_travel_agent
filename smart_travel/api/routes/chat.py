"""
api/routes/chat.py — 核心对话接口（SSE 流式）

端点：
  POST /chat  — 发送消息，Server-Sent Events 流式返回执行过程和最终行程

SSE 事件流设计（客户端按 event 字段区分）：
  node    — 节点执行进度    data: {node, status, summary}
  answer  — 行程单文本片段  data: 纯文本字符串
  done    — 对话结束信号    data: {session_id, turn, total_cost, has_warnings}
  error   — 错误信息        data: {code, message}

修复：统一使用一次 ainvoke，避免 Agent 执行两次。
通过线程池在后台运行同步 agent_app.stream()，边执行边推送进度，
执行完毕后直接从结果中提取 final_answer，无需二次调用。
"""
import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import AsyncGenerator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from smart_travel.agent.graph import agent_app
from smart_travel.agent.state import initial_state
from smart_travel.api.routes.itinerary import save_itinerary_result
from smart_travel.api.schemas import ChatRequest
from smart_travel.config import settings
from smart_travel.memory.conversation import session_manager
from smart_travel.memory.user_profile import get_intent_defaults, update_from_intent

logger = logging.getLogger(__name__)
router = APIRouter(tags=["对话"])

_AGENT_TIMEOUT_SECONDS = 180
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="agent")

_NODE_LABELS: dict[str, str] = {
    "intent_parser": "正在理解您的旅行需求…",
    "planner":       "正在规划行程…",
    "tools":         "正在查询数据…",
    "evaluator":     "正在验证行程…",
    "summarizer":    "正在生成行程单…",
}


def _sse(event: str, data: dict | str) -> str:
    payload = json.dumps(data, ensure_ascii=False) if isinstance(data, dict) else data
    return f"event: {event}\ndata: {payload}\n\n"


def _node_summary(node_name: str, output: dict) -> str:
    """从节点输出提取用户友好的进度描述。"""
    if node_name == "intent_parser":
        intent = output.get("intent") or {}
        if output.get("needs_clarification"):
            return "需要补充信息…"
        dest = intent.get("destination_city")
        days = intent.get("num_days")
        if dest and days:
            return f"已识别：{dest} · {days}天"
        return f"目的地：{dest}" if dest else _NODE_LABELS[node_name]

    if node_name == "tools":
        msgs = output.get("messages") or []
        return f"已完成 {len(msgs)} 项数据查询"

    if node_name == "evaluator":
        warnings = output.get("warnings") or []
        blocking = [w for w in warnings if "[阻塞]" in w]
        if blocking:
            return f"发现 {len(blocking)} 个问题，正在优化…"
        cost = output.get("total_cost", 0)
        return f"行程验证通过，费用约 ¥{cost:.0f}"

    return _NODE_LABELS.get(node_name, node_name)


def _run_agent_sync(state: dict) -> tuple[dict, list[tuple[str, dict]]]:
    """
    在线程池中同步运行 Agent，收集所有节点输出后返回。

    Returns:
        (final_state, node_events)
        final_state  — 最后一个节点的完整输出（含 final_answer）
        node_events  — [(node_name, node_output), ...] 按执行顺序
    """
    node_events: list[tuple[str, dict]] = []
    final_state: dict = {}

    for chunk in agent_app.stream(state):
        for node_name, node_output in chunk.items():
            node_events.append((node_name, node_output))
            # 合并到 final_state（后来的覆盖前面的同名字段）
            final_state.update(node_output)

    return final_state, node_events


async def _stream_agent(
    session_id: str,
    user_message: str,
    user_id: str | None,
) -> AsyncGenerator[str, None]:
    """
    核心生成器：运行 Agent，边执行边推送 SSE。

    设计：用 asyncio.get_event_loop().run_in_executor 在线程池中执行同步的
    agent_app.stream()，主事件循环不被阻塞，可同时处理其他请求。

    节点进度推送策略：
      Agent 在后台线程完成后，一次性将所有节点事件推出，
      然后再流式推送 final_answer。这保证了每个节点都能被客户端感知，
      同时避免跨线程的异步生成器复杂性。
    """
    # ── 1. 准备上下文 ────────────────────────────────────────────────────────
    memory = session_manager.get_or_create(session_id)
    history = memory.get_history()
    memory.add_user(user_message)

    if user_id:
        _defaults = get_intent_defaults(user_id)
        logger.debug("preference defaults for %s: %s", user_id, list(_defaults.keys()))

    state = initial_state(user_message=user_message, history=history)

    # ── 2. 推送"开始"信号，让前端立即有响应 ─────────────────────────────────
    yield _sse("node", {
        "node": "start",
        "status": "running",
        "summary": "正在启动规划流程…",
    })

    # ── 3. 在线程池中执行 Agent ──────────────────────────────────────────────
    loop = asyncio.get_event_loop()
    try:
        final_state, node_events = await asyncio.wait_for(
            loop.run_in_executor(_executor, _run_agent_sync, state),
            timeout=_AGENT_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        logger.error("agent timeout: session=%s after %ds", session_id, _AGENT_TIMEOUT_SECONDS)
        memory.add_assistant("（规划超时，请重试）")
        yield _sse("error", {"code": "AGENT_TIMEOUT",
                              "message": f"规划超时（{_AGENT_TIMEOUT_SECONDS}s），请稍后重试"})
        return
    except Exception as e:
        logger.error("agent error: session=%s %s", session_id, e, exc_info=True)
        memory.add_assistant("（规划出错，请重试）")
        yield _sse("error", {"code": "AGENT_ERROR", "message": "规划过程出现错误，请重试"})
        return

    # ── 4. 推送节点进度事件 ──────────────────────────────────────────────────
    for node_name, node_output in node_events:
        yield _sse("node", {
            "node": node_name,
            "status": "done",
            "summary": _node_summary(node_name, node_output),
        })
        await asyncio.sleep(0)   # 让出事件循环，确保每条 SSE 被及时 flush

    # ── 5. 流式推送最终行程单 ────────────────────────────────────────────────
    final_answer: str = final_state.get("final_answer", "")
    needs_clarification: bool = final_state.get("needs_clarification", False)

    if needs_clarification:
        # 追问场景：final_answer 为空，clarification_question 才是要回复的内容
        question = final_state.get("clarification_question", "请补充旅行需求信息")
        yield _sse("answer", question + "\n")
        memory.add_assistant(question)
    elif final_answer:
        # 正常场景：逐行推送，前端可逐步渲染 Markdown
        for line in final_answer.splitlines(keepends=True):
            yield _sse("answer", line)
            await asyncio.sleep(0.008)
        memory.add_assistant(final_answer)
    else:
        fallback = "抱歉，未能生成行程，请尝试更具体的描述，例如：\n「我想从上海去北京玩三天，预算3000元」"
        yield _sse("answer", fallback)
        memory.add_assistant(fallback)

    # ── 6. 缓存结果、更新用户偏好 ────────────────────────────────────────────
    save_itinerary_result(session_id, final_state)

    if user_id:
        intent = final_state.get("intent") or {}
        if intent.get("destination_city"):
            update_from_intent(user_id, intent)
            logger.debug("updated profile for user %s", user_id)

    # ── 7. done 事件 ─────────────────────────────────────────────────────────
    warnings: list = final_state.get("warnings", [])
    yield _sse("done", {
        "session_id": session_id,
        "turn": memory.turn_count(),
        "total_cost": round(final_state.get("total_cost", 0.0), 2),
        "has_warnings": any("[阻塞]" in w for w in warnings),
        "needs_clarification": needs_clarification,
    })


@router.post("/chat", summary="发送消息（SSE 流式响应）")
async def chat(req: ChatRequest) -> StreamingResponse:
    """
    主对话接口。以 Server-Sent Events 流式返回 Agent 执行过程和最终行程单。

    **SSE 事件类型：**
    - `node`   — 节点进度，data: `{node, status, summary}`
    - `answer` — 行程单文本，data: 字符串片段（逐行）
    - `done`   — 结束信号，data: `{session_id, turn, total_cost, has_warnings}`
    - `error`  — 错误，data: `{code, message}`

    **多轮对话：** 保持相同 `session_id` 即可延续上下文。
    """
    logger.info("chat: session=%s user=%s msg=%r",
                req.session_id, req.user_id, req.message[:60])
    return StreamingResponse(
        _stream_agent(req.session_id, req.message, req.user_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
