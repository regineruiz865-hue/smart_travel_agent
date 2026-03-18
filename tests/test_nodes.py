"""
tests/test_nodes.py — 节点函数单元测试

测试策略：
  - 所有 LLM 调用通过 unittest.mock.patch 替换为预设响应
  - evaluator_node 无 LLM 调用，直接测试逻辑
  - 每个测试覆盖一个行为点
  - 不测试 LLM 输出质量（那属于 prompt engineering 的范畴）

Mock 原则：
  patch 目标为节点模块内的 _get_llm 工厂函数，
  而不是全局的 langchain_openai.ChatOpenAI，
  避免影响其他模块的测试。
"""
import json
from unittest.mock import MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from smart_travel.agent.state import AgentState, initial_state
from smart_travel.agent.nodes.intent_parser import intent_parser_node
from smart_travel.agent.nodes.planner import planner_node, _extract_itinerary
from smart_travel.agent.nodes.evaluator import evaluator_node, _parse_time, _time_to_minutes
from smart_travel.agent.nodes.summarizer import summarizer_node


# ── 测试夹具 ──────────────────────────────────────────────────────────────────

def make_state(**overrides) -> AgentState:
    """构造测试用 AgentState，通过 overrides 覆盖默认值。"""
    base = AgentState(
        messages=[HumanMessage(content="我想从上海去北京玩三天")],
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
    base.update(overrides)
    return base


def mock_llm_response(content: str) -> MagicMock:
    """创建一个返回指定内容的 mock LLM 实例。"""
    mock_llm = MagicMock()
    mock_response = MagicMock()
    mock_response.content = content
    mock_response.tool_calls = []       # 默认无工具调用
    mock_llm.invoke.return_value = mock_response
    mock_llm.bind_tools.return_value = mock_llm
    return mock_llm


# ── intent_parser_node ────────────────────────────────────────────────────────

class TestIntentParserNode:

    def _valid_intent_json(self, **overrides) -> str:
        data = {
            "departure_city": "上海",
            "destination_city": "北京",
            "start_date": None,
            "end_date": None,
            "num_days": 3,
            "budget_total": None,
            "budget_hotel_per_night": None,
            "transport_preference": "any",
            "hotel_feature": None,
            "cuisine_preference": None,
            "attraction_types": [],
            "num_travelers": 1,
            "needs_clarification": False,
            "clarification_question": "",
        }
        data.update(overrides)
        return json.dumps(data, ensure_ascii=False)

    def test_successful_parsing(self):
        """正常解析：intent 字段被正确填充，needs_clarification=False。"""
        state = make_state()
        mock_llm = mock_llm_response(self._valid_intent_json())

        with patch("smart_travel.agent.nodes.intent_parser._get_llm", return_value=mock_llm):
            result = intent_parser_node(state)

        assert result["needs_clarification"] is False
        assert result["intent"]["destination_city"] == "北京"
        assert result["intent"]["departure_city"] == "上海"
        assert result["intent"]["num_days"] == 3

    def test_needs_clarification_when_no_destination(self):
        """目的地缺失时，应触发追问。"""
        state = make_state(messages=[HumanMessage(content="帮我规划旅行")])
        json_str = self._valid_intent_json(
            destination_city=None,
            needs_clarification=True,
            clarification_question="您想去哪个城市旅游呀？",
        )
        mock_llm = mock_llm_response(json_str)

        with patch("smart_travel.agent.nodes.intent_parser._get_llm", return_value=mock_llm):
            result = intent_parser_node(state)

        assert result["needs_clarification"] is True
        assert "城市" in result["clarification_question"]
        # 追问文本应被追加到 messages
        assert len(result["messages"]) == 1
        assert isinstance(result["messages"][0], AIMessage)

    def test_json_decode_error_falls_back_gracefully(self):
        """LLM 返回非 JSON 内容时，节点降级处理，不抛出异常。"""
        state = make_state()
        mock_llm = mock_llm_response("抱歉，我无法理解您的请求。")  # 非 JSON

        with patch("smart_travel.agent.nodes.intent_parser._get_llm", return_value=mock_llm):
            result = intent_parser_node(state)

        assert result["needs_clarification"] is True
        assert result["intent"] is None

    def test_markdown_wrapped_json_is_handled(self):
        """LLM 有时会用 ```json ... ``` 包裹输出，应正确剥离。"""
        state = make_state()
        wrapped = f"```json\n{self._valid_intent_json()}\n```"
        mock_llm = mock_llm_response(wrapped)

        with patch("smart_travel.agent.nodes.intent_parser._get_llm", return_value=mock_llm):
            result = intent_parser_node(state)

        assert result["needs_clarification"] is False
        assert result["intent"]["destination_city"] == "北京"

    def test_num_days_calculated_from_dates(self):
        """当 num_days 缺失但 start/end_date 存在时，自动推算天数。"""
        state = make_state()
        json_str = self._valid_intent_json(
            start_date="2024-05-01",
            end_date="2024-05-03",
            num_days=None,
        )
        mock_llm = mock_llm_response(json_str)

        with patch("smart_travel.agent.nodes.intent_parser._get_llm", return_value=mock_llm):
            result = intent_parser_node(state)

        assert result["intent"]["num_days"] == 3

    def test_default_transport_preference(self):
        """transport_preference 缺失时应默认为 'any'。"""
        state = make_state()
        data = json.loads(self._valid_intent_json())
        del data["transport_preference"]
        mock_llm = mock_llm_response(json.dumps(data))

        with patch("smart_travel.agent.nodes.intent_parser._get_llm", return_value=mock_llm):
            result = intent_parser_node(state)

        assert result["intent"]["transport_preference"] == "any"


# ── planner_node ──────────────────────────────────────────────────────────────

class TestPlannerNode:

    def _sample_itinerary(self) -> list[dict]:
        return [
            {
                "date": "2024-05-01",
                "transport": {"type": "train", "cost": 553.0, "begintime": "09:00"},
                "hotel": {"name": "北京如家", "price": 199, "lat": 39.9, "lon": 116.4},
                "attractions": [
                    {
                        "name": "故宫博物院",
                        "price": 60.0,
                        "opentime": "08:30",
                        "endtime": "17:00",
                        "min_hours": 3.0,
                        "lat": 39.9163,
                        "lon": 116.3972,
                        "planned_start": "09:00",
                        "planned_end": "12:00",
                    }
                ],
                "restaurants": [
                    {"name": "全聚德", "price": 188.0, "meal": "晚餐",
                     "opentime": "11:00", "endtime": "21:30"}
                ],
            }
        ]

    def test_returns_itinerary_when_no_tool_calls(self):
        """LLM 直接输出 itinerary JSON（无工具调用）时，应解析并返回。"""
        state = make_state(
            intent={"destination_city": "北京", "num_days": 1},
        )
        itinerary_json = json.dumps(
            {"itinerary": self._sample_itinerary()},
            ensure_ascii=False,
        )
        mock_llm = mock_llm_response(itinerary_json)
        mock_llm.tool_calls = []

        with patch("smart_travel.agent.nodes.planner._get_llm_with_tools", return_value=mock_llm):
            result = planner_node(state)

        assert len(result["itinerary"]) == 1
        assert result["itinerary"][0]["hotel"]["name"] == "北京如家"

    def test_returns_messages_when_tool_calls_present(self):
        """LLM 发出工具调用时，节点应把含 tool_calls 的 AIMessage 追加到 messages。"""
        state = make_state(intent={"destination_city": "北京"})

        mock_response = MagicMock()
        mock_response.content = ""
        mock_response.tool_calls = [
            {"name": "search_hotels", "args": {"city": "北京"}, "id": "call_001"}
        ]
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = mock_response

        with patch("smart_travel.agent.nodes.planner._get_llm_with_tools", return_value=mock_llm):
            result = planner_node(state)

        # 有 tool_calls 时，itinerary 不应被更新（等工具结果回来再解析）
        assert "itinerary" not in result or result.get("itinerary") is None
        assert len(result["messages"]) == 1

    def test_uses_retry_prompt_on_second_attempt(self):
        """重规划时（retry_count > 0 且有 warnings），应使用 retry system prompt。"""
        state = make_state(
            intent={"destination_city": "北京"},
            retry_count=1,
            warnings=["[阻塞] 预算超标：预计花费 ¥2000，预算 ¥1500，超出 ¥500"],
        )
        mock_llm = mock_llm_response(
            json.dumps({"itinerary": self._sample_itinerary()}, ensure_ascii=False)
        )

        with patch("smart_travel.agent.nodes.planner._get_llm_with_tools", return_value=mock_llm):
            planner_node(state)

        # 验证 invoke 被调用，且 system message 包含 warnings
        call_args = mock_llm.invoke.call_args[0][0]
        system_msg = call_args[0]
        assert "预算" in system_msg.content or "超标" in system_msg.content


class TestExtractItinerary:
    """测试 _extract_itinerary 辅助函数的各种输入格式。"""

    def test_plain_json_object(self):
        content = json.dumps({"itinerary": [{"date": "2024-05-01"}]})
        result = _extract_itinerary(content)
        assert len(result) == 1

    def test_plain_json_array(self):
        content = json.dumps([{"date": "2024-05-01"}])
        result = _extract_itinerary(content)
        assert len(result) == 1

    def test_markdown_wrapped(self):
        inner = json.dumps({"itinerary": [{"date": "2024-05-01"}]})
        content = f"```json\n{inner}\n```"
        result = _extract_itinerary(content)
        assert len(result) == 1

    def test_mixed_text_and_json(self):
        inner = json.dumps({"itinerary": [{"date": "2024-05-01"}]})
        content = f"这是您的行程安排：\n\n{inner}\n\n祝旅途愉快！"
        result = _extract_itinerary(content)
        assert len(result) == 1

    def test_invalid_content_returns_empty(self):
        result = _extract_itinerary("抱歉，无法生成行程。")
        assert result == []


# ── evaluator_node ────────────────────────────────────────────────────────────

class TestEvaluatorNode:
    """evaluator 是纯逻辑节点，不涉及 LLM，直接测试。"""

    def _sample_itinerary(
        self,
        planned_start="09:00",
        planned_end="12:00",
        hotel_price=199,
        attraction_price=60.0,
        transport_cost=553.0,
    ) -> list[dict]:
        return [
            {
                "date": "2024-05-01",
                "transport": {"cost": transport_cost},
                "hotel": {"name": "如家", "price": hotel_price, "lat": 39.9, "lon": 116.4},
                "attractions": [
                    {
                        "name": "故宫",
                        "price": attraction_price,
                        "opentime": "08:30",
                        "endtime": "17:00",
                        "min_hours": 3.0,
                        "planned_start": planned_start,
                        "planned_end": planned_end,
                    }
                ],
                "restaurants": [
                    {
                        "name": "全聚德", "meal": "晚餐",
                        "opentime": "11:00", "endtime": "21:30",
                    }
                ],
            }
        ]

    def test_valid_plan_has_no_warnings(self):
        state = make_state(
            itinerary=self._sample_itinerary(),
            intent={"budget_total": 2000},
        )
        result = evaluator_node(state)
        blocking = [w for w in result["warnings"] if "[阻塞]" in w]
        assert len(blocking) == 0
        assert result["plan_valid"] is True

    def test_total_cost_calculated_correctly(self):
        # transport=553 + hotel=199 + attraction=60 = 812
        state = make_state(
            itinerary=self._sample_itinerary(
                hotel_price=199, attraction_price=60.0, transport_cost=553.0
            ),
            intent={},
        )
        result = evaluator_node(state)
        assert result["total_cost"] == pytest.approx(812.0)

    def test_budget_overrun_creates_blocking_warning(self):
        state = make_state(
            itinerary=self._sample_itinerary(hotel_price=500, attraction_price=200),
            intent={"budget_total": 500},
        )
        result = evaluator_node(state)
        blocking = [w for w in result["warnings"] if "[阻塞]" in w]
        assert len(blocking) >= 1
        assert result["plan_valid"] is False

    def test_attraction_before_opening_time_is_blocking(self):
        """景点计划到达时间早于开门时间，应产生阻塞警告。"""
        # 故宫 08:30 开门，计划 07:00 到达
        state = make_state(
            itinerary=self._sample_itinerary(planned_start="07:00", planned_end="10:00"),
            intent={},
        )
        result = evaluator_node(state)
        blocking = [w for w in result["warnings"] if "[阻塞]" in w]
        assert len(blocking) >= 1
        assert result["plan_valid"] is False

    def test_attraction_after_closing_time_is_blocking(self):
        """景点计划离开时间晚于关门时间，应产生阻塞警告。"""
        # 故宫 17:00 关门，计划 19:00 离开
        state = make_state(
            itinerary=self._sample_itinerary(planned_start="14:00", planned_end="19:00"),
            intent={},
        )
        result = evaluator_node(state)
        blocking = [w for w in result["warnings"] if "[阻塞]" in w]
        assert len(blocking) >= 1

    def test_time_overlap_creates_blocking_warning(self):
        """两个景点时间重叠，应产生阻塞警告。"""
        itinerary = [
            {
                "date": "2024-05-01",
                "transport": None,
                "hotel": {"price": 199, "lat": 39.9, "lon": 116.4},
                "attractions": [
                    {
                        "name": "故宫",
                        "price": 60.0,
                        "opentime": "08:30",
                        "endtime": "17:00",
                        "min_hours": 2.0,
                        "planned_start": "09:00",
                        "planned_end": "12:00",
                    },
                    {
                        "name": "天坛",
                        "price": 15.0,
                        "opentime": "06:00",
                        "endtime": "22:00",
                        "min_hours": 2.0,
                        "planned_start": "11:00",  # 与故宫 09:00-12:00 重叠
                        "planned_end": "13:00",
                    },
                ],
                "restaurants": [],
            }
        ]
        state = make_state(itinerary=itinerary, intent={})
        result = evaluator_node(state)
        blocking = [w for w in result["warnings"] if "[阻塞]" in w and "冲突" in w]
        assert len(blocking) >= 1

    def test_empty_itinerary_creates_blocking_warning(self):
        """行程为空时，应产生阻塞警告。"""
        state = make_state(itinerary=[], intent={})
        result = evaluator_node(state)
        assert result["plan_valid"] is False
        assert len([w for w in result["warnings"] if "[阻塞]" in w]) >= 1

    def test_retry_count_incremented(self):
        state = make_state(itinerary=self._sample_itinerary(), retry_count=1)
        result = evaluator_node(state)
        assert result["retry_count"] == 2

    def test_tip_warnings_do_not_block(self):
        """[提示] 级别警告不影响 plan_valid。"""
        # 游览时长不足是提示级别
        itinerary = [
            {
                "date": "2024-05-01",
                "transport": None,
                "hotel": {"price": 199, "lat": 39.9, "lon": 116.4},
                "attractions": [
                    {
                        "name": "故宫",
                        "price": 60.0,
                        "opentime": "08:30",
                        "endtime": "17:00",
                        "min_hours": 3.0,
                        "planned_start": "09:00",
                        "planned_end": "10:00",  # 只游览 1h，低于 min_hours=3h → [提示]
                    }
                ],
                "restaurants": [],
            }
        ]
        state = make_state(itinerary=itinerary, intent={})
        result = evaluator_node(state)
        tip_warnings = [w for w in result["warnings"] if w.startswith("[提示]")]
        assert len(tip_warnings) >= 1
        # 只有提示，没有阻塞，plan 应该是 valid
        blocking = [w for w in result["warnings"] if "[阻塞]" in w]
        assert len(blocking) == 0
        assert result["plan_valid"] is True


class TestEvaluatorHelpers:
    """测试 evaluator 内部辅助函数。"""

    def test_parse_time_hhmm(self):
        t = _parse_time("09:30")
        assert t is not None
        assert t.hour == 9
        assert t.minute == 30

    def test_parse_time_none(self):
        assert _parse_time(None) is None

    def test_parse_time_invalid(self):
        assert _parse_time("invalid") is None

    def test_time_to_minutes(self):
        from datetime import time
        assert _time_to_minutes(time(9, 30)) == 570
        assert _time_to_minutes(time(0, 0)) == 0
        assert _time_to_minutes(time(23, 59)) == 1439


# ── summarizer_node ───────────────────────────────────────────────────────────

class TestSummarizerNode:

    def _sample_state(self, warnings=None) -> AgentState:
        return make_state(
            intent={
                "departure_city": "上海",
                "destination_city": "北京",
                "start_date": "2024-05-01",
                "end_date": "2024-05-03",
                "num_days": 3,
            },
            itinerary=[
                {
                    "date": "2024-05-01",
                    "hotel": {"name": "北京如家", "price": 199},
                    "attractions": [{"name": "故宫", "price": 60.0}],
                    "restaurants": [{"name": "全聚德", "meal": "晚餐"}],
                }
            ],
            total_cost=812.0,
            warnings=warnings or [],
        )

    def test_generates_final_answer(self):
        """summarizer 应生成非空的最终回答。"""
        state = self._sample_state()
        mock_llm = mock_llm_response("# 北京三日游行程\n\n## 第一天\n...")

        with patch("smart_travel.agent.nodes.summarizer._get_llm", return_value=mock_llm):
            result = summarizer_node(state)

        assert result["final_answer"]
        assert len(result["final_answer"]) > 0

    def test_final_answer_in_messages(self):
        """最终回答应追加到 messages。"""
        state = self._sample_state()
        mock_llm = mock_llm_response("# 行程单\n内容")

        with patch("smart_travel.agent.nodes.summarizer._get_llm", return_value=mock_llm):
            result = summarizer_node(state)

        assert len(result["messages"]) == 1
        assert isinstance(result["messages"][0], AIMessage)
        assert result["messages"][0].content == "# 行程单\n内容"

    def test_warnings_passed_to_system_prompt(self):
        """有 warnings 时，system prompt 应包含警告内容（通过 get_summarizer_prompt 注入）。"""
        state = self._sample_state(
            warnings=["[阻塞] 预算超标：预计花费 ¥2000，预算 ¥1500，超出 ¥500"]
        )
        mock_llm = mock_llm_response("# 行程单（含警告）\n...")

        with patch("smart_travel.agent.nodes.summarizer._get_llm", return_value=mock_llm):
            summarizer_node(state)

        call_args = mock_llm.invoke.call_args[0][0]
        system_content = call_args[0].content
        assert "预算" in system_content or "警告" in system_content or "注意" in system_content


# ── memory ────────────────────────────────────────────────────────────────────

class TestConversationMemory:
    """memory 模块无外部依赖，直接测试。"""

    def test_add_and_retrieve(self):
        from smart_travel.memory.conversation import ConversationMemory
        mem = ConversationMemory()
        mem.add_user("你好")
        mem.add_assistant("您好！")
        history = mem.get_history()
        assert len(history) == 2
        assert history[0]["role"] == "user"
        assert history[1]["role"] == "assistant"

    def test_window_truncation(self):
        from smart_travel.memory.conversation import ConversationMemory
        mem = ConversationMemory(max_turns=2)
        for i in range(5):
            mem.add_user(f"问{i}")
            mem.add_assistant(f"答{i}")
        history = mem.get_history()
        # max_turns=2，保留最近 4 条
        assert len(history) == 4
        # 最早的消息应该被丢弃
        assert history[0]["content"] == "问3"

    def test_clear(self):
        from smart_travel.memory.conversation import ConversationMemory
        mem = ConversationMemory()
        mem.add_user("test")
        mem.clear()
        assert mem.is_empty()

    def test_turn_count(self):
        from smart_travel.memory.conversation import ConversationMemory
        mem = ConversationMemory()
        mem.add_user("q1")
        mem.add_assistant("a1")
        mem.add_user("q2")
        mem.add_assistant("a2")
        assert mem.turn_count() == 2


class TestSessionManager:
    def test_creates_session(self):
        from smart_travel.memory.conversation import SessionManager
        mgr = SessionManager()
        mem = mgr.get_or_create("session-001")
        assert mem is not None

    def test_same_id_returns_same_instance(self):
        from smart_travel.memory.conversation import SessionManager
        mgr = SessionManager()
        m1 = mgr.get_or_create("session-xyz")
        m2 = mgr.get_or_create("session-xyz")
        assert m1 is m2

    def test_delete_session(self):
        from smart_travel.memory.conversation import SessionManager
        mgr = SessionManager()
        mgr.get_or_create("session-del")
        mgr.delete("session-del")
        assert mgr.active_count() == 0
