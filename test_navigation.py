import unittest

from navigation import ASSET_MENU, CATEGORY_MENU, asset_values, event_assets
from rules import COMMODITIES, config


class SidebarTest(unittest.TestCase):
    def test_asset_menu_preserves_all_filters(self):
        values = [value for group in ASSET_MENU.values() for value in group.values()]
        self.assertCountEqual(values, [*config["instruments"], *COMMODITIES])

    def test_metal_filters(self):
        metals = asset_values("", "金属")
        self.assertTrue({"黄金期货", "铜期货", "白银期货"} <= metals)
        self.assertNotIn("原油期货", metals)
        self.assertEqual(event_assets("", "金属"), metals)
        self.assertEqual(asset_values("黄金期货", ""), {"黄金期货"})

    def test_category_paths(self):
        self.assertEqual(CATEGORY_MENU["股市"]["公司财报"], "股市 · 公司财报")
        self.assertNotEqual(CATEGORY_MENU["比特币"]["ETF"], CATEGORY_MENU["以太坊"]["ETF"])
