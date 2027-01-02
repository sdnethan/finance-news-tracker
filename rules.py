import hashlib
import re
import tomllib

with open("config.toml", "rb") as file:
    config = tomllib.load(file)


def fingerprint(link, title):
    normalized = " ".join(title.split()).casefold()
    return hashlib.sha256(f"{link.strip()}\n{normalized}".encode()).hexdigest()


def matches(text, words):
    for word in words:
        pattern = re.escape(word)
        if word in ("上證", "深證", "上证", "深证"):
            # Exclude common non-index nouns without limiting market verbs.
            pattern += r"(?!券|明|供|據|据|書|书|件|人|[實实](?![現现時时])|言|物|照|號|号)"
        if word.isascii():
            pattern = rf"(?<![a-z0-9]){pattern}(?![a-z0-9])"
        if re.search(pattern, text, re.I):
            return True
    return False


def classify(text):
    def labels(section):
        return [label for label, words in config[section].items() if matches(text, words)]

    tags = labels("categories")
    assets = labels("instruments")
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
    return dict(tags=tags or ["其他"], assets=assets, score=score,
                sentiment={1: "利好", 0: "中性", -1: "利空"}[direction])
