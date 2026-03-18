"""
tests/run_standalone_phase2.py — 阶段二纯逻辑测试（无外部依赖）

测试范围：
  - evaluator 的全部检测逻辑（时序冲突、预算、营业时间）
  - _extract_itinerary 的各种输入格式解析
  - _parse_time / _time_to_minutes 辅助函数
  - ConversationMemory 的窗口截断和历史管理
  - intent _build_intent 的默认值补全
  - prompts 模块的字符串构造函数

运行方式：
    python tests/run_standalone_phase2.py
"""
import sys
import json
import math
import unittest
from collections import deque
from datetime import datetime, time, date
from dataclasses import dataclass, field


# ─────────────────────────────────────────────────────────────────────────────
# 内联：evaluator 逻辑（从 agent/nodes/evaluator.py 复制核心代码）
# ─────────────────────────────────────────────────────────────────────────────

def _parse_time(t_str):
    if not t_str:
        return None
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(t_str, fmt).time()
        except ValueError:
            continue
    return None


def _time_to_minutes(t):
    return t.hour * 60 + t.minute


def _check_attractions(day, warnings):
    date_label = day.get("date", "某天")
    attractions = day.get("attractions") or []
    ticket_cost = 0.0
    prev_end = None

    for attr in attractions:
        name = attr.get("name", "未知景点")
        ticket_cost += attr.get("price", 0) or 0

        planned_start = _parse_time(attr.get("planned_start"))
        planned_end   = _parse_time(attr.get("planned_end"))
        open_time     = _parse_time(attr.get("opentime"))
        close_time    = _parse_time(attr.get("endtime"))
        min_hours     = attr.get("min_hours") or 0

        if planned_start and open_time and planned_start < open_time:
            warnings.append(f"[阻塞] {date_label}「{name}」开门前到达")
        if planned_end and close_time and planned_end > close_time:
            warnings.append(f"[阻塞] {date_label}「{name}」关门后离开")
        if planned_start and planned_end and min_hours > 0:
            actual = (_time_to_minutes(planned_end) - _time_to_minutes(planned_start)) / 60
            if actual < min_hours:
                warnings.append(f"[提示] {date_label}「{name}」游览时长不足")
        if prev_end and planned_start and planned_start < prev_end:
            warnings.append(f"[阻塞] {date_label} 景点时序冲突：「{name}」")

        prev_end = planned_end
    return ticket_cost


def _check_restaurants(day, warnings):
    meal_times = {"早餐": "08:00", "午餐": "12:00", "晚餐": "18:30"}
    date_label = day.get("date", "某天")
    for rest in day.get("restaurants") or []:
        name = rest.get("name", "未知餐厅")
        meal = rest.get("meal", "")
        check_time_str = meal_times.get(meal)
        if not check_time_str:
            continue
        check_time = _parse_time(check_time_str)
        open_time  = _parse_time(rest.get("opentime"))
        close_time = _parse_time(rest.get("endtime"))
        if check_time and open_time and check_time < open_time:
            warnings.append(f"[提示] {date_label}「{name}」{meal}未营业")
        if check_time and close_time:
            if close_time > time(6, 0) and check_time > close_time:
                warnings.append(f"[提示] {date_label}「{name}」{meal}已打烊")


