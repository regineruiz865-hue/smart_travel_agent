"""
tests/test_db_queries.py — db/queries/ 层单元测试

测试原则：
  - 只测 queries 函数的行为（SQL 逻辑），不涉及 LLM
  - 所有测试使用 conftest.py 中的内存数据库（自动注入）
  - 每个测试只验证一个行为点
"""
import pytest

from smart_travel.db.queries.transport import query_flights, query_trains
from smart_travel.db.queries.accommodation import query_hotels
from smart_travel.db.queries.attraction import query_attractions, query_attraction_by_name
from smart_travel.db.queries.restaurant import query_restaurants
from smart_travel.db.queries.geo import (
    haversine_km,
    add_distance,
    query_nearby_subway,
    query_poi,
)


# ── flights ───────────────────────────────────────────────────────────────────

class TestQueryFlights:
    def test_returns_matching_routes(self):
        results = query_flights("上海", "北京")
        assert len(results) == 2
        assert all(r["type"] == "flight" for r in results)

    def test_sorted_by_cost_asc(self):
        results = query_flights("上海", "北京")
        costs = [r["cost"] for r in results]
        assert costs == sorted(costs)

    def test_max_cost_filter(self):
        results = query_flights("上海", "北京", max_cost=600.0)
        assert all(r["cost"] <= 600.0 for r in results)
        assert len(results) == 1  # 只有 520 的航班

    def test_no_results_wrong_city(self):
        results = query_flights("深圳", "北京")
        assert results == []

    def test_result_has_required_fields(self):
        results = query_flights("上海", "北京")
        required = {"id", "type", "origin", "destination", "begintime", "endtime", "duration", "cost"}
        assert required.issubset(results[0].keys())

    def test_limit_respected(self):
        results = query_flights("上海", "北京", limit=1)
        assert len(results) == 1


# ── trains ────────────────────────────────────────────────────────────────────

class TestQueryTrains:
    def test_returns_matching_routes(self):
        results = query_trains("上海", "北京")
        assert len(results) == 3
        assert all(r["type"] == "train" for r in results)

    def test_sorted_by_cost_asc(self):
        results = query_trains("上海", "北京")
        costs = [r["cost"] for r in results]
        assert costs == sorted(costs)

    def test_train_type_filter(self):
        results = query_trains("上海", "北京", train_type="高铁")
        assert len(results) == 2
        assert all(r["traintype"] == "高铁" for r in results)

    def test_max_cost_filter(self):
        results = query_trains("上海", "北京", max_cost=400.0)
        assert all(r["cost"] <= 400.0 for r in results)

    def test_no_results_for_unexisting_route(self):
        results = query_trains("北京", "广州")
        assert results == []

    def test_result_has_required_fields(self):
        results = query_trains("上海", "北京")
        required = {"id", "type", "traintype", "origin", "destination", "cost", "duration"}
        assert required.issubset(results[0].keys())


# ── accommodations ────────────────────────────────────────────────────────────

class TestQueryHotels:
    def test_returns_hotels_in_city(self):
        results = query_hotels("北京")
        assert len(results) == 3
        assert all(r["city"] == "北京" for r in results)

    def test_sorted_by_price_asc(self):
        results = query_hotels("北京")
        prices = [r["price"] for r in results]
        assert prices == sorted(prices)

    def test_max_price_filter(self):
        results = query_hotels("北京", max_price=400)
        assert all(r["price"] <= 400 for r in results)
        assert len(results) == 2

    def test_feature_filter(self):
        results = query_hotels("北京", feature="停车")
        assert len(results) == 1
        assert "停车" in results[0]["feature"]

    def test_feature_partial_match(self):
        # "民宿" 应该匹配 featurehoteltype 中包含"民宿"的记录
        results = query_hotels("北京", feature="民宿")
        assert len(results) == 1
        assert results[0]["name"] == "北京长城景观民宿"

    def test_wrong_city_returns_empty(self):
        results = query_hotels("成都")
        assert results == []

    def test_result_has_lat_lon(self):
        results = query_hotels("北京")
        assert "lat" in results[0] and "lon" in results[0]


# ── attractions ───────────────────────────────────────────────────────────────

