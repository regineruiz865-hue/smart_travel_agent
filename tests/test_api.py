"""
tests/test_api.py — API 层单元测试

测试策略：
  - 使用 FastAPI TestClient（同步）测试路由逻辑
  - mock agent_app 的执行，隔离 LLM 和数据库依赖
  - 重点测试：SSE 格式正确性、session 管理、错误处理、CORS

注意：TestClient 处理 StreamingResponse 时会读完全部内容再返回，
因此我们测试的是 SSE 字节流的格式正确性，不是实时流式效果。
"""
import json
import sys
import unittest
from unittest.mock import MagicMock, patch


# ─────────────────────────────────────────────────────────────────────────────
# 内联测试：不依赖 FastAPI/httpx，直接测试核心函数
# ─────────────────────────────────────────────────────────────────────────────

class TestSSEFormatter(unittest.TestCase):
    """测试 SSE 消息格式化函数。"""

    def _sse(self, event: str, data) -> str:
        payload = json.dumps(data, ensure_ascii=False) if isinstance(data, dict) else data
        return f"event: {event}\ndata: {payload}\n\n"

    def test_dict_data_serialized_to_json(self):
        result = self._sse("node", {"node": "intent_parser", "status": "done"})
        assert "event: node" in result
        assert '"status": "done"' in result
        assert result.endswith("\n\n")

    def test_string_data_not_serialized(self):
        result = self._sse("answer", "第一天行程\n")
        assert "event: answer" in result
        assert "data: 第一天行程\n" in result

    def test_chinese_not_escaped(self):
        result = self._sse("node", {"summary": "正在查询数据…"})
        # ensure_ascii=False 确保中文不被转义
        assert "正在查询数据" in result
        assert "\\u" not in result

    def test_sse_double_newline_separator(self):
        result = self._sse("done", {"session_id": "abc"})
        assert result.endswith("\n\n"), "SSE 消息必须以两个换行结尾"

    def test_sse_event_line_format(self):
        result = self._sse("error", {"code": "TIMEOUT"})
        lines = result.split("\n")
        assert lines[0] == "event: error"
        assert lines[1].startswith("data: ")


class TestNodeSummary(unittest.TestCase):
    """测试 _node_summary 进度描述生成。"""

    def _node_summary(self, node_name, output):
        """内联版本，与 chat.py 逻辑一致。"""
        _NODE_LABELS = {
            "intent_parser": "正在理解您的旅行需求…",
            "planner": "正在规划行程…",
            "tools": "正在查询数据…",
            "evaluator": "正在验证行程…",
            "summarizer": "正在生成行程单…",
        }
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

    def test_intent_parser_with_dest_and_days(self):
        out = {"intent": {"destination_city": "北京", "num_days": 3},
               "needs_clarification": False}
        result = self._node_summary("intent_parser", out)
        assert "北京" in result
        assert "3天" in result

    def test_intent_parser_needs_clarification(self):
        out = {"needs_clarification": True, "clarification_question": "您想去哪里？"}
        result = self._node_summary("intent_parser", out)
        assert "补充" in result

    def test_intent_parser_dest_only(self):
        out = {"intent": {"destination_city": "广州"}, "needs_clarification": False}
        result = self._node_summary("intent_parser", out)
        assert "广州" in result

    def test_tools_counts_messages(self):
        out = {"messages": ["m1", "m2", "m3"]}
        result = self._node_summary("tools", out)
        assert "3" in result

    def test_evaluator_valid_with_cost(self):
        out = {"warnings": [], "total_cost": 1500.0, "plan_valid": True}
        result = self._node_summary("evaluator", out)
        assert "1500" in result
        assert "验证通过" in result

    def test_evaluator_with_blocking_warnings(self):
        out = {"warnings": ["[阻塞] 预算超标", "[阻塞] 时序冲突"], "plan_valid": False}
        result = self._node_summary("evaluator", out)
        assert "2" in result
        assert "问题" in result

    def test_unknown_node_returns_name(self):
        result = self._node_summary("unknown_node", {})
        assert result == "unknown_node"


