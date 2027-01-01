import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated

import sqlalchemy as sa
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from collector import collect, log, utcnow
from rules import config
from storage import connect, explain, metadata, news

engine = None
wake = asyncio.Event()
state = dict(error="", busy=False, last=None, added=0, failed=[])


def refresh():
    global engine
    if engine is None:
        engine = connect()
    metadata.create_all(engine)
    state["error"] = ""
    added, failed = collect(engine)
    state.update(added=added, failed=failed, last=utcnow())


async def worker():
    while True:
        wake.clear()
        state["busy"] = True
        try:
            await asyncio.to_thread(refresh)
        except Exception as error:
            state["error"] = explain(error)
            log.error(state["error"])
        finally:
            state["busy"] = False
        delay = 30 if state["error"] else max(1, config["interval_minutes"]) * 60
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
    return dict(**state, categories=[*config["categories"], "其他"], assets=list(config["instruments"]))


@app.post("/api/refresh", status_code=202)
async def manual():
    if not state["busy"]:
        wake.set()
    return {"scheduled": True}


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


def filters(q: str = "", category: str = "", asset: str = "",
            start: datetime | None = None, end: datetime | None = None,
            score: int = Query(1, ge=1, le=5)):
    c = news.c
    conditions = [c.score >= score]
    if q:
        conditions.append(sa.or_(c.title.contains(q, autoescape=True),
                                 c.summary.contains(q, autoescape=True)))
    for column, value in ((c.tags, category), (c.assets, asset)):
        if value:
            conditions.append(sa.func.json_contains(column, json.dumps(value, ensure_ascii=False)))
    for date, lower in ((start, True), (end, False)):
        if date:
            point = date.astimezone(timezone.utc).replace(tzinfo=None) if date.tzinfo else date
            conditions.append(c.published >= point if lower else c.published < point)
    return sa.and_(*conditions)


Filter = Annotated[sa.ColumnElement, Depends(filters)]


@app.get("/api/news")
def stories(db: DB, condition: Filter, page: int = Query(1, ge=1)):
    query = sa.select(news).where(condition).order_by(news.c.published.desc(), news.c.id)
    rows = db.execute(query.offset((page - 1) * 40).limit(41)).mappings().all()
    return dict(items=[dict(row) for row in rows[:40]], more=len(rows) > 40)


@app.get("/api/news/{story_id}/prices")
def story_prices(story_id: str, db: DB):
    from quotes import LABELS
    from storage import prices, snapshots

    query = sa.select(prices).join(snapshots).where(snapshots.c.news_id == story_id)
    return [dict(**row, label=LABELS[row.asset]) for row in db.execute(query).mappings()]
