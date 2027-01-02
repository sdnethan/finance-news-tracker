import hashlib
import re
import tomllib
from functools import cache

with open("config.toml", "rb") as file:
    config = tomllib.load(file)


def fingerprint(link, title):
    normalized = " ".join(title.split()).casefold()
    return hashlib.sha256(f"{link.strip()}\n{normalized}".encode()).hexdigest()


@cache
def keyword_pattern(words):
    patterns = []
    for word in words:
        pattern = re.escape(word)
        if word in ("上證", "深證", "上证", "深证"):
            # Exclude common non-index nouns without limiting market verbs.
            pattern += r"(?!券|明|供|據|据|書|书|件|人|[實实](?![現现時时])|言|物|照|號|号)"
        if word.isascii():
            pattern = rf"(?<![a-z0-9]){pattern}(?![a-z0-9])"
        patterns.append(pattern)
    return re.compile("|".join(patterns), re.I)


def matches(text, words):
    return bool(words and keyword_pattern(tuple(words)).search(text))


COMMODITIES = config.get("commodities", {})
SUBCATEGORIES = config.get("subcategories", {})


CRUDE_CONTRACTS = {"布伦特原油期货", "WTI原油期货"}


def specific_assets(assets):
    if not any(asset in COMMODITIES for asset in assets):
        return assets
    excluded = {"商品期货"}
    if "布伦特原油期货" in assets:
        excluded.add("布伦特原油")
    if CRUDE_CONTRACTS.intersection(assets):
        excluded.add("原油期货")
    return [asset for asset in assets if asset not in excluded]


def sublabels(text, tags, assets):
    labels = []
    for parent in tags:
        for name, words in SUBCATEGORIES.get(parent, {}).items():
            if name in assets or matches(text, words):
                labels.append(f"{parent} · {name}")
    return labels


# Only unqualified names can inherit a shared spot or futures qualifier.
BARE_PRODUCTS = tuple(
    word for terms in COMMODITIES.values() for word in terms
    if not matches(word, config["categories"].get("期货", []))
)


def futures_clauses(text):
    # A bare commodity before a comma shares the following list's qualifier.
    boundary = r"[；;。！？!?\n]|(?<!\d)\.\s|\b(?:as|while|whereas|but|versus|vs)\b"
    for sentence in re.split(boundary, text, flags=re.I):
        pending = []
        for part in re.split("[，,]", sentence):
            part = part.strip()
            if BARE_PRODUCTS and keyword_pattern(BARE_PRODUCTS).fullmatch(part):
                pending.append(part)
                continue
            yield "、".join([*pending, part])
            pending.clear()


@cache
def spot_list_pattern():
    product = "(?:" + keyword_pattern(BARE_PRODUCTS).pattern + ")"
    separator = r"\s*(?:、|和|及|与|與|and|&)\s*"
    return re.compile(rf"{product}(?:{separator}{product})*\s*(?:现货|現貨|spot\b)", re.I)


def futures_products(text):
    # Limit a futures mention to its own clause. Keep coordinated lists
    # (黄金、白银及铜期货) but discard explicitly spot-priced products.
    products = set()
    for clause in futures_clauses(text):
        if not matches(clause, config["categories"].get("期货", [])):
            continue
        # Remove compound spot references before matching their shorter aliases.
        clause = re.sub(
            r"(?:现货|現貨)(?:布[伦倫]特|布油|美油|WTI)?原油|"
            r"(?:布[伦倫]特|布油|美油|WTI)?原油(?:现货|現貨)|"
            r"\bspot\s+(?:brent|wti)(?:\s+crude)?(?:\s+oil)?\b|"
            r"\b(?:brent|wti)\s+spot(?:\s+crude)?(?:\s+oil)?\b|"
            r"\b(?:brent|wti)(?:\s+crude)?(?:\s+oil)?\s+spot\b",
            " ", clause, flags=re.I,
        )
        if BARE_PRODUCTS:
            clause = spot_list_pattern().sub(" ", clause)
        for name, words in COMMODITIES.items():
            if not words:
                continue
            for hit in keyword_pattern(tuple(words)).finditer(clause):
                before, after = clause[:hit.start()], clause[hit.end():]
                if re.search(r"(?:现货|現貨|\bspot)\s*$", before, re.I):
                    continue
                if re.match(r"\s*(?:现货|現貨|spot\b)", after, re.I):
                    continue
                products.add(name)
                break
    if CRUDE_CONTRACTS.intersection(products):
        products.add("原油期货")
    return [name for name in COMMODITIES if name in products]


def classify(text):
    def labels(section):
        return [label for label, words in config[section].items() if matches(text, words)]

    tags = labels("categories")
    assets = labels("instruments")
    if "期货" in tags or "商品期货" in assets:
        products = futures_products(text)
        if products and "商品期货" not in assets:
            assets.append("商品期货")
        assets.extend(products)
    for asset in assets:
        if asset in ("A股", "美股", "港股"):
            tags.append("股市")
        elif "期货" in asset:
            tags.append("期货")
    tags = list(dict.fromkeys(tags))
    direction = matches(text, config["positive"]) - matches(text, config["negative"])
    score = 1 + bool(tags) + bool(assets or len(tags) > 1)
    if matches(text, config["major"]):
        score = 4
    if matches(text, config["critical"]):
        score = 5
    tags.extend(sublabels(text, tags, assets))
    return dict(tags=tags or ["其他"], assets=assets, score=score,
                sentiment={1: "利好", 0: "中性", -1: "利空"}[direction])