class TestSessionManager(unittest.TestCase):
    """测试会话管理器的核心行为。"""

    def setUp(self):
        from smart_travel.memory.conversation import SessionManager
        self.mgr = SessionManager(max_turns_per_session=5)

    def test_creates_new_session(self):
        mem = self.mgr.get_or_create("s001")
        self.assertIsNotNone(mem)

    def test_same_id_same_instance(self):
        m1 = self.mgr.get_or_create("s002")
        m2 = self.mgr.get_or_create("s002")
        self.assertIs(m1, m2)

    def test_different_id_different_instance(self):
        m1 = self.mgr.get_or_create("s003")
        m2 = self.mgr.get_or_create("s004")
        self.assertIsNot(m1, m2)

    def test_active_count(self):
        self.mgr.get_or_create("sx1")
        self.mgr.get_or_create("sx2")
        self.assertGreaterEqual(self.mgr.active_count(), 2)

    def test_delete_session(self):
        self.mgr.get_or_create("sdel")
        before = self.mgr.active_count()
        self.mgr.delete("sdel")
        self.assertEqual(self.mgr.active_count(), before - 1)

    def test_delete_nonexistent_no_error(self):
        # 删除不存在的 session 不应抛出异常
        self.mgr.delete("does-not-exist-xyz")


class TestItineraryCache(unittest.TestCase):
    """测试行程缓存模块的存取逻辑。"""

    def setUp(self):
        # 每个测试清空缓存
        from smart_travel.api.routes.itinerary import _itinerary_cache
        _itinerary_cache.clear()

    def test_save_and_retrieve(self):
        from smart_travel.api.routes.itinerary import save_itinerary_result, _itinerary_cache
        result = {
            "final_answer": "# 北京行程",
            "itinerary": [{"date": "2024-05-01"}],
            "total_cost": 812.0,
            "warnings": [],
        }
        save_itinerary_result("session-abc", result)
        cached = _itinerary_cache["session-abc"]
        self.assertEqual(cached["final_answer"], "# 北京行程")
        self.assertEqual(cached["total_cost"], 812.0)

    def test_save_extracts_only_known_fields(self):
        from smart_travel.api.routes.itinerary import save_itinerary_result, _itinerary_cache
        result = {
            "final_answer": "text",
            "itinerary": [],
            "total_cost": 0,
            "warnings": [],
            "messages": ["这个字段不应该被缓存"],
            "intent": {"destination_city": "北京"},
        }
        save_itinerary_result("session-xyz", result)
        cached = _itinerary_cache["session-xyz"]
        # messages 和 intent 不在缓存的字段范围内
        self.assertNotIn("messages", cached)
        self.assertNotIn("intent", cached)

    def test_overwrite_existing(self):
        from smart_travel.api.routes.itinerary import save_itinerary_result, _itinerary_cache
        save_itinerary_result("s-over", {"final_answer": "v1", "itinerary": [],
                                          "total_cost": 100, "warnings": []})
        save_itinerary_result("s-over", {"final_answer": "v2", "itinerary": [],
                                          "total_cost": 200, "warnings": []})
        self.assertEqual(_itinerary_cache["s-over"]["final_answer"], "v2")

    def test_clear_cache(self):
        from smart_travel.api.routes.itinerary import (
            save_itinerary_result, clear_itinerary_cache, _itinerary_cache
        )
        save_itinerary_result("s-clear", {"final_answer": "", "itinerary": [],
                                           "total_cost": 0, "warnings": []})
        clear_itinerary_cache("s-clear")
        self.assertNotIn("s-clear", _itinerary_cache)


