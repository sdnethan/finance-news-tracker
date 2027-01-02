import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlsplit

import feedparser
import httpx
import sqlalchemy as sa
from bs4 import BeautifulSoup
from sqlalchemy.dialects.mysql import insert

from rules import classify, config, fingerprint
from storage import feed_status, news, notification_batches
from subscriptions import active_feeds, edit_lock, fetch_public_feed
from quotes import get_quotes, save_quotes, YAHOO

log = logging.getLogger("uvicorn.error")


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def fetch(name, url, parse, *, public_feed=False):
    for attempt in range(3):
        try:
            headers = {"User-Agent": "Mozilla/5.0 FinanceTracker/1.0"}
            if public_feed:
                response = asyncio.run(fetch_public_feed(url, headers))
            else:
                response = httpx.get(url, timeout=8, follow_redirects=True, headers=headers)
            response.raise_for_status()
            return parse(response)
        except Exception as error:
            status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else ""
            log.warning("%s 第 %d 次请求失败 %s %s", name, attempt + 1, type(error).__name__, status)
            if attempt < 2:
                time.sleep(2 ** attempt)
    return []


def read_feed(item):
    source, url = item

    def parse(response):
        entries = feedparser.parse(response.content).entries
        if not entries:
            raise ValueError("empty RSS")
        return entries

    rows = {}
    for entry in fetch(source, url, parse, public_feed=config["feeds"].get(source) != url):
        try:
            title = entry.get("title", "").strip()[:1000]
            link = entry.get("link", "").strip()
            if not title or urlsplit(link).scheme not in ("http", "https") or len(link) > 4096:
                continue
            key = fingerprint(link, title)
            date = entry.get("published_parsed") or entry.get("updated_parsed")
            summary = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text(" ", strip=True)[:600]
            rows[key] = dict(id=key, title=title, link=link, source=source, summary=summary,
                             published=datetime(*date[:6]) if date else utcnow(),
                             **classify(title + "\n" + summary))
        except (TypeError, ValueError, OverflowError):
            log.warning("%s 跳过格式错误的条目", source)
    return rows


def fetch_subscription(item):
    try:
        rows = read_feed(item)
    except Exception as error:
        log.warning("%s 解析失败 %s", item[0], type(error).__name__)
        rows = {}
    return rows, utcnow()


def collect(engine, source=None):
    rows = {}
    failed = []
    results = []
    with engine.connect() as db:
        feeds = active_feeds(db)
    if source is not None:
        feeds = {source: feeds[source]} if source in feeds else {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        pending = pool.submit(get_quotes, fetch)
        for name, (batch, finished) in zip(feeds, pool.map(fetch_subscription, feeds.items())):
            results.append(dict(source=name, finished=finished, success=bool(batch)))
            if not batch:
                failed.append(name)
            rows.update(batch)
    quotes = pending.result()
    captured = utcnow()
    observed = list(rows.values())
    failed.extend("行情 " + key for key in [*YAHOO, "BTC", "ETH"] if key not in quotes)
    with edit_lock, engine.begin() as db:
        current = active_feeds(db)
        results = [result for result in results
                   if current.get(result["source"]) == feeds[result["source"]]]
        known = db.scalars(sa.select(news.c.id).where(news.c.id.in_(list(rows))))
        for key in known:
            del rows[key]
        if rows:
            statement = insert(news).values(list(rows.values()))
            db.execute(statement.on_duplicate_key_update(id=news.c.id))
            important = sorted((row for row in rows.values() if row["score"] >= 4),
                               key=lambda row: (row["score"], row["published"]), reverse=True)
            if important:
                stories = [{key: row[key] for key in ("id", "title", "source", "score")}
                           for row in important]
                db.execute(notification_batches.insert().values(created=captured, stories=stories))
        save_quotes(db, quotes, captured, observed)
        if results:
            report = insert(feed_status).values(results)
            db.execute(report.on_duplicate_key_update(
                finished=report.inserted.finished, success=report.inserted.success
            ))
    log.info("新增 %d 条，失败源 %s", len(rows), failed)
    return len(rows), failed


def update_history(engine):
    """Refresh stored labels in bounded batches when starting with existing news."""
    last_id = ""
    c = news.c
    while True:
        query = sa.select(c.id, c.title, c.summary, c.tags, c.assets).where(
            c.id > last_id
        ).order_by(c.id).limit(500)
        with engine.connect() as db:
            rows = db.execute(query).all()
        if not rows:
            return
        updates = []
        for row in rows:
            result = classify(row.title + "\n" + (row.summary or ""))
            if (row.tags, row.assets) != (result["tags"], result["assets"]):
                updates.append(dict(key_id=row.id, tags=result["tags"], assets=result["assets"]))
        if updates:
            with engine.begin() as db:
                db.execute(news.update().where(c.id == sa.bindparam("key_id")), updates)
        last_id = rows[-1].id
