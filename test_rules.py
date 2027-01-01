import unittest

from rules import classify, fingerprint, specific_assets


class RulesTest(unittest.TestCase):
    def test_fed(self):
        result = classify("美联储加息")
        self.assertTrue({"宏观政策", "股市", "比特币", "央行与利率"} <= set(result["tags"]))
        self.assertEqual((result["score"], result["sentiment"]), (4, "利空"))

    def test_markets(self):
        result = classify("A股、港股、美股股指期货上涨，Brent oil futures")
        self.assertEqual(set(result["assets"]), {"A股", "港股", "美股", "股指期货", "商品期货", "原油期货", "布伦特原油", "布伦特原油期货"})
        self.assertEqual(result["sentiment"], "利好")

    def test_boundary_and_mixed(self):
        self.assertEqual(classify("whether together")["tags"], ["其他"])
        result = classify("ETH 暴跌后上涨")
        self.assertEqual((result["score"], result["sentiment"]), (5, "中性"))

    def test_traditional_futures(self):
        for headline, asset in [("原油期貨上漲", "商品期货"), ("恆指期貨", "股指期货"),
                                ("恒指期貨", "股指期货"), ("黃金期貨", "商品期货")]:
            with self.subTest(headline=headline):
                result = classify(headline)
                self.assertIn(asset, result["assets"])
                self.assertIn("期货", result["tags"])

    def test_traditional_index_names(self):
        for text in ("網上證券", "資深證券分析師", "網上證明身份", "庭上證供"):
            self.assertNotIn("A股", classify(text)["assets"])
        for text in ("上證綜指", "上證指數", "深證成指", "深證100", "上證380", "上證微跌", "深證小幅回落",
                     "上证实现三连涨", "深证实时行情", "上證實現三連漲", "深證實時行情"):
            self.assertIn("A股", classify(text)["assets"])

    def test_commodity_products(self):
        result = classify("黄金、白银及铜期货上涨")
        self.assertTrue({"商品期货", "黄金期货", "白银期货", "铜期货"} <= set(result["assets"]))
        self.assertIn("期货 · 商品期货", result["tags"])
        self.assertIn("玉米期货", classify("Corn futures fall")["assets"])
        self.assertNotIn("黄金期货", classify("现货黄金上涨")["assets"])

    def test_comma_list(self):
        products = classify("Gold, silver and copper futures rise")["assets"]
        self.assertTrue({"黄金期货", "白银期货", "铜期货"} <= set(products))
        self.assertNotIn("黄金期货", classify("Spot gold, silver and copper futures")["assets"])

    def test_spot_and_futures(self):
        for text in ("spot copper and corn futures", "现货铜上涨，玉米期货下跌",
                     "銅現貨及玉米期貨", "Copper rallies. Corn futures fall"):
            assets = classify(text)["assets"]
            self.assertIn("玉米期货", assets)
            self.assertNotIn("铜期货", assets)

    def test_spot_lists_do_not_share_futures_qualifier(self):
        for text in ("Gold, silver and copper spot prices fall as corn futures rise",
                     "WTI spot crude oil gains while corn futures fall",
                     "WTI spot crude oil and corn futures",
                     "黄金、白银及铜现货走低而玉米期货上涨"):
            with self.subTest(text=text):
                self.assertEqual(specific_assets(classify(text)["assets"]), ["玉米期货"])

    def test_explicit_futures_before_spot_list(self):
        for text, expected in [
            ("Crude futures and gold spot prices rise", "原油期货"),
            ("Tin futures, copper and silver spot prices fall", "锡期货"),
            ("期金及白银现货上涨", "黄金期货"),
        ]:
            self.assertEqual(specific_assets(classify(text)["assets"]), [expected])

    def test_crude_contracts(self):
        for text, expected in [
            ("布伦特原油期货上涨", ["布伦特原油期货"]),
            ("Brent oil futures rise", ["布伦特原油期货"]),
            ("WTI crude oil futures rise", ["WTI原油期货"]),
            ("原油期货下跌", ["原油期货"]),
            ("布伦特原油期货与WTI原油期货", ["布伦特原油期货", "WTI原油期货"]),
        ]:
            assets = classify(text)["assets"]
            self.assertIn("原油期货", assets)
            self.assertEqual(specific_assets(assets), expected)

    def test_brent_spot_with_unrelated_contracts(self):
        for text in ("Brent spot prices and Shanghai crude futures",
                     "布伦特原油现货上涨，上海原油期货下跌"):
            self.assertEqual(specific_assets(classify(text)["assets"]), ["布伦特原油", "原油期货"])
        for text in ("Brent crude spot rises and corn futures fall",
                     "布伦特原油现货上涨，玉米期货下跌"):
            self.assertEqual(specific_assets(classify(text)["assets"]), ["布伦特原油", "玉米期货"])

    def test_secondary_categories(self):
        tags = classify("美联储加息，Bitcoin ETF 下跌")["tags"]
        self.assertIn("央行与利率 · 美联储", tags)
        self.assertIn("比特币 · ETF", tags)
        self.assertNotIn("以太坊 · ETF", tags)

    def test_dedup(self):
        key = fingerprint(" https://a ", "BTC   News")
        self.assertEqual(key, fingerprint("https://a", "btc news"))
        self.assertNotEqual(key, fingerprint("https://b", "btc news"))
        self.assertNotEqual(key, fingerprint("https://a", "btc news 2"))
