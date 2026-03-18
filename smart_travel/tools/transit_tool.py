"""
tools/transit_tool.py — 交通查询工具

将 flights 和 trains 查询合并为一个统一工具。
业务逻辑：
  - 按 prefer 参数决定查哪张表
  - 合并结果后统一按 cost 升序排列
  - 返回最多 limit 条，避免 LLM 上下文过长
"""
from typing import Optional

from langchain_core.tools import tool

from smart_travel.config import settings
from smart_travel.db.queries.transport import query_flights, query_trains


@tool
def search_transport(
    from_city: str,
    to_city: str,
    prefer: str = "any",
    max_cost: Optional[float] = None,
    limit: int = None,
) -> list[dict]:
    """搜索两城市间的交通方案（航班 + 高铁），按价格升序返回。

    Args:
        from_city: 出发城市名，如"上海"、"北京"
        to_city:   到达城市名，如"广州"、"成都"
        prefer:    交通偏好。"flight"=仅航班，"train"=仅高铁/动车，"any"=全部
        max_cost:  单程价格上限（元），None 表示不限
        limit:     最多返回条数，默认取配置项 default_result_limit

    Returns:
        字典列表，每条包含：id, type, origin, destination,
        begintime, endtime, duration, cost。
        flight 额外无 traintype；train 额外有 traintype。
    """
    cap = limit or settings.default_result_limit
    results: list[dict] = []

    if prefer in ("flight", "any"):
        results += query_flights(
            from_keyword=from_city,
            to_keyword=to_city,
            max_cost=max_cost,
            limit=cap,
        )

    if prefer in ("train", "any"):
        results += query_trains(
            from_city=from_city,
            to_city=to_city,
            max_cost=max_cost,
            limit=cap,
        )

    # 合并后重新排序并截断
    results.sort(key=lambda x: x["cost"])
    return results[:cap]
