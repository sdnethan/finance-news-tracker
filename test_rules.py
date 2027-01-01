import unittest

from rules import classify, fingerprint


class RulesTest(unittest.TestCase):
    def test_fed(self):
        result = classify("美联储加息")
        self.assertTrue({"宏观政策", "股市", "比特币", "央行与利率"} <= set(result["tags"]))
        self.assertEqual((result["score"], result["sentiment"]), (4, "利空"))

    def test_markets(self):
        result = classify("A股、港股、美股股指期货上涨，Brent oil futures")
        self.assertEqual(set(result["assets"]), {"A股", "港股", "美股", "股指期货", "商品期货", "布伦特原油"})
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

    def test_dedup(self):
        key = fingerprint(" https://a ", "BTC   News")
        self.assertEqual(key, fingerprint("https://a", "btc news"))
        self.assertNotEqual(key, fingerprint("https://b", "btc news"))
        self.assertNotEqual(key, fingerprint("https://a", "btc news 2"))
