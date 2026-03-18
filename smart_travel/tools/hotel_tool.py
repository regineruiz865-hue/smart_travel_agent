"""
tools/hotel_tool.py — 住宿查询工具

业务逻辑：
  - feature 参数支持中文关键词模糊匹配（如"停车"匹配"免费停车"）
  - 返回结果包含 lat/lon，供 geo_tool 做距离排序
"""
from typing import Optional

from langchain_core.tools import tool

from smart_travel.config import settings
from smart_travel.db.queries.accommodation import query_hotels


@tool
def search_hotels(
    city: str,
    max_price: Optional[int] = None,
    feature: Optional[str] = None,
    min_beds: Optional[int] = None,
    limit: int = None,
) -> list[dict]:
    """搜索城市内住宿，支持价格、特色和床位数过滤，按价格升序返回。

    Args:
        city:      目标城市，如"广州"、"上海"
        max_price: 每晚最高价格（元），None 表示不限
        feature:   酒店特色关键词，如"停车"、"民宿"、"夜景"、"24小时"
        min_beds:  最少床位数，适合多人出行时使用
        limit:     最多返回条数

    Returns:
        字典列表，每条包含：id, name, hotelname_en, feature,
        price, num_beds, city, lat, lon。
    """
    return query_hotels(
        city=city,
        max_price=max_price,
        feature=feature,
        min_beds=min_beds,
        limit=limit or settings.default_result_limit,
    )
