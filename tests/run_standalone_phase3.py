"""
tests/run_standalone_phase3.py — 阶段三纯逻辑测试（无外部依赖）

测试覆盖：
  - SSE 格式化函数（_sse）
  - _node_summary 节点进度描述
  - _run_agent_sync 事件收集与 final_state 合并
  - ItineraryCache 存取与覆盖
  - SessionManager 多会话管理
  - Pydantic Schema 校验逻辑（内联重现）
  - 自定义异常类属性
  - UserProfile 读写与偏好累积

运行：
    python tests/run_standalone_phase3.py
"""
import json
import sys
import tempfile
import unittest
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path


# ─────────────────────────────────────────────────────────────────────────────
# 内联：_sse 格式化
# ─────────────────────────────────────────────────────────────────────────────

def _sse(event: str, data) -> str:
    payload = json.dumps(data, ensure_ascii=False) if isinstance(data, dict) else data
    return f"event: {event}\ndata: {payload}\n\n"


# ─────────────────────────────────────────────────────────────────────────────
# 内联：_node_summary
# ─────────────────────────────────────────────────────────────────────────────

_NODE_LABELS = {
    "intent_parser": "正在理解您的旅行需求…",
    "planner":       "正在规划行程…",
    "tools":         "正在查询数据…",
    "evaluator":     "正在验证行程…",
    "summarizer":    "正在生成行程单…",
}

def _node_summary(node_name: str, output: dict) -> str:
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


# ─────────────────────────────────────────────────────────────────────────────
# 内联：_run_agent_sync 逻辑
# ─────────────────────────────────────────────────────────────────────────────

def run_agent_sync(state: dict, stream_fn) -> tuple[dict, list]:
    node_events: list[tuple[str, dict]] = []
    final_state: dict = {}
    for chunk in stream_fn(state):
        for node_name, node_output in chunk.items():
            node_events.append((node_name, node_output))
            final_state.update(node_output)
    return final_state, node_events


# ─────────────────────────────────────────────────────────────────────────────
# 内联：itinerary cache
# ─────────────────────────────────────────────────────────────────────────────

_itinerary_cache: dict[str, dict] = {}

def save_itinerary_result(session_id: str, result: dict) -> None:
    _itinerary_cache[session_id] = {
        "final_answer": result.get("final_answer", ""),
        "itinerary":    result.get("itinerary", []),
        "total_cost":   result.get("total_cost", 0.0),
        "warnings":     result.get("warnings", []),
    }

def clear_itinerary_cache(session_id: str) -> None:
    _itinerary_cache.pop(session_id, None)


# ─────────────────────────────────────────────────────────────────────────────
# 内联：SessionManager + ConversationMemory
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ConversationMemory:
    max_turns: int = 10
    _history: deque = field(default_factory=deque, init=False)

    def __post_init__(self):
        self._history = deque(maxlen=self.max_turns * 2)

    def add_user(self, c): self._history.append({"role": "user", "content": c})
    def add_assistant(self, c): self._history.append({"role": "assistant", "content": c})
    def get_history(self): return list(self._history)
    def turn_count(self): return len(self._history) // 2
    def clear(self): self._history.clear()
    def is_empty(self): return len(self._history) == 0


class SessionManager:
    def __init__(self, max_turns=10):
        self._sessions: dict[str, ConversationMemory] = {}
        self._max_turns = max_turns

    def get_or_create(self, sid: str) -> ConversationMemory:
        if sid not in self._sessions:
            self._sessions[sid] = ConversationMemory(self._max_turns)
        return self._sessions[sid]

    def delete(self, sid: str) -> None:
        self._sessions.pop(sid, None)

    def active_count(self) -> int:
        return len(self._sessions)


# ─────────────────────────────────────────────────────────────────────────────
# 内联：自定义异常类
# ─────────────────────────────────────────────────────────────────────────────

class SmartTravelError(Exception):
    status_code = 500
    error_code = "INTERNAL_ERROR"
    def __init__(self, message):
        self.message = message
        super().__init__(message)

class SessionNotFoundError(SmartTravelError):
    status_code = 404; error_code = "SESSION_NOT_FOUND"

class AgentTimeoutError(SmartTravelError):
    status_code = 504; error_code = "AGENT_TIMEOUT"

class AgentInvocationError(SmartTravelError):
    status_code = 500; error_code = "AGENT_ERROR"

