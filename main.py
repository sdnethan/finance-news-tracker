import asyncio
import csv
import io
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

import sqlalchemy as sa
from pydantic import BaseModel, Field
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from events import event_anchors, events_for, followed_events, timeline
from collector import collect, log, update_history, utcnow
from navigation import ASSET_MENU, CATEGORY_MENU, asset_values, event_assets
from rules import COMMODITIES, SUBCATEGORIES, config, specific_assets
from subscriptions import active_feeds, change_feed
from storage import connect, explain, feed_overrides, feed_status, metadata, news, prices, snapshots
from quotes import LABELS, price_key

engine = None
history_ready = False
wake = asyncio.Event()
state = dict(error="", busy=False, source=None, last=None, added=0, failed=[])


def refresh(source):
    global engine, history_ready
    if engine is None:
        engine = connect()
    metadata.create_all(engine)
    state["error"] = ""
    if not history_ready:
        update_history(engine)
        history_ready = True
    added, failed = collect(engine, source)
    state.update(added=added, failed=failed, last=utcnow())


async def worker():
    loop = asyncio.get_running_loop()
    next_full = loop.time()
    while True:
        wake.clear()
        state["busy"] = True
        try:
            await asyncio.to_thread(refresh, state["source"])
        except Exception as error:
            state["error"] = explain(error)
            log.error(state["error"])
        finally:
            state["busy"] = False
        if state["error"]:
            next_full = loop.time() + 30
        elif state["source"] is None:
            next_full = loop.time() + max(1, config["interval_minutes"]) * 60
        # A manual single-source run must not postpone scheduled full runs.
        state["source"] = None
        delay = max(0, next_full - loop.time())
        try:
            await asyncio.wait_for(wake.wait(), delay)
        except TimeoutError:
            pass


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(worker())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"))


@app.get("/")
def home():
    return FileResponse("static/index.html")


@app.get("/api/status")
def status():
    children = {parent: list(items) for parent, items in SUBCATEGORIES.items()}
    return dict(**state, categories=[*config["categories"], "其他"],
                assets=list(config["instruments"]), commodities=list(COMMODITIES),
                subcategories=children, asset_menu=ASSET_MENU, category_menu=CATEGORY_MENU)


@app.exception_handler(sa.exc.SQLAlchemyError)
async def on_db_error(request, error):
    state["error"] = explain(error)
    wake.set()
    return JSONResponse({"detail": state["error"]}, status_code=503)


def database():
    if engine is None or state["error"]:
        raise HTTPException(503, state["error"] or "正在连接数据库")
    with engine.connect() as db:
        yield db


DB = Annotated[sa.Connection, Depends(database)]


@app.post("/api/refresh", status_code=202)
async def manual(db: DB, source: str | None = None):
    if source is not None and source not in await asyncio.to_thread(active_feeds, db):
        raise HTTPException(404, "订阅不存在，请刷新页面")
    if state["busy"] or wake.is_set():
        raise HTTPException(409, "正在抓取，请稍后重试")
    state.update(busy=True, source=source)
    wake.set()
    return {"scheduled": True}


class Subscription(BaseModel):
    source: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=4096)


@app.post("/api/subscriptions", status_code=201)
def add_subscription(db: DB, item: Subscription):
    return change_feed(db, item.source, item.url)


@app.delete("/api/subscriptions")
def remove_subscription(db: DB, source: str):
    return change_feed(db, source, None)


@app.get("/api/subscriptions")
def subscriptions(db: DB):
    source_key = news.c.source.collate("utf8mb4_bin")
    counts = dict(db.execute(sa.select(source_key, sa.func.count()).group_by(source_key)).all())
    current = sa.select(feed_status).outerjoin(
        feed_overrides, feed_status.c.source == feed_overrides.c.source
    ).where(sa.or_(feed_overrides.c.changed.is_(None), feed_status.c.finished >= feed_overrides.c.changed))
    reports = {row.source: row for row in db.execute(current)}
    items = []
    for source in active_feeds(db):
        report = reports.get(source)
        items.append(dict(source=source, count=counts.get(source, 0),
                          last=report.finished if report else None,
                          success=report.success if report else None))
    return {"items": items}


