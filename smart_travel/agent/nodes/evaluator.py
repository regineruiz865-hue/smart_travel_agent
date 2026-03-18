"""
agent/nodes/evaluator.py — 行程评估节点

职责（纯 Python 逻辑，不调用 LLM）：
  1. 时序冲突检测：景点计划时间是否与开放时间冲突、景点间是否有重叠
  2. 游览时长检查：景点计划时长是否满足 min_hours 要求
  3. 预算校验：住宿 + 景点门票是否超出 budget_total
  4. 营业时间检查：餐厅在计划用餐时段是否营业
  5. 累加 total_cost，设置 plan_valid 和 retry_count

写入 state 字段：total_cost, warnings, plan_valid, retry_count
"""
import logging
from datetime import datetime, time

from smart_travel.agent.state import AgentState

logger = logging.getLogger(__name__)

# 评估通过的最大警告数（有些警告是提示性的，不强制重规划）
_MAX_BLOCKING_WARNINGS = 0


def _parse_time(t_str: str | None) -> time | None:
    """将 'HH:MM' 格式的字符串转换为 time 对象，失败时返回 None。"""
    if not t_str:
        return None
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(t_str, fmt).time()
        except ValueError:
            continue
    return None


def _time_to_minutes(t: time) -> int:
    """将 time 转换为从 0:00 起的分钟数，方便比较。"""
    return t.hour * 60 + t.minute


def _check_attractions(day: dict, warnings: list[str]) -> float:
    """
    检查单日景点时序，返回景点门票小计。

    检查项：
      - planned_start / planned_end 在景点开放时间 opentime/endtime 范围内
      - 景点计划时长 >= min_hours
      - 景点之间不重叠（planned_start >= 上一个 planned_end）
    """
    date_label = day.get("date", "某天")
    attractions = day.get("attractions") or []
    ticket_cost = 0.0
    prev_end: time | None = None

    for attr in attractions:
        name = attr.get("name", "未知景点")

        # 累加门票
        ticket_cost += attr.get("price", 0) or 0

        planned_start = _parse_time(attr.get("planned_start"))
        planned_end = _parse_time(attr.get("planned_end"))
        open_time = _parse_time(attr.get("opentime"))
        close_time = _parse_time(attr.get("endtime"))
        min_hours: float = attr.get("min_hours") or 0

        # 检查开放时间
        if planned_start and open_time and planned_start < open_time:
            warnings.append(
                f"[阻塞] {date_label}「{name}」计划 {attr.get('planned_start')} 到达，"
                f"但景点 {attr.get('opentime')} 才开门"
            )
        if planned_end and close_time and planned_end > close_time:
            warnings.append(
                f"[阻塞] {date_label}「{name}」计划 {attr.get('planned_end')} 离开，"
                f"但景点 {attr.get('endtime')} 已关闭"
            )

        # 检查游览时长
        if planned_start and planned_end and min_hours > 0:
            actual_hours = (_time_to_minutes(planned_end) - _time_to_minutes(planned_start)) / 60
            if actual_hours < min_hours:
                warnings.append(
                    f"[提示] {date_label}「{name}」计划游览 {actual_hours:.1f}h，"
                    f"建议至少 {min_hours}h"
                )

        # 检查与上一个景点的时序冲突
        if prev_end and planned_start and planned_start < prev_end:
            warnings.append(
                f"[阻塞] {date_label} 景点时序冲突：「{name}」计划 {attr.get('planned_start')} 开始，"
                f"但上一个景点 {prev_end.strftime('%H:%M')} 才结束"
            )

        prev_end = planned_end

    return ticket_cost


def _check_restaurants(day: dict, warnings: list[str]) -> None:
    """检查餐厅营业时间是否覆盖计划用餐时段。"""
    date_label = day.get("date", "某天")
    meal_times = {"早餐": "08:00", "午餐": "12:00", "晚餐": "18:30"}

    for rest in day.get("restaurants") or []:
        name = rest.get("name", "未知餐厅")
        meal = rest.get("meal", "")
        check_time_str = meal_times.get(meal)
        if not check_time_str:
            continue

        check_time = _parse_time(check_time_str)
        open_time = _parse_time(rest.get("opentime"))
        close_time = _parse_time(rest.get("endtime"))

        if check_time and open_time and check_time < open_time:
            warnings.append(
                f"[提示] {date_label}「{name}」{meal}时段（{check_time_str}）尚未营业，"
                f"营业时间 {rest.get('opentime')}"
            )
        if check_time and close_time:
            # 特殊处理跨午夜的餐厅（如 endtime="05:00"）
            if close_time > time(6, 0) and check_time > close_time:
                warnings.append(
                    f"[提示] {date_label}「{name}」{meal}时段（{check_time_str}）已打烊，"
                    f"营业至 {rest.get('endtime')}"
                )


def _check_budget(itinerary: list[dict], intent: dict, total_cost: float) -> list[str]:
    """检查总费用是否超出预算，返回预算警告列表。"""
    budget = intent.get("budget_total")
    if budget and total_cost > budget:
        overage = total_cost - budget
        return [
            f"[阻塞] 预算超标：预计花费 ¥{total_cost:.0f}，"
            f"预算 ¥{budget}，超出 ¥{overage:.0f}"
        ]
    return []


def evaluator_node(state: AgentState) -> dict:
    """
    行程评估节点（纯逻辑，无 LLM 调用）。

    阻塞性警告（前缀 [阻塞]）会导致 plan_valid=False，触发重规划。
    提示性警告（前缀 [提示]）不影响 plan_valid，但会在最终行程单中展示。
    """
    itinerary: list[dict] = state.get("itinerary") or []
    intent: dict = state.get("intent") or {}
    retry_count: int = state.get("retry_count", 0)

    warnings: list[str] = []
    total_cost: float = 0.0

    for day in itinerary:
        # 住宿费用
        hotel = day.get("hotel") or {}
        hotel_price = hotel.get("price", 0) or 0
        total_cost += hotel_price

        # 交通费用（只在第一天计算去程）
        if day == itinerary[0]:
            transport = day.get("transport") or {}
            total_cost += transport.get("cost", 0) or 0

        # 景点检查 + 门票累加
        total_cost += _check_attractions(day, warnings)

        # 餐厅营业时间检查
        _check_restaurants(day, warnings)

    # 预算检查
    warnings.extend(_check_budget(itinerary, intent, total_cost))

    # 空行程检查
    if not itinerary:
        warnings.append("[阻塞] 未能生成行程，请重新规划")

    # 判断是否为阻塞性警告
    blocking = [w for w in warnings if w.startswith("[阻塞]")]
    plan_valid = len(blocking) == 0

    logger.info(
        "evaluator: total_cost=%.0f, warnings=%d (blocking=%d), valid=%s",
        total_cost, len(warnings), len(blocking), plan_valid,
    )

    return {
        "total_cost": round(total_cost, 2),
        "warnings": warnings,
        "plan_valid": plan_valid,
        "retry_count": retry_count + 1,
    }