class DatabaseUnavailableError(SmartTravelError):
    status_code = 503; error_code = "DB_UNAVAILABLE"

class InvalidRequestError(SmartTravelError):
    status_code = 400; error_code = "INVALID_REQUEST"


# ─────────────────────────────────────────────────────────────────────────────
# 内联：UserProfile 逻辑
# ─────────────────────────────────────────────────────────────────────────────

def make_profile_funcs(profile_dir: Path):
    def load(user_id):
        p = profile_dir / f"{user_id}.json"
        if not p.exists(): return {}
        return json.loads(p.read_text(encoding="utf-8"))

    def save(user_id, profile):
        p = profile_dir / f"{user_id}.json"
        p.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")

    def update(user_id, intent):
        profile = load(user_id)
        dest = intent.get("destination_city")
        if dest:
            cities = profile.get("favorite_cities", [])
            if dest not in cities:
                cities.append(dest)
            profile["favorite_cities"] = cities[-5:]
        for key in ("cuisine_preference", "transport_preference", "hotel_feature"):
            if intent.get(key):
                profile[key] = intent[key]
        budget = intent.get("budget_total")
        days = intent.get("num_days", 1) or 1
        if budget:
            profile["typical_budget_per_day"] = budget // days
        profile["visit_count"] = profile.get("visit_count", 0) + 1
        save(user_id, profile)

    def get_defaults(user_id):
        profile = load(user_id)
        defaults = {}
        for key in ("cuisine_preference", "transport_preference", "hotel_feature"):
            if profile.get(key):
                defaults[key] = profile[key]
        return defaults

    return load, save, update, get_defaults


# ─────────────────────────────────────────────────────────────────────────────
# 测试用例
# ─────────────────────────────────────────────────────────────────────────────

class TestSSEFormatter(unittest.TestCase):

    def test_dict_serialized_to_json(self):
        r = _sse("node", {"node": "intent_parser", "status": "done"})
        self.assertIn("event: node", r)
        self.assertIn('"status": "done"', r)
        self.assertTrue(r.endswith("\n\n"))

    def test_string_data_not_re_serialized(self):
        r = _sse("answer", "第一天行程\n")
        self.assertIn("event: answer", r)
        self.assertIn("data: 第一天行程", r)

    def test_chinese_not_escaped(self):
        r = _sse("node", {"summary": "正在查询数据…"})
        self.assertIn("正在查询数据", r)
        self.assertNotIn("\\u", r)

    def test_always_ends_double_newline(self):
        for event, data in [("node", {"x": 1}), ("answer", "text"), ("done", {"y": 2})]:
            self.assertTrue(_sse(event, data).endswith("\n\n"))

    def test_event_line_first(self):
        r = _sse("error", {"code": "ERR"})
        self.assertTrue(r.startswith("event: error\n"))

    def test_data_line_second(self):
        r = _sse("done", {"session_id": "abc"})
        lines = r.split("\n")
        self.assertTrue(lines[1].startswith("data: "))

    def test_error_event(self):
        r = _sse("error", {"code": "TIMEOUT", "message": "超时"})
        self.assertIn("TIMEOUT", r)
        self.assertIn("超时", r)


class TestNodeSummary(unittest.TestCase):

    def test_intent_dest_and_days(self):
        out = {"intent": {"destination_city": "北京", "num_days": 3},
               "needs_clarification": False}
        r = _node_summary("intent_parser", out)
        self.assertIn("北京", r)
        self.assertIn("3天", r)

    def test_intent_clarification_needed(self):
        r = _node_summary("intent_parser", {"needs_clarification": True})
        self.assertIn("补充", r)

    def test_intent_dest_only(self):
        out = {"intent": {"destination_city": "广州"}, "needs_clarification": False}
        r = _node_summary("intent_parser", out)
        self.assertIn("广州", r)

    def test_intent_no_info_uses_label(self):
        r = _node_summary("intent_parser", {"intent": {}, "needs_clarification": False})
        self.assertEqual(r, _NODE_LABELS["intent_parser"])

    def test_tools_counts_messages(self):
        r = _node_summary("tools", {"messages": ["a", "b", "c"]})
        self.assertIn("3", r)

    def test_tools_empty_messages(self):
        r = _node_summary("tools", {"messages": []})
        self.assertIn("0", r)

    def test_evaluator_valid_with_cost(self):
        r = _node_summary("evaluator", {"warnings": [], "total_cost": 1500.0})
        self.assertIn("1500", r)
        self.assertIn("验证通过", r)

    def test_evaluator_blocking_warnings(self):
        r = _node_summary("evaluator", {
            "warnings": ["[阻塞] 超标", "[阻塞] 冲突"],
            "total_cost": 0,
        })
        self.assertIn("2", r)
        self.assertIn("问题", r)

    def test_evaluator_only_tip_warnings(self):
        # [提示] 不是阻塞，不触发"问题"描述
        r = _node_summary("evaluator", {
            "warnings": ["[提示] 时长不足"],
            "total_cost": 800.0,
        })
        self.assertIn("验证通过", r)

    def test_planner_uses_label(self):
        r = _node_summary("planner", {})
        self.assertEqual(r, _NODE_LABELS["planner"])

    def test_summarizer_uses_label(self):
        r = _node_summary("summarizer", {})
        self.assertEqual(r, _NODE_LABELS["summarizer"])

    def test_unknown_node_returns_name(self):
        r = _node_summary("my_custom_node", {})
        self.assertEqual(r, "my_custom_node")


