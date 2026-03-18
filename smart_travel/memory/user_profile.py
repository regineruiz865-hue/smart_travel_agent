"""
memory/user_profile.py — 用户偏好持久化

跨会话记忆：每次规划完成后，提取并保存用户偏好（城市偏好、菜系、预算习惯等）。
下次用户开始新对话时，将偏好注入 intent 作为默认值，减少重复输入。

阶段二：JSON 文件存储。
阶段三：可替换为数据库或 Redis。
"""
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# 偏好文件存储路径（相对于项目根目录）
_PROFILE_DIR = Path("data/user_profiles")


def _profile_path(user_id: str) -> Path:
    """返回用户偏好文件路径，自动创建目录。"""
    _PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    # 简单清理：避免路径穿越
    safe_id = user_id.replace("/", "_").replace("..", "_")
    return _PROFILE_DIR / f"{safe_id}.json"


def load_profile(user_id: str) -> dict[str, Any]:
    """
    加载用户偏好。文件不存在时返回空字典（新用户）。

    偏好结构示例：
    {
      "favorite_cities": ["北京", "广州"],
      "cuisine_preference": "粤菜",
      "transport_preference": "train",
      "typical_budget_per_day": 500,
      "hotel_feature": "免费停车",
      "visit_count": 3
    }
    """
    path = _profile_path(user_id)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("load_profile(%s) failed: %s", user_id, e)
        return {}


def save_profile(user_id: str, profile: dict[str, Any]) -> None:
    """保存用户偏好（全量覆盖）。"""
    path = _profile_path(user_id)
    try:
        path.write_text(
            json.dumps(profile, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as e:
        logger.error("save_profile(%s) failed: %s", user_id, e)


def update_from_intent(user_id: str, intent: dict) -> None:
    """
    根据本次规划的 intent 更新用户偏好。
    只更新有值的字段，不清除历史偏好。

    在 summarizer_node 完成后调用。
    """
    profile = load_profile(user_id)

    # 累积访问过的城市
    dest = intent.get("destination_city")
    if dest:
        cities: list = profile.get("favorite_cities", [])
        if dest not in cities:
            cities.append(dest)
        profile["favorite_cities"] = cities[-5:]  # 最多保留最近 5 个

    # 更新偏好（有新值时才覆盖）
    for key in ("cuisine_preference", "transport_preference", "hotel_feature"):
        if intent.get(key):
            profile[key] = intent[key]

    # 更新典型日均预算
    budget = intent.get("budget_total")
    days = intent.get("num_days", 1) or 1
    if budget and days:
        profile["typical_budget_per_day"] = budget // days

    profile["visit_count"] = profile.get("visit_count", 0) + 1

    save_profile(user_id, profile)


def get_intent_defaults(user_id: str) -> dict:
    """
    返回可注入 intent 的历史偏好默认值。
    在 intent_parser 完成后，用历史偏好填充 intent 中为 None 的字段。
    """
    profile = load_profile(user_id)
    defaults = {}

    if profile.get("cuisine_preference"):
        defaults["cuisine_preference"] = profile["cuisine_preference"]
    if profile.get("transport_preference"):
        defaults["transport_preference"] = profile["transport_preference"]
    if profile.get("hotel_feature"):
        defaults["hotel_feature"] = profile["hotel_feature"]

    return defaults
