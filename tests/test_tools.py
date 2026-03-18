"""
tests/test_tools.py — tools/ 层单元测试

测试重点：工具函数的业务逻辑，而非底层 SQL。
包括：合并排序、参数转换、多类型 OR 查询、边界情况。
同样使用内存数据库，不调用 LLM。

注意：@tool 装饰的函数需要通过 .invoke({"arg": value}) 调用，
      不能直接像普通函数那样调用。
"""
import pytest

from smart_travel.tools import (
    search_transport,
    search_hotels,
    search_attractions,
    find_attraction_by_name,
    search_restaurants,
    sort_by_distance,
    find_nearby_subway,
)


# ── search_transport ──────────────────────────────────────────────────────────

class TestSearchTransport:
    def test_any_returns_both_types(self):
        results = search_transport.invoke({"from_city": "上海", "to_city": "北京"})
        types = {r["type"] for r in results}
        assert "flight" in types
        assert "train" in types

    def test_flight_only(self):
        results = search_transport.invoke({
            "from_city": "上海", "to_city": "北京", "prefer": "flight"
        })
        assert all(r["type"] == "flight" for r in results)

    def test_train_only(self):
        results = search_transport.invoke({
            "from_city": "上海", "to_city": "北京", "prefer": "train"
        })
        assert all(r["type"] == "train" for r in results)

    def test_merged_sorted_by_cost(self):
        results = search_transport.invoke({"from_city": "上海", "to_city": "北京"})
        costs = [r["cost"] for r in results]
        assert costs == sorted(costs), "合并结果应按 cost 升序排列"

    def test_max_cost_filters_both_types(self):
        results = search_transport.invoke({
            "from_city": "上海", "to_city": "北京", "max_cost": 300.0
        })
        assert all(r["cost"] <= 300.0 for r in results)

    def test_limit_caps_results(self):
        results = search_transport.invoke({
            "from_city": "上海", "to_city": "北京", "limit": 2
        })
        assert len(results) <= 2

    def test_no_results_returns_empty_list(self):
        results = search_transport.invoke({"from_city": "深圳", "to_city": "拉萨"})
        assert results == []


# ── search_hotels ─────────────────────────────────────────────────────────────

class TestSearchHotels:
    def test_returns_list(self):
        results = search_hotels.invoke({"city": "北京"})
        assert isinstance(results, list)
        assert len(results) > 0

    def test_budget_filter(self):
        results = search_hotels.invoke({"city": "北京", "max_price": 200})
        assert all(r["price"] <= 200 for r in results)

    def test_feature_fuzzy_match(self):
        results = search_hotels.invoke({"city": "北京", "feature": "停车"})
        assert len(results) == 1

    def test_result_has_coordinates(self):
        results = search_hotels.invoke({"city": "广州"})
        for r in results:
            assert "lat" in r and "lon" in r
            assert isinstance(r["lat"], float)


# ── search_attractions ────────────────────────────────────────────────────────

class TestSearchAttractions:
    def test_basic_search(self):
        results = search_attractions.invoke({"city": "北京"})
        assert len(results) > 0

    def test_single_type_keyword(self):
        results = search_attractions.invoke({
            "city": "北京", "type_keywords": ["历史古迹"]
        })
        assert all("历史" in r["type"] for r in results)

    def test_multi_type_or_logic(self):
        results = search_attractions.invoke({
            "city": "北京", "type_keywords": ["历史古迹", "商业街区"]
        })
        # 历史古迹2个 + 商业街区1个 = 3个，无重复
        assert len(results) == 3
        types = {r["type"] for r in results}
        assert len(types) == 2  # 两种类型都出现

    def test_available_hours_filter(self):
        results = search_attractions.invoke({
            "city": "北京", "available_hours": 2.0
        })
        assert all(r["min_hours"] <= 2.0 for r in results)

    def test_free_only(self):
        results = search_attractions.invoke({"city": "北京", "max_price": 0})
        assert all(r["price"] == 0 for r in results)