class TestRunAgentSync(unittest.TestCase):

    def _mock_stream(self, chunks):
        def stream_fn(state):
            return iter(chunks)
        return stream_fn

    def test_collects_all_events(self):
        chunks = [
            {"intent_parser": {"intent": {"destination_city": "北京"}}},
            {"planner": {"itinerary": [{"date": "2024-05-01"}]}},
            {"evaluator": {"total_cost": 812.0, "warnings": [], "plan_valid": True}},
            {"summarizer": {"final_answer": "# 行程单"}},
        ]
        _, events = run_agent_sync({}, self._mock_stream(chunks))
        self.assertEqual(len(events), 4)
        names = [e[0] for e in events]
        self.assertEqual(names, ["intent_parser", "planner", "evaluator", "summarizer"])

    def test_final_state_merged(self):
        chunks = [
            {"a": {"field1": "from_a", "shared": "a"}},
            {"b": {"field2": "from_b", "shared": "b"}},
        ]
        final, _ = run_agent_sync({}, self._mock_stream(chunks))
        self.assertEqual(final["field1"], "from_a")
        self.assertEqual(final["field2"], "from_b")
        self.assertEqual(final["shared"], "b")  # later node wins

    def test_final_answer_extractable(self):
        chunks = [{"summarizer": {"final_answer": "# 北京行程\n内容"}}]
        final, _ = run_agent_sync({}, self._mock_stream(chunks))
        self.assertIn("final_answer", final)
        self.assertIn("北京行程", final["final_answer"])

    def test_empty_stream(self):
        final, events = run_agent_sync({}, self._mock_stream([]))
        self.assertEqual(events, [])
        self.assertEqual(final, {})

    def test_needs_clarification_flow(self):
        chunks = [
            {"intent_parser": {
                "needs_clarification": True,
                "clarification_question": "您想去哪里？",
                "intent": None,
            }}
        ]
        final, events = run_agent_sync({}, self._mock_stream(chunks))
        self.assertTrue(final.get("needs_clarification"))
        self.assertEqual(final.get("clarification_question"), "您想去哪里？")

    def test_tool_node_events_included(self):
        chunks = [
            {"planner": {"itinerary": []}},
            {"tools": {"messages": ["tool_result_1", "tool_result_2"]}},
            {"planner": {"itinerary": [{"date": "2024-05-01"}]}},  # second planner call
            {"evaluator": {"plan_valid": True, "total_cost": 500}},
            {"summarizer": {"final_answer": "行程"}},
        ]
        _, events = run_agent_sync({}, self._mock_stream(chunks))
        names = [e[0] for e in events]
        self.assertIn("tools", names)
        # planner 被调用了两次
        self.assertEqual(names.count("planner"), 2)


