from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from urllib.parse import quote

from sqlalchemy.dialects.mysql import insert

from rules import COMMODITIES, specific_assets
from storage import prices, snapshots

YAHOO = {
    "A股": "000001.SS", "港股": "^HSI", "美股": "^GSPC",
    "布伦特原油": "BZ=F", "股指期货": "ES=F", "商品期货": "GC=F",
}
LABELS = {
    "A股": "上证指数", "港股": "恒生指数", "美股": "标普 500",
    "布伦特原油": "布伦特期货 USD/桶", "股指期货": "E-mini 标普 500",
    "商品期货": "黄金期货 USD/盎司", "BTC": "BTC/USD", "ETH": "ETH/USD",
}


# Use the actual contract for a specific commodity. Unmapped products have no chart.
CONTRACTS = {
    "白银期货": ("SI=F", "白银 USD/盎司"),
    "铜期货": ("HG=F", "铜 USD/磅"),
    "WTI原油期货": ("CL=F", "WTI 原油 USD/桶"),
    "天然气期货": ("NG=F", "天然气 USD/MMBtu"),
    "大豆期货": ("ZS=F", "大豆 美分/蒲式耳"),
    "豆粕期货": ("ZM=F", "豆粕 USD/短吨"),
    "玉米期货": ("ZC=F", "玉米 美分/蒲式耳"),
    "小麦期货": ("ZW=F", "小麦 美分/蒲式耳"),
    "白糖期货": ("SB=F", "原糖 美分/磅"),
}
for asset, (symbol, label) in CONTRACTS.items():
    if asset in COMMODITIES:
        YAHOO[asset] = symbol
        LABELS[asset] = label
PRICE_KEYS = {"黄金期货": "商品期货", "布伦特原油期货": "布伦特原油"}
for contract, key in PRICE_KEYS.items():
    LABELS[contract] = LABELS[key]


def price_key(asset):
    # The original 商品期货 series has always stored GC=F. Keep one history.
    return PRICE_KEYS.get(asset, asset)


def number(value):
    price = Decimal(str(value))
    if not price.is_finite() or price <= 0:
        raise ValueError("Invalid quote")
    return price


def crypto(response):
    data = response.json()
    return {"BTC": number(data["bitcoin"]["usd"]), "ETH": number(data["ethereum"]["usd"])}


def yahoo(response):
    meta = response.json()["chart"]["result"][0]["meta"]
    return number(meta["regularMarketPrice"])


def get_quotes(fetch):
    url = "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum&vs_currencies=usd"
    with ThreadPoolExecutor(max_workers=4) as pool:
        coins = pool.submit(fetch, "CoinGecko", url, crypto)
        futures = {}
        for asset, symbol in YAHOO.items():
            path = quote(symbol, safe="")
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{path}?interval=1d&range=1d"
            futures[asset] = pool.submit(fetch, "Yahoo " + asset, url, yahoo)
        result = dict(coins.result())
        for asset, future in futures.items():
            if price := future.result():
                result[asset] = price
    return result


def save_quotes(db, values, captured, rows):
    if not values:
        return
    points = [dict(asset=asset, captured=captured, price=price) for asset, price in values.items()]
    db.execute(insert(prices).values(points).on_duplicate_key_update(price=prices.c.price))
    links = [dict(news_id=row["id"], asset=asset, captured=captured)
             for row in rows if row["published"] <= captured
             for asset in map(price_key, specific_assets(row["assets"])) if asset in values]
    if links:
        db.execute(insert(snapshots).values(links).on_duplicate_key_update(captured=snapshots.c.captured))
