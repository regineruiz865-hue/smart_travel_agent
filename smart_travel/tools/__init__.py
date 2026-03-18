"""
tools/__init__.py — 工具层统一出口

agent/graph.py 通过 `from smart_travel.tools import ALL_TOOLS` 获取全部工具。
新增工具时只需：在 tools/ 下新建文件，用 @tool 装饰函数，然后在此处追加到 ALL_TOOLS。
"""
from .transit_tool import search_transport
from .hotel_tool import search_hotels
from .attraction_tool import search_attractions, find_attraction_by_name
from .restaurant_tool import search_restaurants
from .geo_tool import sort_by_distance, find_nearby_subway

ALL_TOOLS = [
    search_transport,
    search_hotels,
    search_attractions,
    find_attraction_by_name,
    search_restaurants,
    sort_by_distance,
    find_nearby_subway,
]

__all__ = [
    "ALL_TOOLS",
    "search_transport",
    "search_hotels",
    "search_attractions",
    "find_attraction_by_name",
    "search_restaurants",
    "sort_by_distance",
    "find_nearby_subway",
]
