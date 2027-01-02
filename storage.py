import os
import ssl

import sqlalchemy as sa
from sqlalchemy.engine import URL

metadata = sa.MetaData()
news = sa.Table(
    "news", metadata,
    sa.Column("id", sa.String(64), primary_key=True),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("summary", sa.Text),
    sa.Column("source", sa.String(200)),
    sa.Column("published", sa.DateTime, index=True),
    sa.Column("link", sa.Text),
    sa.Column("tags", sa.JSON),
    sa.Column("assets", sa.JSON),
    sa.Column("score", sa.Integer),
    sa.Column("sentiment", sa.String(8)),
    mysql_charset="utf8mb4",
)

notification_batches = sa.Table(
    "notification_batches", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("created", sa.DateTime, nullable=False),
    sa.Column("stories", sa.JSON, nullable=False),
    mysql_charset="utf8mb4",
)


def connect():
    options = dict(connect_timeout=5, read_timeout=15, write_timeout=15)
    tls = os.getenv("DB_SSL", "true").lower()
    if tls == "true":
        options["ssl"] = ssl.create_default_context(cafile=os.getenv("DB_SSL_CA") or None)
    elif tls != "false":
        raise ValueError("DB_SSL")
    url = URL.create(
        "mysql+pymysql", username=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"],
        host=os.environ["DB_HOST"], port=int(os.environ["DB_PORT"]),
        database=os.environ["DB_NAME"], query={"charset": "utf8mb4"},
    )
    engine = sa.create_engine(url, connect_args=options, pool_pre_ping=True,
                              pool_recycle=600, pool_size=5, pool_timeout=6, hide_parameters=True)
    if tls == "true":
        sa.event.listen(engine, "connect", require_tls)
    return engine


def require_tls(connection, record):
    with connection.cursor() as cursor:
        cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        row = cursor.fetchone()
        if not row or not row[1]:
            raise ssl.SSLError("TLS required")


def explain(error):
    original = getattr(error, "orig", error)
    code = original.args[0] if original.args else None
    reason = {
        1045: "用户名或密码错误，或账号未获访问权限",
        1044: "账号无权访问该数据库",
        1049: "数据库不存在，请在控制台核对 DB_NAME",
        1142: "请检查建表、索引及读写权限",
        2003: "请检查主机、端口、IP 白名单和 SSL 设置",
        2013: "连接中断",
        2006: "连接已断开",
    }.get(code, "请检查 .env、网络及数据库权限")
    if isinstance(original, (ssl.SSLError, OSError)) or "CERTIFICATE" in str(original):
        reason = "请检查 SSL 证书路径、可信 CA 和主机名"
    number = code if isinstance(code, int) else type(original).__name__
    return f"MySQL 异常（{number}）{reason}，服务将自动重试"

prices = sa.Table(
    "prices", metadata,
    sa.Column("asset", sa.String(40), primary_key=True),
    sa.Column("captured", sa.DateTime, primary_key=True),
    sa.Column("price", sa.Numeric(22, 8), nullable=False),
    mysql_charset="utf8mb4",
)

snapshots = sa.Table(
    "snapshots", metadata,
    sa.Column("news_id", sa.String(64), sa.ForeignKey(news.c.id), primary_key=True),
    sa.Column("asset", sa.String(40), primary_key=True),
    sa.Column("captured", sa.DateTime, nullable=False),
    sa.ForeignKeyConstraint(["asset", "captured"], [prices.c.asset, prices.c.captured]),
    mysql_charset="utf8mb4",
)


feed_status = sa.Table(
    "feed_status", metadata,
    sa.Column("source", sa.String(200, collation="utf8mb4_bin"), primary_key=True),
    sa.Column("finished", sa.DateTime, nullable=False),
    sa.Column("success", sa.Boolean, nullable=False),
    mysql_charset="utf8mb4",
)


feed_overrides = sa.Table(
    "feed_overrides", metadata,
    sa.Column("source", sa.String(200, collation="utf8mb4_bin"), primary_key=True),
    sa.Column("url", sa.Text),
    sa.Column("changed", sa.DateTime, nullable=False),
    mysql_charset="utf8mb4",
)
