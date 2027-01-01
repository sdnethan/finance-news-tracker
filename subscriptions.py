"""Configured feeds plus persistent additions and removals made in the UI."""
import asyncio
import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock

import httpx
import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.dialects.mysql import insert

from rules import config
from storage import feed_overrides

edit_lock = Lock()
# asyncio.run waits for its default executor on shutdown. A DNS lookup can
# outlive a request, so use a separate bounded pool for system DNS.
dns_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rss-dns")
FETCH_DEADLINE = 15


def active_feeds(db):
    feeds = config["feeds"].copy()
    for row in db.execute(sa.select(feed_overrides)):
        if row.url is None:
            feeds.pop(row.source, None)
        else:
            feeds[row.source] = row.url
    return feeds


def public_address(url):
    if url.scheme not in ("http", "https") or not url.host or url.userinfo:
        raise ValueError("请输入公开的 HTTP 或 HTTPS 订阅地址")
    addresses = socket.getaddrinfo(url.host, url.port, type=socket.SOCK_STREAM)
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise ValueError("订阅地址必须指向公网")
    return addresses[0][4][0]


async def fetch_public_feed(address, headers):
    # Pin the checked address for the connection and validate every redirect.
    url = httpx.URL(address)
    loop = asyncio.get_running_loop()
    async with asyncio.timeout(FETCH_DEADLINE):
        for _ in range(6):
            ip = await loop.run_in_executor(dns_pool, public_address, url)
            host = url.raw_host.decode("ascii")
            # Isolate each origin so a connection pinned to the same IP cannot
            # be reused across host names after a redirect.
            async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
                async with client.stream("GET", url.copy_with(host=ip),
                                         headers={**headers, "Host": url.netloc.decode("ascii")},
                                         extensions={"sni_hostname": host}) as response:
                    if response.has_redirect_location:
                        url = url.join(response.headers["location"])
                        continue
                    response.raise_for_status()
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > 10 * 1024 * 1024:
                            raise ValueError("RSS 文件过大")
                    return httpx.Response(response.status_code, content=bytes(content),
                                          request=response.request)
    raise ValueError("重定向次数过多")


def change_feed(db, source, address):
    source = source.strip()
    if not source or len(source) > 200 or any(not c.isprintable() for c in source):
        raise HTTPException(422, "请输入 1 至 200 字的订阅名称")
    url = None
    if address is not None:
        try:
            url = httpx.URL(address.strip()).copy_with(fragment=None)
            public_address(url)
        except (httpx.InvalidURL, ValueError, OSError, UnicodeError):
            raise HTTPException(422, "请输入有效的公网 RSS 或 Atom 地址") from None
    # The single app worker serializes the duplicate check with the write.
    with edit_lock, db.begin():
        feeds = active_feeds(db)
        if url is None:
            if source not in feeds:
                raise HTTPException(404, "订阅已移除")
        elif source in feeds or any(url == httpx.URL(value) for value in feeds.values()):
            raise HTTPException(409, "订阅名称或地址已存在")
        value = str(url) if url else None
        changed = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        statement = insert(feed_overrides).values(source=source, url=value, changed=changed)
        db.execute(statement.on_duplicate_key_update(url=value, changed=changed))
    return {"source": source}