class TestItineraryCache(unittest.TestCase):

    def setUp(self):
        _itinerary_cache.clear()

    def test_save_and_get(self):
        save_itinerary_result("s001", {
            "final_answer": "# 北京行程",
            "itinerary": [{"date": "2024-05-01"}],
            "total_cost": 812.0,
            "warnings": [],
        })
        self.assertIn("s001", _itinerary_cache)
        self.assertEqual(_itinerary_cache["s001"]["final_answer"], "# 北京行程")
        self.assertAlmostEqual(_itinerary_cache["s001"]["total_cost"], 812.0)

    def test_only_known_fields_saved(self):
        save_itinerary_result("s002", {
            "final_answer": "text", "itinerary": [], "total_cost": 0, "warnings": [],
            "messages": ["这不该被缓存"],
            "intent": {"destination_city": "北京"},
        })
        cached = _itinerary_cache["s002"]
        self.assertNotIn("messages", cached)
        self.assertNotIn("intent", cached)

    def test_overwrite_same_session(self):
        save_itinerary_result("s003", {"final_answer": "v1", "itinerary": [],
                                        "total_cost": 100, "warnings": []})
        save_itinerary_result("s003", {"final_answer": "v2", "itinerary": [],
                                        "total_cost": 200, "warnings": []})
        self.assertEqual(_itinerary_cache["s003"]["final_answer"], "v2")
        self.assertAlmostEqual(_itinerary_cache["s003"]["total_cost"], 200.0)

    def test_clear_removes_entry(self):
        save_itinerary_result("s004", {"final_answer": "", "itinerary": [],
                                        "total_cost": 0, "warnings": []})
        clear_itinerary_cache("s004")
        self.assertNotIn("s004", _itinerary_cache)

    def test_clear_nonexistent_no_error(self):
        clear_itinerary_cache("does-not-exist-xyz")  # should not raise

    def test_warnings_preserved(self):
        save_itinerary_result("s005", {
            "final_answer": "", "itinerary": [], "total_cost": 0,
            "warnings": ["[阻塞] 预算超标", "[提示] 时长不足"],
        })
        self.assertEqual(len(_itinerary_cache["s005"]["warnings"]), 2)


class TestSessionManager(unittest.TestCase):

    def setUp(self):
        self.mgr = SessionManager(max_turns=5)

    def test_creates_new_session(self):
        mem = self.mgr.get_or_create("s001")
        self.assertIsNotNone(mem)

    def test_same_id_returns_same_instance(self):
        m1 = self.mgr.get_or_create("s002")
        m2 = self.mgr.get_or_create("s002")
        self.assertIs(m1, m2)

    def test_different_ids_different_instances(self):
        m1 = self.mgr.get_or_create("s003")
        m2 = self.mgr.get_or_create("s004")
        self.assertIsNot(m1, m2)

    def test_active_count_increments(self):
        before = self.mgr.active_count()
        self.mgr.get_or_create("new-session-x1")
        self.assertEqual(self.mgr.active_count(), before + 1)

    def test_delete_session(self):
        self.mgr.get_or_create("sdel")
        before = self.mgr.active_count()
        self.mgr.delete("sdel")
        self.assertEqual(self.mgr.active_count(), before - 1)

    def test_delete_nonexistent_no_error(self):
        self.mgr.delete("ghost-session-xyz")  # should not raise

    def test_session_accumulates_history(self):
        mem = self.mgr.get_or_create("s_hist")
        mem.add_user("你好")
        mem.add_assistant("您好！")
        mem.add_user("我想去北京")
        self.assertEqual(mem.turn_count(), 1)  # 只有一轮完整(user+assistant)，第三条还没回复

    def test_max_turns_respected(self):
        mgr = SessionManager(max_turns=2)
        mem = mgr.get_or_create("s_max")
        for i in range(5):
            mem.add_user(f"q{i}")
            mem.add_assistant(f"a{i}")
        history = mem.get_history()
        self.assertEqual(len(history), 4)  # max_turns=2 → 4条


class TestExceptions(unittest.TestCase):

    def test_session_not_found_attrs(self):
        e = SessionNotFoundError("not found")
        self.assertEqual(e.status_code, 404)
        self.assertEqual(e.error_code, "SESSION_NOT_FOUND")
        self.assertEqual(e.message, "not found")

    def test_agent_timeout_attrs(self):
        e = AgentTimeoutError("timeout")
        self.assertEqual(e.status_code, 504)
        self.assertEqual(e.error_code, "AGENT_TIMEOUT")

    def test_agent_invocation_error_attrs(self):
        e = AgentInvocationError("failed")
        self.assertEqual(e.status_code, 500)
        self.assertEqual(e.error_code, "AGENT_ERROR")

    def test_database_unavailable_attrs(self):
        e = DatabaseUnavailableError("db down")
        self.assertEqual(e.status_code, 503)
        self.assertEqual(e.error_code, "DB_UNAVAILABLE")

    def test_invalid_request_attrs(self):
        e = InvalidRequestError("bad input")
        self.assertEqual(e.status_code, 400)
        self.assertEqual(e.error_code, "INVALID_REQUEST")

    def test_all_inherit_base(self):
        for cls in (SessionNotFoundError, AgentTimeoutError,
                    AgentInvocationError, DatabaseUnavailableError, InvalidRequestError):
            self.assertTrue(issubclass(cls, SmartTravelError))

    def test_exception_message_accessible(self):
        e = SessionNotFoundError("会话 'abc' 不存在")
        self.assertIn("abc", e.message)
        self.assertIn("abc", str(e))


