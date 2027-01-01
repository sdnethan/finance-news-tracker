# 财讯脉络

中文财经 RSS 阅读器。Python 3.12、FastAPI、SQLAlchemy 和外部 MySQL 8，浏览器端无需构建。

## 一键运行

安装 Docker 和 Compose v2 或更新版本。在项目根目录执行 `cp .env.example .env`，按下表编辑本地 .env。使用已创建的空库，给专用账号该库的 SELECT、INSERT、UPDATE、CREATE、INDEX、REFERENCES 权限。应用首次启动自动建表，只连接指定库。请勿提交 .env 或把密码发到聊天中。

|变量|填写说明|
|---|---|
|DB_HOST|云数据库可达的域名，不带协议、路径或端口。开启 SSL 时应匹配证书|
|DB_PORT|控制台连接端口，通常为 3306|
|DB_USER|数据库账号|
|DB_PASSWORD|原始密码，无需 URL 编码。用单引号包裹以保留 $、# 等字符，内部单引号写成 `\'`|
|DB_NAME|控制台已创建的数据库名，建议 utf8mb4|
|DB_SSL|true 开启 TLS 并校验证书和主机名，false 关闭|
|DB_SSL_CA|使用系统信任的 CA 时留空。私有 CA 下载到项目 certs/cloud.pem，确保容器用户可读，此处填 /certs/cloud.pem|

在运行 Docker 的主机查询公网出口 IPv4（例如 `curl -4 https://api.ipify.org`）。进入云数据库控制台的实例 → 网络/安全 → 白名单或安全组，添加该 IP/32，允许访问 DB_PORT 并保存。使用公网连接时确认公网端点已启用。经 NAT 或 VPN 时填写实际出口地址，动态 IP 变化后需更新。走内网时确保主机能路由到数据库并放行实际内网来源。

```sh
docker compose up -d
```

打开 http://localhost:8000 。仅绑定本机，Compose 只有 app。启动即抓取，之后默认每 15 分钟一次。点击“立即抓取”手动执行，同一时间只跑一轮。失败的源每轮最多请求三次。用 `docker compose logs -f app` 查看失败来源和状态码。数据库异常时页面显示原因，后台每 30 秒重试，连接池在借出前检测断线。修改 .env 后执行 `docker compose up -d --force-recreate`，代码更新后执行 `docker compose up -d --build`。停止用 `docker compose down`。

## 新闻源和规则

在 config.toml 的 [feeds] 段内增加一行 `"来源名" = "https://example.org/feed.xml"`，删除对应行即可移除。使用公开 RSS/Atom 地址，部分提供商会限流。订阅请遵循来源条款。顶层 interval_minutes 为抓取间隔（最少 1 分钟）。修改后运行 `docker compose restart app`。

[categories] 和 [instruments] 分别配置分类和品种，中英文关键词匹配标题和前 600 字纯文本摘要。未匹配归其他。基础 1 分，命中分类加 1，涉及品种或多个分类再加 1，major 和 critical 分别覆盖到 4、5 分。positive 和 negative 同时命中或都未命中为中性。改规则仅影响新消息。

按链接和标题组合的 SHA-256 主键去重，标题忽略大小写、合并空白。发布时间缺失时使用更新时间或抓取时间，数据库按 UTC 保存，界面按浏览器本地时间显示。日期范围包含首尾两天。分类与去重测试执行 `docker compose exec app python -m unittest -v`。

## 行情

每轮抓取记录一组最新可用价格，按抓取时间存储。消息关联首次在订阅中看到它并成功获取的对应品种报价。重复抓取保留首次快照，同时积累后续走势。历史消息首次导入时的快照代表导入时的行情。休市或数据商延迟时可能为上次成交价。若报价缺失页面会提示，新闻仍可入库。

CoinGecko simple/price 提供 BTC、ETH 美元价。Yahoo Finance chart 提供上证指数 000001.SS、恒生指数 ^HSI、标普 500 ^GSPC 和布伦特期货 BZ=F。股指期货和商品期货用 ES=F 和 GC=F 作为代表，详情显示具体名称。免费接口可能限流。

## 事件追溯与导出

点击“事件追溯”进入事件列表，选择一项查看时间线。按 config.toml 的 [topics] 关键词和品种分组，按发布时间排序，相邻消息间隔超过 window_hours（默认 72 小时）则拆分。无主题词时按品种聚合，无品种时按主题聚合，两者都缺失则仅保留在消息流。同一消息可进入多个事件。规则聚合可能把同一品种的不同进展归在一起。每次查询根据数据库中的新闻重新计算，数据量大时可能变慢。

筛选只需匹配事件中的一条消息，点开后显示完整时间线。图上橙线为发布时间，绿色点线为从首条消息至末条后一个窗口内已采集的该品种行情，移动指针可查看采集时间和价格。尚无采集数据时不补造历史价格。无品种的事件只显示新闻。

“导出消息 CSV”下载所有符合当前筛选条件的消息，“导出本事件 CSV”下载完整事件消息。文件使用带 BOM 的 UTF-8，时间为 UTC。