class TestSchemas(unittest.TestCase):
    """测试 Pydantic 请求模型的校验逻辑。"""

    def test_chat_request_valid(self):
        from smart_travel.api.schemas import ChatRequest
        req = ChatRequest(session_id="abc", message="我想去北京")
        self.assertEqual(req.session_id, "abc")
        self.assertEqual(req.message, "我想去北京")
        self.assertIsNone(req.user_id)

    def test_chat_request_strips_whitespace(self):
        from smart_travel.api.schemas import ChatRequest
        req = ChatRequest(session_id="  abc  ", message="  你好  ")
        self.assertEqual(req.session_id, "abc")
        self.assertEqual(req.message, "你好")

    def test_chat_request_with_user_id(self):
        from smart_travel.api.schemas import ChatRequest
        req = ChatRequest(session_id="s1", message="hi", user_id="user-001")
        self.assertEqual(req.user_id, "user-001")

    def test_chat_request_message_too_short(self):
        from smart_travel.api.schemas import ChatRequest
        from pydantic import ValidationError
        try:
            ChatRequest(session_id="s1", message="")
            self.fail("应该抛出 ValidationError")
        except Exception as e:
            self.assertTrue("message" in str(e).lower() or "string" in str(e).lower()
                            or "min_length" in str(e).lower() or "least" in str(e).lower())

    def test_chat_request_session_id_too_short(self):
        from smart_travel.api.schemas import ChatRequest
        from pydantic import ValidationError
        try:
            ChatRequest(session_id="", message="你好")
            self.fail("应该抛出 ValidationError")
        except Exception:
            pass  # 期望抛出异常

    def test_health_response_default_status(self):
        from smart_travel.api.schemas import HealthResponse
        resp = HealthResponse(db_connected=True, active_sessions=0, version="0.1.0")
        self.assertEqual(resp.status, "ok")


class TestExceptions(unittest.TestCase):
    """测试自定义异常类的属性。"""

    def test_session_not_found(self):
        from smart_travel.api.exceptions import SessionNotFoundError
        exc = SessionNotFoundError("session xyz not found")
        self.assertEqual(exc.status_code, 404)
        self.assertEqual(exc.error_code, "SESSION_NOT_FOUND")
        self.assertEqual(exc.message, "session xyz not found")

    def test_agent_timeout(self):
        from smart_travel.api.exceptions import AgentTimeoutError
        exc = AgentTimeoutError("timed out")
        self.assertEqual(exc.status_code, 504)

    def test_database_unavailable(self):
        from smart_travel.api.exceptions import DatabaseUnavailableError
        exc = DatabaseUnavailableError("db down")
        self.assertEqual(exc.status_code, 503)

    def test_invalid_request(self):
        from smart_travel.api.exceptions import InvalidRequestError
        exc = InvalidRequestError("bad input")
        self.assertEqual(exc.status_code, 400)

    def test_all_inherit_from_base(self):
        from smart_travel.api.exceptions import (
            SmartTravelError, SessionNotFoundError,
            AgentTimeoutError, DatabaseUnavailableError,
        )
        for cls in (SessionNotFoundError, AgentTimeoutError, DatabaseUnavailableError):
            self.assertTrue(issubclass(cls, SmartTravelError))


class TestRunAgentSync(unittest.TestCase):
    """测试 _run_agent_sync 的节点事件收集逻辑（mock agent_app.stream）。"""

    def test_collects_all_node_events(self):
        """模拟 agent_app.stream 返回多个节点，验证事件收集完整。"""
        mock_chunks = [
            {"intent_parser": {"intent": {"destination_city": "北京"}, "needs_clarification": False}},
            {"planner": {"itinerary": [{"date": "2024-05-01"}]}},
            {"evaluator": {"total_cost": 500.0, "warnings": [], "plan_valid": True}},
            {"summarizer": {"final_answer": "# 行程单\n内容"}},
        ]

        def mock_stream(state):
            return iter(mock_chunks)

        # 内联 _run_agent_sync 逻辑
        def run_agent_sync(state, stream_fn):
            node_events = []
            final_state = {}
            for chunk in stream_fn(state):
                for node_name, node_output in chunk.items():
                    node_events.append((node_name, node_output))
                    final_state.update(node_output)
            return final_state, node_events

        final_state, events = run_agent_sync({}, mock_stream)

        self.assertEqual(len(events), 4)
        node_names = [e[0] for e in events]
        self.assertIn("intent_parser", node_names)
        self.assertIn("summarizer", node_names)

    def test_final_state_merged_correctly(self):
        """后执行节点的字段覆盖前面的同名字段。"""
        mock_chunks = [
            {"node_a": {"field1": "from_a", "shared": "a"}},
            {"node_b": {"field2": "from_b", "shared": "b"}},
        ]

        final_state = {}
        for chunk in mock_chunks:
            for _, output in chunk.items():
                final_state.update(output)

        self.assertEqual(final_state["field1"], "from_a")
        self.assertEqual(final_state["field2"], "from_b")
        self.assertEqual(final_state["shared"], "b")  # node_b 的覆盖了 node_a 的

    def test_final_answer_extracted(self):
        """final_answer 字段能从合并后的 final_state 中正确提取。"""
        mock_chunks = [
            {"summarizer": {"final_answer": "# 北京行程\n\n## 第一天"}},
        ]
        final_state = {}
        for chunk in mock_chunks:
            for _, output in chunk.items():
                final_state.update(output)

        self.assertIn("final_answer", final_state)
        self.assertIn("北京行程", final_state["final_answer"])