class TestUserProfile(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.load, self.save, self.update, self.get_defaults = \
            make_profile_funcs(Path(self.tmpdir))

    def test_new_user_empty(self):
        self.assertEqual(self.load("new_xyz"), {})

    def test_save_and_load(self):
        self.save("u001", {"cuisine_preference": "粤菜"})
        self.assertEqual(self.load("u001")["cuisine_preference"], "粤菜")

    def test_update_accumulates_cities(self):
        self.update("u002", {"destination_city": "北京"})
        self.update("u002", {"destination_city": "广州"})
        p = self.load("u002")
        self.assertIn("北京", p["favorite_cities"])
        self.assertIn("广州", p["favorite_cities"])

    def test_update_no_duplicate_city(self):
        self.update("u003", {"destination_city": "北京"})
        self.update("u003", {"destination_city": "北京"})
        p = self.load("u003")
        self.assertEqual(p["favorite_cities"].count("北京"), 1)

    def test_cities_capped_at_5(self):
        for city in ["北京", "上海", "广州", "深圳", "成都", "杭州", "西安"]:
            self.update("u004", {"destination_city": city})
        self.assertLessEqual(len(self.load("u004")["favorite_cities"]), 5)

    def test_visit_count_increments(self):
        self.update("u005", {"destination_city": "成都"})
        self.update("u005", {"destination_city": "成都"})
        self.assertEqual(self.load("u005")["visit_count"], 2)

    def test_preference_overwritten(self):
        self.update("u006", {"cuisine_preference": "川菜"})
        self.update("u006", {"cuisine_preference": "粤菜"})
        self.assertEqual(self.load("u006")["cuisine_preference"], "粤菜")

    def test_transport_preference_saved(self):
        self.update("u007", {"transport_preference": "train"})
        self.assertEqual(self.load("u007")["transport_preference"], "train")

    def test_budget_per_day_calculated(self):
        self.update("u008", {"budget_total": 3000, "num_days": 3})
        self.assertEqual(self.load("u008")["typical_budget_per_day"], 1000)

    def test_get_defaults_returns_preferences(self):
        self.update("u009", {"cuisine_preference": "粤菜", "transport_preference": "flight"})
        defaults = self.get_defaults("u009")
        self.assertEqual(defaults["cuisine_preference"], "粤菜")
        self.assertEqual(defaults["transport_preference"], "flight")

    def test_get_defaults_empty_for_new_user(self):
        defaults = self.get_defaults("brand-new-user-xyz")
        self.assertEqual(defaults, {})


class TestSchemas(unittest.TestCase):
    """测试 Pydantic 模型逻辑——通过直接 import smart_travel 包运行。"""

    def _try_import(self):
        try:
            from smart_travel.api.schemas import (
                ChatRequest, HealthResponse, ItineraryResponse
            )
            return ChatRequest, HealthResponse, ItineraryResponse
        except ImportError:
            return None, None, None

    def test_chat_request_valid(self):
        ChatRequest, _, _ = self._try_import()
        if ChatRequest is None:
            self.skipTest("pydantic not available")
        req = ChatRequest(session_id="abc", message="我想去北京")
        self.assertEqual(req.session_id, "abc")
        self.assertIsNone(req.user_id)

    def test_chat_request_strips_whitespace(self):
        ChatRequest, _, _ = self._try_import()
        if ChatRequest is None:
            self.skipTest("pydantic not available")
        req = ChatRequest(session_id="  abc  ", message="  你好  ")
        self.assertEqual(req.session_id, "abc")
        self.assertEqual(req.message, "你好")

    def test_health_response_default_ok(self):
        _, HealthResponse, _ = self._try_import()
        if HealthResponse is None:
            self.skipTest("pydantic not available")
        r = HealthResponse(db_connected=True, active_sessions=0, version="0.1.0")
        self.assertEqual(r.status, "ok")

    def test_itinerary_response_defaults(self):
        _, _, ItineraryResponse = self._try_import()
        if ItineraryResponse is None:
            self.skipTest("pydantic not available")
        r = ItineraryResponse(session_id="abc")
        self.assertEqual(r.itinerary, [])
        self.assertEqual(r.total_cost, 0.0)
        self.assertEqual(r.warnings, [])


class TestIntegration(unittest.TestCase):
    """端到端场景模拟（不调用 LLM，mock agent_app.stream）。"""

    def _full_flow(self, chunks, user_msg="我想去北京"):
        """模拟一次完整的 chat 请求处理流程。"""
        mgr = SessionManager()
        cache: dict[str, dict] = {}
        sse_events: list[dict] = []

        # 准备
        memory = mgr.get_or_create("test-session")
        memory.add_user(user_msg)

        # 运行 agent
        final_state, node_events = run_agent_sync({}, lambda s: iter(chunks))

        # 生成 SSE 事件流
        for node_name, node_output in node_events:
            sse_str = _sse("node", {
                "node": node_name,
                "status": "done",
                "summary": _node_summary(node_name, node_output),
            })
            sse_events.append({"raw": sse_str, "node": node_name})

        # final_answer SSE
        final_answer = final_state.get("final_answer", "")
        if final_answer:
            for line in final_answer.splitlines(keepends=True):
                sse_events.append({"raw": _sse("answer", line), "type": "answer"})
            memory.add_assistant(final_answer)

        # 缓存结果
        save_itinerary_result("test-session", final_state)

        # done 事件
        done_raw = _sse("done", {
            "session_id": "test-session",
            "turn": memory.turn_count(),
            "total_cost": final_state.get("total_cost", 0),
        })
        sse_events.append({"raw": done_raw, "type": "done"})

        return sse_events, final_state, memory

    def test_normal_flow_emits_all_event_types(self):
        chunks = [
            {"intent_parser": {"intent": {"destination_city": "北京", "num_days": 3},
                                "needs_clarification": False}},
            {"planner": {"itinerary": [{"date": "2024-05-01"}]}},
            {"evaluator": {"total_cost": 812.0, "warnings": [], "plan_valid": True}},
            {"summarizer": {"final_answer": "# 北京三日游\n\n## 第一天"}},
        ]
        events, final, memory = self._full_flow(chunks)

        event_types = set()
        for e in events:
            raw = e["raw"]
            if "event: node" in raw: event_types.add("node")
            if "event: answer" in raw: event_types.add("answer")
            if "event: done" in raw: event_types.add("done")

        self.assertIn("node", event_types)
        self.assertIn("answer", event_types)
        self.assertIn("done", event_types)

    def test_normal_flow_caches_result(self):
        _itinerary_cache.clear()
        chunks = [
            {"summarizer": {"final_answer": "# 行程", "total_cost": 500.0,
                             "itinerary": [], "warnings": []}},
        ]
        self._full_flow(chunks)
        self.assertIn("test-session", _itinerary_cache)

    def test_clarification_flow_no_final_answer(self):
        chunks = [
            {"intent_parser": {
                "needs_clarification": True,
                "clarification_question": "您想去哪里？",
                "intent": None,
            }}
        ]
        events, final, _ = self._full_flow(chunks, user_msg="帮我规划旅行")
        # 没有 answer 事件（clarification 走不同分支）
        answer_events = [e for e in events if "event: answer" in e["raw"]]
        # 在我们的简化模拟中，clarification 不产生 answer SSE（chat.py 里是独立分支）
        self.assertTrue(final.get("needs_clarification"))

    def test_all_node_progress_events_have_summary(self):
        chunks = [
            {"intent_parser": {"intent": {"destination_city": "上海"}, "needs_clarification": False}},
            {"planner": {"itinerary": []}},
            {"tools": {"messages": ["r1", "r2"]}},
            {"evaluator": {"total_cost": 300.0, "warnings": [], "plan_valid": True}},
            {"summarizer": {"final_answer": "行程"}},
        ]
        events, _, _ = self._full_flow(chunks)
        node_events = [e for e in events if e.get("node")]
        for e in node_events:
            data = json.loads(e["raw"].split("data: ")[1].strip())
            self.assertIn("summary", data)
            self.assertTrue(len(data["summary"]) > 0)


# ─────────────────────────────────────────────────────────────────────────────
# 运行
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    _itinerary_cache.clear()
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