def evaluate(itinerary, intent):
    warnings = []
    total_cost = 0.0
    for i, day in enumerate(itinerary):
        hotel = day.get("hotel") or {}
        total_cost += hotel.get("price", 0) or 0
        if i == 0:
            transport = day.get("transport") or {}
            total_cost += transport.get("cost", 0) or 0
        total_cost += _check_attractions(day, warnings)
        _check_restaurants(day, warnings)
    budget = intent.get("budget_total")
    if budget and total_cost > budget:
        warnings.append(f"[阻塞] 预算超标：¥{total_cost:.0f} > ¥{budget}")
    if not itinerary:
        warnings.append("[阻塞] 未能生成行程")
    blocking = [w for w in warnings if "[阻塞]" in w]
    return {
        "total_cost": round(total_cost, 2),
        "warnings": warnings,
        "plan_valid": len(blocking) == 0,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 内联：_extract_itinerary 逻辑
# ─────────────────────────────────────────────────────────────────────────────

def extract_itinerary(content):
    import re
    text = content.strip()
    if "```" in text:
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
    return []


# ─────────────────────────────────────────────────────────────────────────────
# 内联：ConversationMemory
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ConversationMemory:
    max_turns: int = 10
    _history: deque = field(default_factory=deque, init=False)

    def __post_init__(self):
        self._history = deque(maxlen=self.max_turns * 2)

    def add_user(self, content):
        self._history.append({"role": "user", "content": content})

    def add_assistant(self, content):
        self._history.append({"role": "assistant", "content": content})

    def get_history(self):
        return list(self._history)

    def turn_count(self):
        return len(self._history) // 2

    def clear(self):
        self._history.clear()

    def is_empty(self):
        return len(self._history) == 0


# ─────────────────────────────────────────────────────────────────────────────
# 内联：intent _build_intent 逻辑
# ─────────────────────────────────────────────────────────────────────────────

def build_intent(data):
    known = {
        "departure_city", "destination_city", "start_date", "end_date",
        "num_days", "budget_total", "budget_hotel_per_night",
        "transport_preference", "hotel_feature", "cuisine_preference",
        "attraction_types", "num_travelers",
    }
    intent = {k: data[k] for k in known if k in data}
    intent.setdefault("transport_preference", "any")
    intent.setdefault("attraction_types", [])
    intent.setdefault("num_travelers", 1)
    if "num_days" not in intent and intent.get("start_date") and intent.get("end_date"):
        try:
            d1 = datetime.strptime(intent["start_date"], "%Y-%m-%d")
            d2 = datetime.strptime(intent["end_date"],   "%Y-%m-%d")
            intent["num_days"] = (d2 - d1).days + 1
        except ValueError:
            pass
    return intent


# ─────────────────────────────────────────────────────────────────────────────
# 内联：build_retry_prompt 逻辑
# ─────────────────────────────────────────────────────────────────────────────

def build_retry_prompt(warnings):
    fix_parts = []
    for w in warnings:
        if "预算超标" in w:
            fix_parts.append("· 住宿和景点预算超标，请选择更便宜的选项")
        elif "冲突" in w:
            fix_parts.append("· 景点时间安排有冲突，请减少景点数量或调整顺序")
        else:
            fix_parts.append(f"· {w}")
    return "\n".join(fix_parts)


# ─────────────────────────────────────────────────────────────────────────────
# 测试用例
# ─────────────────────────────────────────────────────────────────────────────

def make_day(planned_start="09:00", planned_end="12:00",
             hotel_price=199, attr_price=60.0, transport_cost=553.0,
             opentime="08:30", closetime="17:00", min_hours=3.0):
    return {
        "date": "2024-05-01",
        "transport": {"cost": transport_cost},
        "hotel": {"price": hotel_price, "lat": 39.9, "lon": 116.4},
        "attractions": [{
            "name": "故宫",
            "price": attr_price,
            "opentime": opentime,
            "endtime": closetime,
            "min_hours": min_hours,
            "planned_start": planned_start,
            "planned_end": planned_end,
        }],
        "restaurants": [{"name": "全聚德", "meal": "晚餐",
                         "opentime": "11:00", "endtime": "21:30"}],
    }


class TestEvaluatorLogic(unittest.TestCase):

    def test_valid_plan(self):
        r = evaluate([make_day()], {"budget_total": 2000})
        self.assertTrue(r["plan_valid"])
        self.assertEqual(len([w for w in r["warnings"] if "[阻塞]" in w]), 0)

    def test_correct_cost(self):
        # 553 + 199 + 60 = 812
        r = evaluate([make_day()], {})
        self.assertAlmostEqual(r["total_cost"], 812.0)

    def test_budget_overrun(self):
        r = evaluate([make_day(hotel_price=500, attr_price=200)], {"budget_total": 500})
        self.assertFalse(r["plan_valid"])
        self.assertTrue(any("预算" in w for w in r["warnings"]))

    def test_arrive_before_opening(self):
        r = evaluate([make_day(planned_start="07:00", planned_end="10:00")], {})
        self.assertFalse(r["plan_valid"])
        self.assertTrue(any("开门" in w for w in r["warnings"]))

    def test_leave_after_closing(self):
        r = evaluate([make_day(planned_start="14:00", planned_end="19:00")], {})
        self.assertFalse(r["plan_valid"])
        self.assertTrue(any("关门" in w for w in r["warnings"]))

    def test_time_overlap(self):
        day = {
            "date": "2024-05-01",
            "transport": None,
            "hotel": {"price": 199, "lat": 39.9, "lon": 116.4},
            "attractions": [
                {"name": "A", "price": 0, "opentime": "08:00", "endtime": "18:00",
                 "min_hours": 1, "planned_start": "09:00", "planned_end": "12:00"},
                {"name": "B", "price": 0, "opentime": "08:00", "endtime": "18:00",
                 "min_hours": 1, "planned_start": "11:00", "planned_end": "13:00"},
            ],
            "restaurants": [],
        }
        r = evaluate([day], {})
        self.assertFalse(r["plan_valid"])
        self.assertTrue(any("冲突" in w for w in r["warnings"]))

    def test_empty_itinerary(self):
        r = evaluate([], {})
        self.assertFalse(r["plan_valid"])

    def test_tip_warning_does_not_block(self):
        # planned 1h < min_hours 3h → [提示]，不阻塞
        r = evaluate([make_day(planned_start="09:00", planned_end="10:00", min_hours=3.0)], {})
        tips = [w for w in r["warnings"] if "[提示]" in w]
        blocks = [w for w in r["warnings"] if "[阻塞]" in w]
        self.assertGreater(len(tips), 0)
        self.assertEqual(len(blocks), 0)
        self.assertTrue(r["plan_valid"])

    def test_restaurant_not_open_at_meal_time(self):
        day = {
            "date": "2024-05-01",
            "transport": None,
            "hotel": {"price": 199, "lat": 39.9, "lon": 116.4},
            "attractions": [],
            "restaurants": [
                {"name": "晚开的餐厅", "meal": "早餐",
                 "opentime": "11:00", "endtime": "22:00"},
            ],
        }
        r = evaluate([day], {})
        tips = [w for w in r["warnings"] if "[提示]" in w and "早餐" in w]
        self.assertGreater(len(tips), 0)

    def test_only_first_day_counts_transport_cost(self):
        day1 = make_day(transport_cost=500)
        day2 = {**make_day(transport_cost=500), "date": "2024-05-02"}
        day2["transport"] = {"cost": 500}
        r = evaluate([day1, day2], {})
        # 只有第一天的 transport 计入费用
        # day1: 500+199+60 = 759; day2: 199+60 = 259; total = 1018
        self.assertAlmostEqual(r["total_cost"], 1018.0)


class TestParseTime(unittest.TestCase):
    def test_hhmm(self):
        t = _parse_time("09:30")
        self.assertEqual(t.hour, 9)
        self.assertEqual(t.minute, 30)

    def test_none(self):
        self.assertIsNone(_parse_time(None))

    def test_invalid(self):
        self.assertIsNone(_parse_time("not-a-time"))

    def test_hhmmss(self):
        t = _parse_time("09:30:00")
        self.assertEqual(t.hour, 9)

    def test_midnight(self):
        t = _parse_time("00:00")
        self.assertEqual(t.hour, 0)

    def test_end_of_day(self):
        t = _parse_time("23:59")
        self.assertEqual(t.hour, 23)
        self.assertEqual(t.minute, 59)


class TestTimeToMinutes(unittest.TestCase):
    def test_nine_thirty(self):
        self.assertEqual(_time_to_minutes(time(9, 30)), 570)

    def test_midnight(self):
        self.assertEqual(_time_to_minutes(time(0, 0)), 0)

    def test_end_of_day(self):
        self.assertEqual(_time_to_minutes(time(23, 59)), 1439)


class TestExtractItinerary(unittest.TestCase):
    def _day(self):
        return {"date": "2024-05-01", "hotel": {"name": "如家"}}

    def test_plain_object(self):
        r = extract_itinerary(json.dumps({"itinerary": [self._day()]}))
        self.assertEqual(len(r), 1)

    def test_plain_array(self):
        r = extract_itinerary(json.dumps([self._day()]))
        self.assertEqual(len(r), 1)

    def test_markdown_wrapped(self):
        inner = json.dumps({"itinerary": [self._day()]})
        r = extract_itinerary(f"```json\n{inner}\n```")
        self.assertEqual(len(r), 1)

    def test_text_then_json(self):
        inner = json.dumps({"itinerary": [self._day()]})
        r = extract_itinerary(f"以下是您的行程：\n\n{inner}\n\n祝旅途愉快！")
        self.assertEqual(len(r), 1)

    def test_invalid_returns_empty(self):
        r = extract_itinerary("无法生成行程。")
        self.assertEqual(r, [])

    def test_multiple_days(self):
        days = [{"date": f"2024-05-0{i}"} for i in range(1, 4)]
        r = extract_itinerary(json.dumps({"itinerary": days}))
        self.assertEqual(len(r), 3)


class TestBuildIntent(unittest.TestCase):
    def test_defaults_applied(self):
        i = build_intent({"destination_city": "北京"})
        self.assertEqual(i["transport_preference"], "any")
        self.assertEqual(i["attraction_types"], [])
        self.assertEqual(i["num_travelers"], 1)

    def test_explicit_overrides_defaults(self):
        i = build_intent({"transport_preference": "flight"})
        self.assertEqual(i["transport_preference"], "flight")

    def test_num_days_from_dates(self):
        i = build_intent({"start_date": "2024-05-01", "end_date": "2024-05-03"})
        self.assertEqual(i["num_days"], 3)

    def test_unknown_fields_ignored(self):
        i = build_intent({"destination_city": "北京", "unknown_field": "xyz"})
        self.assertNotIn("unknown_field", i)

    def test_none_values_preserved(self):
        i = build_intent({"budget_total": None})
        self.assertIsNone(i["budget_total"])


class TestConversationMemory(unittest.TestCase):
    def test_add_and_retrieve(self):
        m = ConversationMemory()
        m.add_user("你好")
        m.add_assistant("您好！")
        h = m.get_history()
        self.assertEqual(len(h), 2)
        self.assertEqual(h[0]["role"], "user")
        self.assertEqual(h[1]["role"], "assistant")

    def test_window_truncation(self):
        m = ConversationMemory(max_turns=2)
        for i in range(5):
            m.add_user(f"问{i}")
            m.add_assistant(f"答{i}")
        h = m.get_history()
        self.assertEqual(len(h), 4)
        self.assertEqual(h[0]["content"], "问3")

    def test_clear(self):
        m = ConversationMemory()
        m.add_user("test")
        m.clear()
        self.assertTrue(m.is_empty())

    def test_turn_count(self):
        m = ConversationMemory()
        m.add_user("q1"); m.add_assistant("a1")
        m.add_user("q2"); m.add_assistant("a2")
        self.assertEqual(m.turn_count(), 2)

    def test_last_message_only_user(self):
        m = ConversationMemory()
        m.add_user("first")
        m.add_assistant("reply")
        m.add_user("second")
        # 最近用户消息应该是 "second"
        for msg in reversed(m.get_history()):
            if msg["role"] == "user":
                self.assertEqual(msg["content"], "second")
                break


class TestBuildRetryPrompt(unittest.TestCase):
    def test_budget_warning_produces_hint(self):
        result = build_retry_prompt(["[阻塞] 预算超标：¥2000 > ¥1500"])
        self.assertIn("预算", result)

    def test_conflict_warning_produces_hint(self):
        result = build_retry_prompt(["[阻塞] 时序冲突：景点重叠"])
        self.assertIn("冲突", result)

    def test_empty_warnings(self):
        result = build_retry_prompt([])
        self.assertEqual(result, "")

    def test_multiple_warnings(self):
        result = build_retry_prompt([
            "[阻塞] 预算超标：¥2000 > ¥1500",
            "[阻塞] 时序冲突：故宫和天坛重叠",
        ])
        self.assertIn("预算", result)
        self.assertIn("冲突", result)


if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