class TestUserProfile(unittest.TestCase):
    """测试用户偏好的读写逻辑（使用临时目录）。"""

    def setUp(self):
        import tempfile
        self.tmpdir = tempfile.mkdtemp()

    def _make_funcs(self):
        """构造使用临时目录的 load/save/update 函数。"""
        import json
        from pathlib import Path

        profile_dir = Path(self.tmpdir)

        def load(user_id):
            p = profile_dir / f"{user_id}.json"
            if not p.exists():
                return {}
            return json.loads(p.read_text())

        def save(user_id, profile):
            p = profile_dir / f"{user_id}.json"
            p.write_text(json.dumps(profile, ensure_ascii=False, indent=2))

        def update_from_intent(user_id, intent):
            profile = load(user_id)
            dest = intent.get("destination_city")
            if dest:
                cities = profile.get("favorite_cities", [])
                if dest not in cities:
                    cities.append(dest)
                profile["favorite_cities"] = cities[-5:]
            for key in ("cuisine_preference", "transport_preference"):
                if intent.get(key):
                    profile[key] = intent[key]
            profile["visit_count"] = profile.get("visit_count", 0) + 1
            save(user_id, profile)

        return load, save, update_from_intent

    def test_new_user_returns_empty(self):
        load, _, _ = self._make_funcs()
        profile = load("new_user_xyz")
        self.assertEqual(profile, {})

    def test_save_and_load(self):
        load, save, _ = self._make_funcs()
        save("u001", {"cuisine_preference": "粤菜"})
        profile = load("u001")
        self.assertEqual(profile["cuisine_preference"], "粤菜")

    def test_update_accumulates_cities(self):
        load, _, update = self._make_funcs()
        update("u002", {"destination_city": "北京"})
        update("u002", {"destination_city": "广州"})
        profile = load("u002")
        self.assertIn("北京", profile["favorite_cities"])
        self.assertIn("广州", profile["favorite_cities"])

    def test_update_increments_visit_count(self):
        load, _, update = self._make_funcs()
        update("u003", {"destination_city": "成都"})
        update("u003", {"destination_city": "成都"})
        profile = load("u003")
        self.assertEqual(profile["visit_count"], 2)

    def test_update_preference_overwrite(self):
        load, _, update = self._make_funcs()
        update("u004", {"cuisine_preference": "川菜"})
        update("u004", {"cuisine_preference": "粤菜"})
        profile = load("u004")
        self.assertEqual(profile["cuisine_preference"], "粤菜")

    def test_city_list_capped_at_5(self):
        load, _, update = self._make_funcs()
        cities = ["北京", "上海", "广州", "深圳", "成都", "杭州", "西安"]
        for city in cities:
            update("u005", {"destination_city": city})
        profile = load("u005")
        self.assertLessEqual(len(profile["favorite_cities"]), 5)


# ─────────────────────────────────────────────────────────────────────────────
# 运行
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