class TestQueryAttractions:
    def test_returns_attractions_in_city(self):
        results = query_attractions("北京")
        assert len(results) == 4

    def test_sorted_by_price_asc(self):
        results = query_attractions("北京")
        prices = [r["price"] for r in results]
        assert prices == sorted(prices)

    def test_type_filter(self):
        results = query_attractions("北京", type_keyword="历史")
        assert all("历史" in r["type"] for r in results)

    def test_max_price_free_only(self):
        results = query_attractions("北京", max_price=0)
        assert all(r["price"] == 0 for r in results)
        assert len(results) == 1  # 王府井免费

    def test_available_hours_filter(self):
        # min_hours <= 2.0 的景点才返回
        results = query_attractions("北京", max_min_hours=2.0)
        assert all(r["min_hours"] <= 2.0 for r in results)

    def test_find_by_name(self):
        results = query_attraction_by_name("故宫")
        assert len(results) == 1
        assert results[0]["name"] == "故宫博物院"

    def test_find_by_name_with_city(self):
        results = query_attraction_by_name("塔", city="广州")
        assert all(r["city"] == "广州" for r in results)


# ── restaurants ───────────────────────────────────────────────────────────────

class TestQueryRestaurants:
    def test_returns_restaurants_in_city(self):
        results = query_restaurants("北京")
        assert len(results) == 3

    def test_cuisine_filter(self):
        results = query_restaurants("北京", cuisine="川菜")
        assert len(results) == 1
        assert results[0]["name"] == "海底捞火锅王府井"

    def test_max_price_filter(self):
        results = query_restaurants("北京", max_price=50.0)
        assert all(r["price"] <= 50.0 for r in results)

    def test_open_at_filter(self):
        # 06:00 营业的只有庆丰包子铺
        results = query_restaurants("北京", open_at="07:00")
        names = [r["name"] for r in results]
        assert "庆丰包子铺" in names

    def test_result_has_recommended_food(self):
        results = query_restaurants("广州")
        assert all("recommendedfood" in r for r in results)


# ── geo ───────────────────────────────────────────────────────────────────────

class TestHaversine:
    def test_same_point_is_zero(self):
        assert haversine_km(39.9, 116.4, 39.9, 116.4) == pytest.approx(0.0, abs=1e-6)

    def test_beijing_to_guangzhou_approx(self):
        # 北京(39.9, 116.4) 到 广州(23.1, 113.3) 约 1900 km
        dist = haversine_km(39.9, 116.4, 23.1, 113.3)
        assert 1800 < dist < 2000

    def test_symmetric(self):
        d1 = haversine_km(39.9, 116.4, 23.1, 113.3)
        d2 = haversine_km(23.1, 113.3, 39.9, 116.4)
        assert d1 == pytest.approx(d2, rel=1e-6)

    def test_short_distance(self):
        # 天安门到故宫约 0.8 km
        dist = haversine_km(39.9054, 116.3976, 39.9163, 116.3972)
        assert 0.5 < dist < 1.5


class TestAddDistance:
    def test_adds_dist_km_field(self):
        items = [
            {"name": "A", "lat": 39.9163, "lon": 116.3972},  # 故宫
            {"name": "B", "lat": 39.8822, "lon": 116.4066},  # 天坛
        ]
        result = add_distance(items, ref_lat=39.9054, ref_lon=116.3976)
        assert all("dist_km" in r for r in result)

    def test_sorted_by_distance(self):
        items = [
            {"name": "远",  "lat": 40.0, "lon": 116.4},
            {"name": "近",  "lat": 39.91, "lon": 116.40},
        ]
        result = add_distance(items, ref_lat=39.9054, ref_lon=116.3976)
        assert result[0]["name"] == "近"

    def test_empty_list(self):
        assert add_distance([], ref_lat=39.9, ref_lon=116.4) == []


class TestQueryNearbySubway:
    def test_returns_top_k(self):
        results = query_nearby_subway(lat=39.9140, lon=116.4108, city="北京", top_k=2)
        assert len(results) == 2

    def test_sorted_by_distance(self):
        results = query_nearby_subway(lat=39.9140, lon=116.4108, city="北京", top_k=3)
        dists = [r["dist_km"] for r in results]
        assert dists == sorted(dists)

    def test_result_has_line_name(self):
        results = query_nearby_subway(lat=39.9140, lon=116.4108, city="北京", top_k=1)
        assert "line_name" in results[0]
        assert "station_name" in results[0]

    def test_city_filter(self):
        results = query_nearby_subway(lat=39.9140, lon=116.4108, city="广州", top_k=3)
        assert all(r["city"] == "广州" for r in results)


class TestQueryPoi:
    def test_returns_poi_in_city(self):
        results = query_poi("北京")
        assert len(results) == 2

    def test_keyword_filter(self):
        results = query_poi("北京", name_keyword="天安门")
        assert len(results) == 1
        assert results[0]["name"] == "天安门广场"
