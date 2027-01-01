from datetime import timedelta

import sqlalchemy as sa

from quotes import LABELS, price_key
from rules import config, fingerprint, matches, specific_assets
from storage import news, prices


def group_events(rows, hours):
    active = {}
    groups = []
    for row in rows:
        text = row.title + " " + row.summary
        topics = [key for key, words in config["topics"].items() if matches(text, words)]
        assets = specific_assets(row.assets) or [""]
        if not topics and not row.assets:
            continue
        for topic in topics or [""]:
            for asset in assets:
                key = (topic, asset)
                event = active.get(key)
                if event is None or row.published - event["end"] > timedelta(hours=hours):
                    name = " · ".join(filter(None, [asset, topic]))
                    event = dict(id=fingerprint(row.id, name), name=name, asset=asset,
                                 start=row.published, ids=[], score=0, matched=False)
                    active[key] = event
                    groups.append(event)
                event.update(end=row.published, title=row.title, score=max(event["score"], row.score))
                event["matched"] |= bool(row.selected)
                event["ids"].append(row.id)
    return sorted((e for e in groups if e["matched"]), key=lambda e: e["end"], reverse=True)


def events_for(db, condition):
    c = news.c
    query = sa.select(c.id, c.title, c.summary, c.assets, c.published, c.score,
                      condition.label("selected")).order_by(c.published, c.id)
    return group_events(db.execute(query.execution_options(yield_per=500)), config["window_hours"])


def timeline(db, event):
    query = sa.select(news).where(news.c.id.in_(event["ids"])).order_by(news.c.published, news.c.id)
    items = [dict(row) for row in db.execute(query).mappings()]
    series = []
    asset = event["asset"]
    if asset in LABELS:
        stop = event["end"] + timedelta(hours=config["window_hours"])
        query = sa.select(prices).where(
            prices.c.asset == price_key(asset), prices.c.captured.between(event["start"], stop)
        ).order_by(prices.c.captured)
        series = [dict(row) for row in db.execute(query).mappings()]
    return dict(name=event["name"], items=items, prices=series, label=LABELS.get(asset))


def event_anchors(group):
    return [fingerprint(story_id, group["name"]) for story_id in group["ids"]]


def followed_events(groups, event_ids):
    # A late arrival can prepend a story or join two windows. An old first
    # story still identifies the window it now belongs to.
    requested = set(event_ids)
    for group in groups:
        for anchor in event_anchors(group):
            if anchor in requested:
                yield anchor, group
                requested.remove(anchor)
                if not requested:
                    return
