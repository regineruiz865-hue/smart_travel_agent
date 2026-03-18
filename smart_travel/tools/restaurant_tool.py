"""
tools/restaurant_tool.py — 餐厅查询工具

业务逻辑：
  - meal_time 将用餐时段（早/午/晚）转换为具体时间，传给 open_at 过滤
  - 返回结果包含 lat/lon，供 geo_tool 做距离排序
"""
from typing import Optional

from langchain_core.tools import tool

from smart_travel.config import settings
from smart_travel.db.queries.restaurant import query_restaurants

# 用餐时段 → 典型时间映射（用于 open_at 过滤）
_MEAL_TIME_MAP = {
    "早餐": "08:00",
    "午餐": "12:00",
    "晚餐": "18:30",
}


@tool
def search_restaurants(
    city: str,
    cuisine: Optional[str] = None,
    max_price: Optional[float] = None,
    meal_time: Optional[str] = None,
    limit: int = None,
) -> list[dict]:
    """搜索城市内餐厅，支持菜系、价格和用餐时段过滤，按价格升序返回。

    Args:
        city:       目标城市
        cuisine:    菜系关键词，如"川菜"、"粤菜"、"西餐"、"火锅"
        max_price:  人均价格上限（元）
        meal_time:  用餐时段，"早餐" / "午餐" / "晚餐"；
                    系统自动转换为时间段过滤，None 表示不限
        limit:      最多返回条数

    Returns:
        字典列表，每条包含：id, name, cuisine, price, opentime,
        endtime, recommendedfood, city, lat, lon。
    """
    open_at = _MEAL_TIME_MAP.get(meal_time) if meal_time else None

    return query_restaurants(
        city=city,
        cuisine=cuisine,
        max_price=max_price,
        open_at=open_at,
        limit=limit or settings.default_result_limit,
    )
