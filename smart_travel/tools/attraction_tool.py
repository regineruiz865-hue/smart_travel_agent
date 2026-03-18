"""
tools/attraction_tool.py — 景点查询工具

业务逻辑（在 db 层之上）：
  - available_hours：当天剩余游览时间，过滤掉"来不及玩完最短时长"的景点
  - 支持多类型 OR 查询（attraction_types 列表）
  - 返回结果包含 lat/lon，供 geo_tool 做距离排序
"""
from typing import Optional

from langchain_core.tools import tool

from smart_travel.config import settings
from smart_travel.db.queries.attraction import query_attractions, query_attraction_by_name


@tool
def search_attractions(
    city: str,
    type_keywords: Optional[list[str]] = None,
    max_price: Optional[float] = None,
    available_hours: Optional[float] = None,
    limit: int = None,
) -> list[dict]:
    """搜索城市内景点，支持类型、价格、可用时间过滤，按价格升序返回。

    Args:
        city:            目标城市
        type_keywords:   景点类型关键词列表，如 ["历史古迹", "人文景观"]，
                         列表内各项取 OR 关系；None 表示不限类型
        max_price:       门票价格上限（元），0 表示只查免费景点
        available_hours: 当天剩余可游览小时数；只返回推荐最短时长 ≤ 该值的景点
        limit:           最多返回条数

    Returns:
        字典列表，每条包含：id, name, type, price, min_hours, max_hours,
        opentime, endtime, city, lat, lon。
    """
    cap = limit or settings.default_result_limit

    if not type_keywords:
        # 无类型过滤，直接查
        results = query_attractions(
            city=city,
            max_price=max_price,
            max_min_hours=available_hours,
            limit=cap,
        )
    else:
        # 多类型 OR：逐个查询后合并去重
        seen_ids: set = set()
        results: list[dict] = []
        for kw in type_keywords:
            rows = query_attractions(
                city=city,
                type_keyword=kw,
                max_price=max_price,
                max_min_hours=available_hours,
                limit=cap,
            )
            for row in rows:
                if row["id"] not in seen_ids:
                    seen_ids.add(row["id"])
                    results.append(row)

        results.sort(key=lambda x: x["price"])

    return results[:cap]


@tool
def find_attraction_by_name(name: str, city: Optional[str] = None) -> list[dict]:
    """按名称关键词搜索景点，用于用户指定"我想去XX"的场景。

    Args:
        name: 景点名称关键词，如"故宫"、"西湖"
        city: 可选，限定城市范围

    Returns:
        最多 5 条匹配结果。
    """
    return query_attraction_by_name(name_keyword=name, city=city)