class TestFindAttractionByName:
    def test_finds_by_partial_name(self):
        results = find_attraction_by_name.invoke({"name": "故宫"})
        assert any("故宫" in r["name"] for r in results)

    def test_city_scope(self):
        results = find_attraction_by_name.invoke({"name": "塔", "city": "广州"})
        assert all(r["city"] == "广州" for r in results)

    def test_not_found_returns_empty(self):
        results = find_attraction_by_name.invoke({"name": "不存在的景点XYZ"})
        assert results == []


# ── search_restaurants ────────────────────────────────────────────────────────

class TestSearchRestaurants:
    def test_basic_search(self):
        results = search_restaurants.invoke({"city": "广州"})
        assert len(results) == 2

    def test_cuisine_filter(self):
        results = search_restaurants.invoke({"city": "北京", "cuisine": "北京菜"})
        assert all("北京菜" in r["cuisine"] for r in results)

    def test_meal_time_breakfast(self):
        # 早餐 → 08:00，庆丰06:00开门，应该返回
        results = search_restaurants.invoke({"city": "北京", "meal_time": "早餐"})
        names = [r["name"] for r in results]
        assert "庆丰包子铺" in names

    def test_meal_time_dinner(self):
        # 晚餐 → 18:30，全部餐厅都应该营业
        results = search_restaurants.invoke({"city": "北京", "meal_time": "晚餐"})
        assert len(results) > 0

    def test_unknown_meal_time_no_filter(self):
        # 传入非预设时段，不做时间过滤，全部返回
        results = search_restaurants.invoke({"city": "北京", "meal_time": "宵夜"})
        assert isinstance(results, list)


# ── sort_by_distance ──────────────────────────────────────────────────────────

class TestSortByDistance:
    def _get_beijing_attractions(self):
        return search_attractions.invoke({"city": "北京"})

    def test_adds_dist_km(self):
        items = self._get_beijing_attractions()
        # 以如家酒店为参考点
        result = sort_by_distance.invoke({
            "items": items,
            "ref_lat": 39.9042,
            "ref_lon": 116.4074,
        })
        assert all("dist_km" in r for r in result)

    def test_sorted_ascending(self):
        items = self._get_beijing_attractions()
        result = sort_by_distance.invoke({
            "items": items,
            "ref_lat": 39.9042,
            "ref_lon": 116.4074,
        })
        dists = [r["dist_km"] for r in result]
        assert dists == sorted(dists)

    def test_empty_input(self):
        result = sort_by_distance.invoke({
            "items": [], "ref_lat": 39.9, "ref_lon": 116.4
        })
        assert result == []

    def test_preserves_original_fields(self):
        items = self._get_beijing_attractions()
        result = sort_by_distance.invoke({
            "items": items, "ref_lat": 39.9042, "ref_lon": 116.4074
        })
        # dist_km 是新增字段，原有字段不应消失
        assert all("name" in r and "price" in r for r in result)


# ── find_nearby_subway ────────────────────────────────────────────────────────

class TestFindNearbySubway:
    def test_returns_top_k(self):
        results = find_nearby_subway.invoke({
            "lat": 39.9140, "lon": 116.4108, "city": "北京", "top_k": 2
        })
        assert len(results) == 2

    def test_has_required_fields(self):
        results = find_nearby_subway.invoke({
            "lat": 39.9140, "lon": 116.4108, "city": "北京", "top_k": 1
        })
        r = results[0]
        assert "station_name" in r
        assert "line_name" in r
        assert "dist_km" in r

    def test_sorted_by_dist(self):
        results = find_nearby_subway.invoke({
            "lat": 39.9140, "lon": 116.4108, "city": "北京", "top_k": 3
        })
        dists = [r["dist_km"] for r in results]
        assert dists == sorted(dists)
