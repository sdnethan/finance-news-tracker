"""Sidebar display names mapped to existing search values, independent of story tags."""

from rules import COMMODITIES, CRUDE_CONTRACTS, SUBCATEGORIES, config

MARKETS = {
    "股票市场": {"A股": "A股", "港股": "港股", "美股": "美股"},
    "数字货币": {"比特币": "BTC", "以太坊": "ETH"},
    "期货市场": {"股指期货": "股指期货", "商品期货": "商品期货"},
}
SECTORS = {
    "金属": ("黄金", "铜", "白银", "铝", "锌", "镍", "锡", "铅", "碳酸锂"),
    "能源": ("原油", "布伦特原油", "WTI原油", "天然气", "燃油"),
    "黑色系": ("铁矿石", "螺纹钢", "焦煤", "焦炭"),
    "农产品": ("大豆", "豆粕", "豆油", "棕榈油", "玉米", "小麦", "棉花", "白糖", "生猪", "鸡蛋"),
    "化工与材料": ("橡胶", "甲醇", "PTA", "玻璃", "纯碱", "多晶硅"),
}


def asset_menu():
    available = dict.fromkeys([*config["instruments"], *COMMODITIES])
    groups = {}
    for group, entries in MARKETS.items():
        groups[group] = {name: key for name, key in entries.items() if key in available}
    for sector, names in SECTORS.items():
        groups[sector] = {name: name + "期货" for name in names if name + "期货" in available}
    if "布伦特原油" in available:
        groups["能源"]["布伦特综合"] = "布伦特原油"
    grouped = {value for children in groups.values() for value in children.values()}
    groups["其他品种"] = {key: key for key in available if key not in grouped}
    return {group: entries for group, entries in groups.items() if entries}


ASSET_MENU = asset_menu()
CATEGORY_MENU = {
    parent: {name: f"{parent} · {name}" for name in SUBCATEGORIES.get(parent, {})}
    for parent in [*config["categories"], "其他"]
}


def asset_values(asset, group):
    if group:
        return set(ASSET_MENU.get(group, {}).values())
    return {asset} if asset else set()


def event_assets(asset, group):
    values = asset_values(asset, group)
    if "商品期货" in values:
        values.update(COMMODITIES)
    if "原油期货" in values:
        values.update(CRUDE_CONTRACTS)
    if "布伦特原油" in values:
        values.add("布伦特原油期货")
    return values
