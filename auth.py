"""Accounts live in MySQL. The single app process owns short-lived login sessions."""
import argparse
import hashlib
import os
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from getpass import getpass
from threading import BoundedSemaphore, Lock

import sqlalchemy as sa
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError

from storage import connect, metadata

accounts = sa.Table(
    "accounts", metadata,
    sa.Column("username", sa.String(48, collation="utf8mb4_bin"), primary_key=True),
    sa.Column("salt", sa.BINARY(16), nullable=False),
    sa.Column("password_hash", sa.BINARY(32), nullable=False),
    mysql_charset="utf8mb4",
)
# Legacy accounts have no row and keep their original browser storage keys.
account_ids = sa.Table(
    "account_ids", metadata,
    sa.Column("username", sa.String(48, collation="utf8mb4_bin"),
              sa.ForeignKey(accounts.c.username, ondelete="CASCADE"), primary_key=True),
    sa.Column("account_id", sa.String(32), nullable=False),
    mysql_charset="utf8mb4",
)

# A singleton records the initial choice independently of later environment edits.
administrator = sa.Table(
    "administrator", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("username", sa.String(48, collation="utf8mb4_bin"),
              sa.ForeignKey(accounts.c.username), nullable=False),
    mysql_charset="utf8mb4",
)
COOKIE = "jingcai_session"
LIFETIME = 12 * 3600


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,48}$")
    password: str = Field(min_length=10, max_length=256, pattern=r"^[^\r\n]+$", repr=False)


# Bound concurrent scrypt memory use in FastAPI's worker pool.
hash_slots = BoundedSemaphore(2)


def derive(password, salt):
    if not hash_slots.acquire(blocking=False):
        raise HTTPException(429, "登录繁忙，请稍后重试")
    try:
        return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3,
                              maxmem=64 * 1024**2, dklen=32)
    finally:
        hash_slots.release()


def save_account(db, credentials, replace=False):
    salt = secrets.token_bytes(16)
    digest = derive(credentials.password, salt)
    if replace:
        result = db.execute(accounts.update().where(
            accounts.c.username == credentials.username
        ).values(salt=salt, password_hash=digest))
        if not result.rowcount:
            raise HTTPException(404, "账号不存在")
        return
    statement = accounts.insert().values(username=credentials.username, salt=salt, password_hash=digest)
    try:
        db.execute(statement)
        db.execute(account_ids.insert().values(username=credentials.username,
                                               account_id=secrets.token_hex(16)))
    except sa.exc.IntegrityError:
        raise HTTPException(409, "用户名已存在") from None


class AdminConfigError(Exception):
    pass


def initialize_admin(db):
    if db.scalar(sa.select(administrator.c.username).where(administrator.c.id == 1)):
        return
    # Upgrades retain the original administrator, even when the template changes.
    username = db.scalar(sa.select(accounts.c.username).where(accounts.c.username == "admin"))
    if username is None:
        username = os.getenv("ADMIN_USERNAME", "")
        password = os.getenv("ADMIN_PASSWORD", "")
        if not username and not password:
            return  # Still support interactive setup via auth.py admin.
        try:
            credentials = Credentials(username=username, password=password)
        except ValidationError:
            raise AdminConfigError(
                "请检查 ADMIN_USERNAME（1～48 位英文、数字、点、下划线或短横线）"
                "和 ADMIN_PASSWORD（单行，10～256 个字符）"
            ) from None
        try:
            save_account(db, credentials)
        except HTTPException as error:
            if error.status_code != 409:
                raise
            raise AdminConfigError("ADMIN_USERNAME 已被占用，请配置新用户名") from None
    db.execute(administrator.insert().values(id=1, username=username))


@dataclass(frozen=True)
class Session:
    username: str
    expires: float
    is_admin: bool
    account_id: str


sessions = {}
session_lock = Lock()


def signed_in(request: Request):
    token = request.cookies.get(COOKIE)
    with session_lock:
        session = sessions.get(token)
        if not session or session.expires <= time.monotonic():
            sessions.pop(token, None)
            raise HTTPException(401, "请登录")
    return session


def admin(session: Session = Depends(signed_in)) -> Session:
    if not session.is_admin:
        raise HTTPException(403, "仅管理员可执行此操作")
    return session