def filters(q: str = "", category: str = "", asset: str = "", asset_group: str = "",
            start: datetime | None = None, end: datetime | None = None,
            score: int = Query(1, ge=1, le=5)):
    c = news.c
    conditions = [c.score >= score]
    if q:
        conditions.append(sa.or_(c.title.contains(q, autoescape=True),
                                 c.summary.contains(q, autoescape=True)))
    if category:
        conditions.append(sa.func.json_contains(c.tags, json.dumps(category, ensure_ascii=False)))
    if asset_group and (asset or asset_group not in ASSET_MENU):
        raise HTTPException(422, "请选择有效的品种分组或单个品种")
    if asset or asset_group:
        conditions.append(sa.or_(*(
            sa.func.json_contains(c.assets, json.dumps(value, ensure_ascii=False))
            for value in sorted(asset_values(asset, asset_group))
        )))
    for date, lower in ((start, True), (end, False)):
        if date:
            point = date.astimezone(timezone.utc).replace(tzinfo=None) if date.tzinfo else date
            conditions.append(c.published >= point if lower else c.published < point)
    return sa.and_(*conditions)


Filter = Annotated[sa.ColumnElement, Depends(filters)]


@app.get("/api/news")
def stories(db: DB, condition: Filter, page: int = Query(1, ge=1)):
    filtered = sa.select(news).where(condition)
    chronological = (news.c.published.desc(), news.c.id)
    priority = filtered.order_by(news.c.score.desc(), *chronological).limit(1)
    featured = db.execute(priority).mappings().first()
    query = filtered.order_by(*chronological)
    rows = db.execute(query.offset((page - 1) * 40).limit(41)).mappings().all()
    return dict(items=[dict(row) for row in rows[:40]], more=len(rows) > 40,
                featured=dict(featured) if featured else None)


@app.get("/api/news/{story_id}/prices")
def story_prices(story_id: str, db: DB):
    query = sa.select(prices).join(snapshots).where(snapshots.c.news_id == story_id)
    assets = db.scalar(sa.select(news.c.assets).where(news.c.id == story_id)) or []
    relevant = {price_key(asset): asset for asset in specific_assets(assets)}
    first = {}
    for row in db.execute(query.order_by(prices.c.captured)).mappings():
        asset = relevant.get(price_key(row.asset))
        if asset in LABELS and asset not in first:
            first[asset] = dict(row, asset=asset, label=LABELS[asset])
    return list(first.values())


@app.get("/api/events")
def events(db: DB, condition: Filter, page: int = Query(1, ge=1),
           asset: str = "", asset_group: str = ""):
    groups = events_for(db, condition)
    allowed = event_assets(asset, asset_group)
    if allowed:
        groups = [group for group in groups if group["asset"] in allowed]
    items = []
    for group in groups[(page - 1) * 40:page * 40]:
        group["anchors"] = event_anchors(group)
        group["count"] = len(group.pop("ids"))
        items.append(group)
    return dict(items=items, more=len(groups) > page * 40)


def find_event(db, event_id):
    for _, group in followed_events(events_for(db, sa.true()), [event_id]):
        return group
    raise HTTPException(404, "事件已更新，请返回列表重新选择")


@app.get("/api/events/{event_id}")
def event_detail(event_id: str, db: DB):
    event = find_event(db, event_id)
    return dict(**timeline(db, event), id=event["id"], anchors=event_anchors(event))


def csv_value(value):
    if isinstance(value, list):
        value = "、".join(value)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@app.get("/api/export")
def export(db: DB, condition: Filter, event: str = ""):
    if event:
        condition = news.c.id.in_(find_event(db, event)["ids"])
    c = news.c
    query = sa.select(c.published, c.source, c.title, c.summary, c.link, c.assets,
                      c.tags, c.score, c.sentiment).where(condition).order_by(c.published.desc())

    def generate():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        yield "\ufeff发布时间(UTC),来源,标题,摘要,链接,品种,分类,重要度,情绪\r\n"
        with db.execute(query.execution_options(yield_per=500)) as rows:
            for row in rows:
                writer.writerow([csv_value(value) for value in row])
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate()

    return StreamingResponse(generate(), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=news.csv"})


@app.post("/api/following")
def following(db: DB, condition: Filter, selections: dict[str, list[str]],
              page: int = Query(1, ge=1), download: bool = False):
    assets = set(selections.get("asset", []))
    for group in selections.get("asset_group", []):
        assets.update(asset_values("", group))

    matches = []
    for column, values in ((news.c.assets, assets), (news.c.tags, set(selections.get("category", [])))):
        for value in values:
            matches.append(sa.func.json_contains(column, json.dumps(value, ensure_ascii=False)))

    event_ids = selections.get("event", [])
    resolved = {}
    if event_ids:
        story_ids = set()
        for anchor, event in followed_events(events_for(db, sa.true()), event_ids):
            resolved[anchor] = event["id"]
            story_ids.update(event["ids"])
        matches.append(news.c.id.in_(story_ids))

    condition = sa.and_(condition, sa.or_(sa.false(), *matches))
    if download:
        return export(db, condition)
    return dict(**stories(db, condition, page), resolved=resolved)
