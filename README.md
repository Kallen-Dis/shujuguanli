# 页间 · PostgreSQL 读书社区

当代数据管理第二次大作业 · [项目仓库](https://github.com/Kallen-Dis/shujuguanli) · [数据库设计与 ER 图](docs/数据库设计.md) · [测试记录](docs/测试记录.md) · [AI 使用日志](docs/AI使用日志.md) · [项目完成报告](docs/项目完成报告.pdf)

18 本书、18 个标签、54 条图书标签关系、36 条匿名短评摘录。书目来自豆瓣读书公开页面，网页使用本地 CSS 书封。阅读状态、评分与短评可独立维护，支持书单、点赞、关注、粉丝和动态。所有业务数据存入 PostgreSQL。

![图书发现页](docs/home.png)

## Windows 本地启动

实测 Python 3.13、PostgreSQL 14.5、PowerShell。安装 PostgreSQL 时保留命令行工具与 pg_trgm 扩展文件。在仓库根目录打开 PowerShell，首次安装依赖并启动。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe local.py run
```

访问 [http://127.0.0.1:8072/](http://127.0.0.1:8072/)。在本次开发电脑上，系统 Python 已有全部依赖，也可直接执行 `python local.py run`。后续启动只需最后一条命令。应用端口可用 `--port 8073` 修改。登录会话使用随机签名密钥，默认重启应用后重新登录。

- 默认优先使用环境变量 `PG_BIN`，其次使用 PATH，Windows 另检查 `C:\Program Files\PostgreSQL\14\bin`。安装在其他目录时先执行例如 `$env:PG_BIN='D:\PostgreSQL\16\bin'`。
- `python local.py init` 可单独建库和导入。首次执行在 `.local/pg` 创建独立实例，使用随机密码和 SCRAM 认证，仅监听 127.0.0.1:55482。程序创建 books 库，在同一事务内执行 schema.sql 和 database.py 的样例导入。run 已包含 init，重复启动会刷新样例元数据，保留读者及其所有互动。
- 服务器运行时用 Ctrl+C 停止网页，执行 `python local.py stop` 关闭本项目独立数据库。启动异常先查看 `.local/postgres.log`。请保留 .local 内的数据库目录和密码文件，两者均已排除在 Git 外。
- 使用现有 PostgreSQL 时，先由有权限的账户执行 `CREATE DATABASE books ENCODING 'UTF8' TEMPLATE template0;`，为该专用库的所有者配置 libpq 密码文件或环境认证，然后设置 `$env:BOOK_DSN='host=127.0.0.1 port=5432 dbname=books user=postgres'` 并运行相同的 init 或 run 命令。此时程序仅使用指定库，需具备在 public 创建表和安装 pg_trgm 的权限，或由管理员预装扩展。Linux 可使用相同环境变量与 Python 命令，独立实例要以普通用户运行。

## 数据复现

直接使用 [清洗后的 JSON](data/books.json) 即可离线演示。采集日期为 2026-12-18，首批条目选自[豆瓣读书 Top 250](https://book.douban.com/top250)。复采时使用同一批编号。

```powershell
python collect.py
python clean.py
python local.py init
```

collect.py 每次请求间隔 3 秒，读取公开条目并缓存至 .local/raw，遇验证或请求异常即停止。已有页面直接复用。如需新快照，可先将 raw 文件夹改名留存。clean.py 提取标题、作者署名、出版信息、评分，去除空白和空评论，选两条较短的评论，每条最多保留 38 个字符（含省略号）。仅保留原评论编号及摘录。页面的简介常含书评推荐语，故根据条目重写简述并在 editions.py 中标注题材。来源可按 https://book.douban.com/subject/图书编号/ 和 https://book.douban.com/comment/短评编号/ 回查。采集时间、原始评分与站内评分相互独立。

## 功能演示

1. 访客搜索“三体”或筛选“科幻”。详情页展示豆瓣十分制原分。新库没有本地评分，站内榜单只收录已有读者评分的书。
2. 注册读者甲，标记《三体全集》为读过，点击第五星并发表短评。在“书单”新建书单，选书并填推荐语。右上角昵称通往个人记录。
3. 用隐私窗口注册读者乙，关注甲，在“关注动态”打开图书，打四星并为甲的短评点赞。此时两人均分 4.50。把四星改为三星，均分变为 4.00。删除乙的评分后仅余一人、均分 5.00。
4. 检查取消点赞、取消关注和移除图书。乙能查看甲的书单，仅甲可编辑。退出后仍可查书。

## 接口与校验

Flask + Jinja 服务端渲染。GET 响应为 HTML，写入用表单 POST，全部写请求需要当前会话的 csrf 隐藏字段。成功返回 303，参数错误、未登录、越权、资源缺失与数据冲突分别返回 400、401、403、404、409。

|方法与路径|参数与结果|
|---|---|
|GET /、/ranking|q 为书名片段，tag 为精确标签。榜单按站内均分、人数、编号排序|
|GET /books/{id}|简介、标签、双评分、星级分布、短评与个人状态|
|GET、POST /account/register、/account/login|username、password，注册另填 nickname。POST /logout 注销|
|POST /books/{id}/state、/rating、/review|路径末段三选一。value 分别为状态、星级、短评，remove=1 删除自己的记录|
|POST /reviews/{id}/like|点赞，remove=1 取消|
|GET、POST /shelves|查看全部或用 name、description 建单|
|GET、POST /shelves/{id}|查看详情，用 book_id、note 加书，用 book_id 和 remove=1 移除，delete=1 删单|
|GET /readers、/readers/{id}|读者、关注和粉丝、公开书单，本人另见阅读记录|
|POST /readers/{id}/follow|关注，remove=1 取关|
|GET /feed|所关注读者最近 50 条有效评分与短评|

## 验收命令

在已安装依赖的同一个 Python 环境中执行 `python local.py test`。测试使用随机 PostgreSQL 模式，结束清理本轮模式。双账号端到端测试可另装 Playwright 和 Google Chrome，保持数据库运行后执行以下命令。

```powershell
python -m pip install playwright==1.63.0
python -m pytest tests/browser_check.py -q
```

数据库定义在 schema.sql，连接与样例导入在 database.py，路由与参数检查在 app.py，模板与样式在 templates、static，所有验收代码在 tests。