def delete_reader(db, username, account_id, manager):
    if username == manager.username:
        raise HTTPException(403, "不能删除管理员账号")
    with db.begin():
        user = db.scalar(sa.select(accounts.c.username).where(
            accounts.c.username == username
        ).with_for_update())
        if user is None:
            raise HTTPException(404, "用户不存在")
        current_id = db.scalar(sa.select(account_ids.c.account_id).where(
            account_ids.c.username == username
        )) or "legacy"
        if current_id != account_id:
            raise HTTPException(409, "该账号已变更，请重新打开用户管理")
        db.execute(accounts.delete().where(accounts.c.username == username))
        # Revoke before releasing the row lock so a recreated user keeps its own sessions.
        with session_lock:
            for token in [key for key, session in sessions.items() if session.username == username]:
                del sessions[token]


# Keep a bounded one-minute attempt window per client and username in this single-process app.
attempts = OrderedDict()
verifying = set()


def login_user(db, credentials, request: Request, response: Response):
    client = request.client.host if request.client else "unknown"
    limits = ((client, 30), ((client, credentials.username), 5))
    with session_lock:
        now = time.monotonic()
        # Leave a hashing slot available to other clients even when usernames vary.
        if client in verifying:
            raise HTTPException(429, "登录验证中，请稍后重试")
        for key, limit in limits:
            recent = [t for t in attempts.get(key, []) if t > now - 60]
            if len(recent) >= limit:
                raise HTTPException(429, "登录尝试次数过多，请稍后重试")
        verifying.add(client)
    failed = False
    try:
        row = db.execute(sa.select(accounts).where(
            accounts.c.username == credentials.username
        )).first()
        digest = derive(credentials.password, row.salt if row else bytes(16))
        failed = not row or not secrets.compare_digest(digest, row.password_hash)
        if failed:
            raise HTTPException(401, "用户名或密码错误")
    finally:
        with session_lock:
            verifying.remove(client)
            if failed:
                for key, limit in limits:
                    recent = [t for t in attempts.pop(key, []) if t > now - 60]
                    attempts[key] = recent + [now]
                    if len(attempts) > 4096:
                        attempts.popitem(last=False)
    now = time.monotonic()
    # A locking read sees any deletion or recreation committed during verification.
    current = db.scalar(sa.select(accounts.c.password_hash).where(
        accounts.c.username == row.username
    ).with_for_update())
    if current != row.password_hash:
        raise HTTPException(401, "账号已变更，请重新登录")
    account_id = db.scalar(sa.select(account_ids.c.account_id).where(
        account_ids.c.username == row.username
    )) or "legacy"
    owner = db.scalar(sa.select(administrator.c.username).where(administrator.c.id == 1))
    token = secrets.token_urlsafe(32)
    with session_lock:
        for key in [key for key, session in sessions.items() if session.expires <= now]:
            del sessions[key]
        sessions.pop(request.cookies.get(COOKIE), None)
        sessions[token] = Session(row.username, now + LIFETIME, row.username == (owner or "admin"), account_id)
    response.set_cookie(COOKIE, token, max_age=LIFETIME, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")
    return {"username": row.username}


def logout_user(request: Request, response: Response):
    with session_lock:
        sessions.pop(request.cookies.get(COOKIE), None)
    response.delete_cookie(COOKIE, httponly=True, samesite="strict")
    return {"ok": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="创建鲸财资讯账号")
    parser.add_argument("username")
    parser.add_argument("--reset", action="store_true", help="重设密码")
    args = parser.parse_args()
    password = getpass("输入密码（10 至 256 个字符）：")
    if password != getpass("确认密码："):
        parser.error("两次输入的密码不同")
    try:
        credentials = Credentials(username=args.username, password=password)
    except ValidationError:
        parser.error("用户名仅允许英文字母、数字、点、下划线和短横线，密码长度 10 至 256")
    engine = connect()
    accounts.create(engine, checkfirst=True)
    account_ids.create(engine, checkfirst=True)
    with engine.begin() as db:
        try:
            save_account(db, credentials, args.reset)
        except HTTPException as error:
            parser.error(error.detail)
    print("账号已保存" + ("，请重启 app 以注销已有会话" if args.reset else ""))
