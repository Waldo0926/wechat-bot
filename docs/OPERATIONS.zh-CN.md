# 运维手册

中文 · [English](OPERATIONS.md)

线上是 VPS 上的一个 systemd 服务，用 `ssh mcs21-vps` 登录（和 Monash Hub 同一台）。所有步骤都是普通 shell 命令。

## 1. 什么东西在哪

| 内容 | 位置 |
|---|---|
| 代码、venv | `/opt/wechat-bot/`（root 所有，服务本身改不了自己的代码） |
| 数据 | `/opt/wechat-bot/data/`（属主 `wxbot`，权限 700）：`kb.sqlite`、`account.json`（iLink 令牌，权限 600）、`mamo.ts`、`hub-i18n/` |
| 密钥 | `/opt/wechat-bot/.env`（root，权限 600；`WXBOT_MP_TOKEN`） |
| 服务 | `wechat-bot.service`：一个进程，同时跑 `127.0.0.1:8102` 上的 `/mp` 服务**和** iLink 长轮询（`MemoryHigh=3G`、`MemoryMax=4G`） |
| 同步任务 | `wechat-bot-mamo.timer`（每 6 小时）→ `wechat-bot-mamo.service`：把 Monash Hub 的 `frontend/data/mamo.ts`、`mamo-posts.json` 和 `frontend/i18n/{index,handbook-terms}.ts` 复制到 `data/`（用 root 身份，因为 `wxbot` 读不了 `/opt/monash-hub`），并收录新的马莫百科文章 |
| 备份 | `wechat-bot-backup.timer`（03:30）→ `wechat-bot-backup.service`：`python -m wxbot backup`，把 `kb.sqlite` 备份到 `data/backups/`，保留最新 14 份（见第 8 节） |
| nginx | 站点 `wxbot`（`/etc/nginx/sites-available/wxbot`，源文件 `deploy/nginx-wxbot.conf`）：转发 `/mp`、`/health` 和 `/web/ask`（§5c），其余一律 404 |
| 证书 | Let's Encrypt，certbot webroot `/var/www/html`，由现有 certbot 定时器续期 |
| DNS | `wxbot.secureview.tech` 的 A 记录指向 VPS（在 name.com 设置） |
| Monash Hub | `127.0.0.1:8100`（API），代码目录 `/opt/monash-hub/repo` |

健康检查：`systemctl is-active wechat-bot`、`journalctl -u wechat-bot -n 50`，以及 `cd /opt/wechat-bot && sudo -u wxbot WXBOT_HOME=/opt/wechat-bot venv/bin/python -m wxbot status`（JSON：登录状态、最近一次 iLink 轮询距今多久、各类计数、待答数）。平时不需要盯日志：出问题时 `wxbot/alerts.py` 会通过 MonashGuide 把提醒发到作者自己的微信（`WXBOT_OWNER_WXID`）。MonashGuide 掉线或发送失败时，改发到作者的邮箱，前提是 `WXBOT_ALERT_EMAIL`、`WXBOT_ALERT_FROM`、`WXBOT_RESEND_API_KEY` 三项都已配置（Resend，和 Monash Hub 同一家服务商，发件域名要先在那里验证）。ClawBot 排在最后，只有没配置 MonashGuide 时才最先尝试。没发成功的渠道和原因会写进日志。邮件只发告警，不发待答通知和汇总。等了超过一天没回的待答问题，每天提醒作者一次（"⏰ 有 N 个问题等了超过一天还没回复"）。每天 22:00（`WXBOT_AUTO_DIGEST_HOUR`）作者会收到"🌙 今日知识库动态"：自动补充的问答、待确认的优化建议、和官网对不上的问答、到了复查时间的问答。当天什么都没有也会发一行"今天知识库没有新动态"，所以一条都没收到就说明出问题了。22:00 汇总、本周小结和待答提醒都要真的发出去才算发过，发送失败会在下一轮检查时重发，同时给作者发一次提醒（"…没发出去，机器人会自动重试"）。22:00 的内容在发出去之前存在 `kv.auto_digest_pending` 里，重发的是同一份内容。`journalctl -u wechat-bot | grep digest` 可以看到每次发送记录（"sent to N recipient(s)"）。

要从机器外面检查，机器人有 `GET /health`（`127.0.0.1:8102/health`）：作者能收到消息时回 200，ClawBot 登录过期或 15 分钟没轮询时回 503，只给计数（`last_poll_age_s`、`session_expired`、`pending`）。`deploy/nginx-wxbot.conf` 里有一段 `location = /health`，把它暴露成 `https://wxbot.secureview.tech/health`；装上新的配置文件后 `nginx -t && systemctl reload nginx`，再让任何免费的网站监控、或者家里服务器上的 cron `curl -fsS` 去访问它。不想暴露就删掉那一段。

## 2. 部署改动

接收脚本在同步前将暂存目录设为 755；mktemp 默认的 700 权限如果复制到应用目录，会导致服务用户无法进入目录。

答不上来时，回复附上 Hub 首页和 `/mamo`，不再把问题编码进搜索网址。公众号、私聊和群聊均适用；无需修改配置或迁移数据。

已答复的消息如果没有对应的 Hub 页面，也附上 Hub 首页，包括已教问答、文章、RAG 来源及作者回复；不再把中文问题编码进搜索网址。

**合并到 `main` 就会部署。** 推到 `main` 的提交测试通过后，`.github/workflows/deploy.yml` 会把这个提交的文件发到 VPS。仓库 secrets 里的部署密钥在服务器上只能做一件事：root 的 `authorized_keys` 里它的那一行是 `command="/usr/local/sbin/wechat-bot-receive",restrict`，也就是 `deploy/receive.sh`。它像 `push.sh` 一样把文件 rsync 到 `/opt/wechat-bot`，把提交写进 `DEPLOYED_COMMIT`，运行 `install.sh` 并重启。8 秒后机器人没在运行，就换回之前的代码，workflow 失败。问答文件改了不会自动导入（导入可能给改过答案的问答多加一份），workflow 会留一条提示，命令见 §6。要重新部署，在 Actions 页面点 "Run workflow"。

第一次用之前，在本机仓库里运行一次 `sh deploy/setup-actions-deploy.sh`（需要 `mcs21-vps` 别名和已登录的 `gh`）。Secrets：`DEPLOY_HOST`、`DEPLOY_PORT`（可选，默认 22）、`DEPLOY_SSH_KEY`（一把只用来部署的密钥的私钥）、`DEPLOY_KNOWN_HOSTS`（对 VPS 运行 `ssh-keyscan` 的结果）。要收回权限，删掉 root 的 `authorized_keys` 里这把密钥那一行。

手动部署：在本机的仓库里，确认 `mcs21-vps` 这个 SSH 别名可用：

```bash
.venv/bin/python -m pytest -q && ./deploy/push.sh
```

第一次在这台电脑上部署时还没有 `.venv`，先运行 `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`。如果同一个提交在 GitHub 上的 CI 已经通过，也可以只运行 `./deploy/push.sh`。`push.sh` 只在仓库刚好是 `origin/main`、没有本地改动时才运行，因为服务器曾经跑过一份落后十个 PR 的本机副本，确实要部署别的版本时用 `WXBOT_PUSH_ANY=1 ./deploy/push.sh`。

`push.sh` 会 rsync 代码（排除 `venv/`、`data/`、`.env`），运行 `deploy/install.sh`（没有就创建 `wxbot` 用户和 venv、安装依赖和 systemd 单元），然后重启服务。**不要手写带 `--delete` 的 rsync**：曾经因此删掉过 VPS 上的 venv。iLink 的更新游标存在数据库里，所以重启不会丢消息。

## 3. 在新服务器上首次安装

1. 把仓库 `rsync` 到 `/opt/wechat-bot/`，用 root 运行 `sh /opt/wechat-bot/deploy/install.sh`。
2. 写 `/opt/wechat-bot/.env`，放一个随机的 `WXBOT_MP_TOKEN`（见 `.env.example`），`chmod 600`。
3. DNS：给回调域名（`wxbot.secureview.tech`）加指向服务器的 A 记录。
4. nginx：把 `deploy/nginx-wxbot.conf` 装成 `/etc/nginx/sites-available/wxbot`，软链到 `sites-enabled`。先只放 80 端口那个 `server` 块，运行 `certbot certonly --webroot -w /var/www/html -d <域名>`，再换成完整文件，`nginx -t && systemctl reload nginx`。
5. Monash Hub 在同一台机器上时，同步任务原样可用；否则在 `.env` 里设 `WXBOT_HUB_API=https://monashhub.secureview.tech/api/v1` 和 `WXBOT_HUB_FILES_URL=https://raw.githubusercontent.com/Waldo0926/monash-hub/main`，`mamo-sync` 就会从 Hub 的仓库下载 `mamo.ts` 和中文文件，不再从 `/opt/monash-hub` 复制（见第 9 节）。
6. `systemctl enable --now wechat-bot-mamo.timer wechat-bot-backup.timer wechat-bot.service`。
7. 登录（§4）并配置公众号（§5）。

## 4. iLink（ClawBot）登录：首次，以及会话过期时

会话过期的表现：作者的对话不再回复；`status` 里有 `session_expired`；日志里有 `iLink session expired`。（公众号这一边照常工作。）

```bash
ssh mcs21-vps 'systemctl stop wechat-bot-login 2>/dev/null; systemd-run --unit=wechat-bot-login --uid=wxbot --gid=wxbot \
  -p WorkingDirectory=/opt/wechat-bot -E WXBOT_HOME=/opt/wechat-bot \
  /opt/wechat-bot/venv/bin/python -m wxbot login'
scp mcs21-vps:/opt/wechat-bot/data/login-qr.png .     # 打开图片，用手机微信扫码
```

- 二维码约 2 分钟有效，最多自动刷新 10 次（`journalctl -u wechat-bot-login` 能看到状态）；刷新后要重新拷一次 `login-qr.png`。
- **谁扫码，谁就是管理员**，所以请用应该收到"待答"通知的那个微信扫。手机上提示"是否接入 OpenClaw"选"是"，就会出现一个叫「WeChat ClawBot」的对话；机器人的 iLink 身份是 `…@im.bot`。
- 中国大陆以外的账号会被分到 `ilinkai.wechat.com`，它前面的 CDN 在约 15 秒后用 HTTP 524 断开长轮询。客户端把 524/504 当作"暂时没有消息"（`ilink.EMPTY_POLL_STATUSES`）。
- 登录完成后：`systemctl restart wechat-bot`。

## 5. 公众号设置

微信开发者平台（developers.weixin.qq.com）→ 公众号 → 基础信息 → **域名与消息推送配置 → 消息推送 → 启用**：

| 字段 | 值 |
|---|---|
| URL | `https://wxbot.secureview.tech/mp` |
| Token | `/opt/wechat-bot/.env` 里 `WXBOT_MP_TOKEN` 的值 |
| EncodingAESKey | 点"随机生成"（明文模式用不到） |
| 消息加解密方式 | **明文模式**，数据格式 **XML** |

腾讯会立刻用带签名的 `GET` 请求这个地址，机器人返回 200 和 `echostr` 即通过。注意：

- 启用服务器配置后，后台自己的自动回复（包括关注欢迎语）全部失效。欢迎语由机器人发：在作者对话里用 `关注语 <内容>` 设置。
- 关掉"位置上报"（用户每次进入公众号都会上报位置，机器人忽略它；见 [issue #16](https://github.com/Waldo0926/wechat-bot/issues/16)）。
- 未认证的个人公众号不能用客服消息主动推送，所以只能被动回复（5 秒内、2048 字节内）。
- 改 Token 时，`.env` 和后台要同时改成同一个值，然后 `systemctl restart wechat-bot`。

## 5b. MonashGuide 个人号（群聊）

同学在群里 @ **MonashGuide**（昵称 马莫百科），或者私聊它提问。它是一个单独的小号，登录在非官方项目 [jwping/wxbot](https://github.com/jwping/wxbot) 的 Docker 镜像里（Wine 跑 PC 微信 3.9.8.25 并挂钩子）。**这个号有被封的风险**，绝不要把主号登进来。镜像不开源，所以只开本机端口、隔离运行。

| 项目 | 值 |
|---|---|
| 容器 | `wxbot-wechat`（`--restart unless-stopped`，数据卷 `wxbot-wechat-home`，内存上限 3 GB） |
| wxbot 接口 | `127.0.0.1:8110`（无鉴权，还会返回数据库密钥，只能留在本机） |
| 我们的回调 | docker 网桥上的 `http://172.17.0.1:8112/pcwx/<WXBOT_PCWX_SECRET>`，机器人启动时自动注册 |
| `.env` | `WXBOT_PCWX_API=http://127.0.0.1:8110`、`WXBOT_PCWX_SECRET=<随机串>` |
| 作者 | `WXBOT_OWNER_WXID=<作者的 wxid>`：群里答不上来就在群里 @ 他（他 @ 提问人的回复会被记住）；其他答不上来的发到他的微信，在那里能用管理命令 |

只处理群里 @ 它的消息和私聊；群里其他聊天直接丢弃，不读不存。群里回复会 @ 提问人；转人工的问题用「答」回复后，会发回原来的群。

首次运行 / 重新登录：用上面英文版里的 `docker run` 命令，等 3–5 分钟，`docker logs --tail 3 wxbot-wechat` 会出现 `Not logged in, please login http://weixin.qq.com/x/...`，把链接转成二维码，用 MonashGuide 的手机扫码，几分钟内有效。容器重启后 `-b` 会自动点登录，手机上确认即可。检查：`curl -s 127.0.0.1:8110/api/checklogin` 返回 `"status":1`。机器人每 10 分钟检查一次，小号掉线超过 10 分钟（手机上退出了，或者 `wxbot-wechat` 被重启过，比如重启 Docker、跑 `docker system prune`）会发邮件提醒作者（见 §1）。处理办法：`docker restart wxbot-wechat`，再用 MonashGuide 的手机确认登录。登录上以后机器人会自动接上，不用重启。已知风险：腾讯可能拒绝 3.9.8.25（"版本太低"）。

## 5c. Monash Hub 网页上的“提问”（`/web/ask`）

Monash Hub 每个页面右下角的“提问”面板通过 `POST /web/ask`（`wxbot/web.py`）问机器人，所以网页上也能用到和公众号一样的已教问答、马莫百科文章和 RAG 引用。调用方是 Monash Hub 的后端，不是浏览器，请求头带 `Authorization: Bearer <WXBOT_WEB_SECRET>`。

1. 生成一个密钥（`openssl rand -hex 32`），同一个值分别写进 `/opt/wechat-bot/.env` 的 `WXBOT_WEB_SECRET`，和 Monash Hub 的 `.env`（`/opt/monash-hub/repo/.env`）的 `WXBOT_WEB_SECRET`；Monash Hub 那边再加一行 `WXBOT_URL=https://wxbot.secureview.tech`。
2. 安装新的 `deploy/nginx-wxbot.conf`（里面有 `location = /web/ask`），先备份旧文件，再 `nginx -t && systemctl reload nginx`。
3. `systemctl restart wechat-bot`，然后在 `/opt/monash-hub/repo` 里运行 `docker compose -p monash-hub up -d api` 重建 API 容器。只用 `restart` 不会重新读取 `.env`。
4. 检查：在网页的“提问”里问一个教过的问题，回答下面会标“来自马莫百科”。

Monash Hub 的 API 跑在 Docker 容器里，访问不到这台机器的 `127.0.0.1:8102`，所以和公众号一样经过 nginx 访问。能进来的只有带密钥的请求：密钥不对返回 401，`WXBOT_WEB_SECRET` 为空时这个接口根本不存在。以后搬家（§9）这套配置也不用改。

**转给作者。** 请求里带 `"forward": true` 时，答不上来的问题会和公众号的一样进待答列表（route 为 `forwarded`），作者照常用「答 N 内容」或引用通知回复。机器人没法主动推给访客，所以网站和 App 会带同一个访客 ID 和 `"replies": true` 再来取，能拿到最近 30 天的回复。闲聊、乱码、广告不转；每个访客一天最多 `WXBOT_PENDING_DAILY`（5）条。所有访客加起来不设上限：网页问题的通知最多每 `WXBOT_WEB_NOTE_GAP_S`（600）秒推一次，中间攒下的合成一条列表。不带 `forward` 时和以前一样。网页访客在日志里记为 `web:<哈希>`（浏览器 ID 的哈希，不存原值），和其他记录一样按 §8 定期清理。每个访客每分钟最多 8 个问题，和公众号用户一样。

## 5d. 马莫百科新推文上 Monash Hub（`wxbot/hubpost.py`）

推文列表是 monash-hub 仓库里的 `frontend/data/mamo-posts.json`，网站、国内站和小程序都读它，`mamo-sync` 也把它复制过来。没有办法自动列出公众号发过的文章（个人订阅号 2025 年 7 月起没有了“已发布列表”接口，文章链接也搜不到），所以作者把链接发一次：

1. 作者把链接发给机器人，直接发，或者 `收录 <链接> [分类]`（分类：政策、新生、签证、交换、系统；不写就按标题判断）
2. 机器人收进知识库，马上建 RAG 索引（以前要等 6 小时一次的同步）
3. 设置了 `WXBOT_GITHUB_TOKEN` 时，从文章页读封面和日期，做成 720x306 的封面，通过 GitHub API 提交到 `mamo/post-…` 分支并开 PR
4. PR 上的检查全部通过后自动合并（squash），Hub 照常自动部署，然后告诉作者。检查没过、或者 40 分钟还没跑完，就把链接发给作者自己处理。`WXBOT_HUB_AUTOMERGE=0` 时一律留给作者合并

Token：GitHub → Settings → Developer settings → Fine-grained tokens，仓库只选 `monash-hub`，权限 Contents 和 Pull requests 设成 Read and write。写进 `.env` 的 `WXBOT_GITHUB_TOKEN=`，然后重启 `wechat-bot`。别的公众号的文章只进知识库，不会加到 Hub

公众号服务器也会接收 `MASSSENDJOBFINISH` 和 `PUBLISHJOBFINISH`。如果微信在发文后推送这类事件并带上文章链接，机器人会自己做一遍收录并告诉作者。从公众号后台发的文章会不会推送，官方文档没写；下次发文后用 `journalctl -u wechat-bot | grep JOBFINISH` 看有没有收到

## 6. 日常管理

都在作者的 ClawBot 对话里做（命令列表：发 `管理`）。典型流程：收到"❓ 待答 #12"→ 回复 `答 12 <答案> | <链接>`（或直接 `12 <答案>`；或引用那条通知，直接写答案）。提问人下次发消息时会看到答案，这组问答也存成新的问答；想让它认更多问法，用 `也问 <编号> <问法>`。`试 <问题>` 会显示陌生人会收到什么，以及是哪个来源给的答案。

每周一 09:00（服务器时间）以后作者会收到一条"📊 本周小结"：这周没人答上的问题，每条附差一点命中的问答和可以直接发的 `也问`，以及回了"你问的是不是…"的问题。随时发 `未命中 [天数]` 也能看。同学换了个词问教过的内容时（签证说成 visa），用 `同义词 签证=visa=EMGS` 把它们算成一个词；`同义词` 查看，`同义词 删 visa` 移除一个词。阈值（`WXBOT_QA_STRONG`、`WXBOT_QA_WEAK`、`WXBOT_QA_NEAR`）用 `tests/test_qa_files.py` 里标注好的问题核对。教过的问法和问题之间如果只共有"最晚""什么时候""多久"这类词，分数只算一半，所以问别的事情截止时间的问题不会直接拿到这条回答，但仍会出现在"差一点命中"里。教问法时别用几乎全是这类词的句子（"最晚什么时候到学校"没问题，因为有"到学校"）。

加第二个管理员：发 `管理员 配对`，会得到一个 10 分钟内有效的六位配对码。新管理员用自己的微信私聊 MonashGuide 或者给公众号发 `配对 <配对码>`（群里不行），作者会收到是谁加入了。连续输错 5 次或者机器人重启，配对码就作废。`管理员` 列出所有管理员和序号，`管理员 删 <序号>` 删掉配对加入的管理员；扫码的主人和 `WXBOT_OWNER_WXID` 删不了。公众号上的管理员所有命令都能用，但收不到待答通知和告警，因为个人订阅号没法主动推送；告警只发 ClawBot（备用是 MonashGuide）。

在服务器上（比如作者对话还没重新登录时）。要在 `/opt/wechat-bot` 目录里运行：`wxbot` 没有装进 venv，只有在这个目录下 Python 才找得到它，否则会报 "No module named wxbot"。

以 root 运行。`deploy/cli.sh` 会用 `wxbot` 身份执行命令，并加载服务的 `.env`。不加载的话会用默认的向量模型，2026-12-24 就有一次导入因此开始覆盖线上索引。

```bash
sh /opt/wechat-bot/deploy/cli.sh teach "问题" "答案" --url https://...
sh /opt/wechat-bot/deploy/cli.sh ask "FIT2102学什么"
sh /opt/wechat-bot/deploy/cli.sh mamo-add https://mp.weixin.qq.com/s/...
```

运行中的服务能发现其他进程对数据库的修改（SQLite `PRAGMA data_version`），不用重启。

`qa/mamo-topics.json` 是根据马莫百科推文写的问答（选课、缴费、Moodle、交作业、报到、Allocate、交换、入台证、续签、出勤、毕业、常用网站），以及根据马莫官网写的问答（通识课 MPU、交通、校园地图、M-Pass 学生卡、hurdle、补考）。`deploy/push.sh` 之后它就在 VPS 上了，导入一次（文件加了新问答后再导一次）：

```bash
sh /opt/wechat-bot/deploy/cli.sh import-qa /opt/wechat-bot/qa/mamo-topics.json
sh /opt/wechat-bot/deploy/cli.sh import-qa /opt/wechat-bot/qa/parents-topics.json
```

`qa/parents-topics.json` 是家长和申请人常问的 23 组问答（高考等入学分数、没有高考成绩怎么办、MUFY、Diploma、雅思、奖学金、转澳洲校区、
交换项目、学费和 6% 服务税、签证费用、生活费、住宿、校内健康中心、保险、校园安全、毕业证、学历认证、排名、学校能向家长透露什么、
校区概况、通过作者申请）。每一句都出自 Monash Hub 的家长页，家长页按答案里写的日期对照过官网，每个答案最后附官方链接。
学费、分数线和排名每年会变：家长页更新后，把这个文件一起改掉，再用 `--replace` 导入一次。
`tests/test_qa_seeds.py` 会检查 `qa/` 里没有同一个问法出现在两组问答里，并且每个问法都能稳稳命中自己那组。

`qa/hub-topics.json` 把问选修课的人带到 Monash Hub：找选修课页面、筛好“没列出期末考试”或“没列出先修课”的课程列表，以及完整的课程列表。
机器人不说哪门课好过；答案里写明“没列出”只是 Handbook 没写，算不算自由选修要看学位要求。导入方法一样：

```bash
sh /opt/wechat-bot/deploy/cli.sh import-qa /opt/wechat-bot/qa/hub-topics.json
```

再导一次会跳过已有的问答，但文件里给它们新加的问法会补进去。推文更新后，在 ClawBot 里用 `改 <编号>` 改答案；如果改的是文件里的答案，导入时加 `--replace`，第一个问法相同的那组会换成新答案，编号不变。不加的话改过的会多导入一份。从文件里删掉的问法不会自动下线，用 `不问 <编号> <问法>` 去掉。

线上和文件两边都会教，哪边新都有可能。某组问答在上次导入和文件一致之后又在微信里教过或改过，`--replace` 会保留线上的版本，并在输出里列成 `kept`。导入前先看一下：

```bash
sh /opt/wechat-bot/deploy/cli.sh qa-diff /opt/wechat-bot/qa/*.json
```

这个命令只比较不修改，会列出答案和文件不一样的问答（以及是不是线上改过的），还有只在线上教过、哪个文件里都没有的问答，后者用 `export-qa` 导出来写进文件再提 PR。确认文件那边是对的，再用 `--replace --force` 导入。被覆盖的答案不会丢：`历史 <编号>` 看这组问答的旧版本，`回滚 <编号> [序号]` 换回去（`qa_revision` 表里每组留最新的 20 个）。通过 `教` 新增时也会先做确定性冲突检查（`KB.check_qa_conflict()`）：完全一致的答案会直接拦截并提示改用 `也问`，高度相似的条目会提醒改用 `改`；夜间 `crosscheck` 检出单句与官网不一致时，还会在 22:00 汇总里生成一次待确认的 `update_qa` 建议（用 `采纳 P编号` 即可留存旧版并更新）。

**回答引用的官网页面改了怎么办。** `wxbot/watch.py` 每 6 小时读一次 Monash Hub 的 `/api/v1/official-changes`（要 2026-12-17 之后的 Monash Hub），
把改过、而且被机器人回答（`url` 或正文里的链接）或 Monash Hub FAQ 引用的页面发到 ClawBot：哪个页面、哪些回答用了它、新增和删掉的句子各最多 3 句。
它不会改任何回答。Monash Hub 对这些页面每天读一次。游标存在 `kv` 的 `official_watch_since`，第一次运行只记下时间
马来西亚校历通知优先显示 Hub 提供的日期事件，并标记正文含日期的引用问答。发布时按上文核对线上 Hub API，再导入更新后的假期及退课问答。

## 7. 故障排查

| 现象 | 可能原因 / 处理 |
|---|---|
| 作者对话没反应，`status` 里有 `session_expired` | iLink 会话过期 → §4 |
| 日志里有 `getupdates HTTP 524` | 国际节点上的正常现象，已按空轮询处理；只有同时出现 `ret=`/`errcode` 才是问题 |
| 日志里有普通级别的 `hub GET /units failed after 0.4s: TimeoutError` | 一次 Hub 调用超出了回复时间；连续 3 次超时才会提醒"连不上 Monash Hub" |
| 日志里有 HTTP 522 的 `poll error (1/3)` 或 `(2/3)` | CDN 丢了一次轮询，重试就好，只记普通日志；连续 3 次（`3/3`）才会提醒作者 |
| 关注者完全收不到回复 | `systemctl status wechat-bot`；nginx/证书（不带签名 `curl -I https://wxbot.secureview.tech/mp` 应为 403）；Token 不一致会有 `bad signature` 警告 |
| 回复"我还在查，稍等几秒再发一次" | 回答用了超过 4 秒（通常是 Monash Hub 慢）；微信 5 秒就放弃。重发通常能拿到已算好的答案 |
| Handbook 回答是英文 | `data/hub-i18n/*.ts` 缺失或过期 → `systemctl start wechat-bot-mamo.service` 并确认成功 |
| 新发的马莫百科文章搜不到 | 等 6 小时的定时器，或 `mamo-add <链接>`；定时器只会看到已列在 Monash Hub `mamo.ts` 里的文章 |
| "FIT… 不在 2027 Handbook" 但给了 2026 的答案 | 符合设计：默认年份已撤下这门课。同学可以自己指定年份（"FIT2102 2026"）；想在新学年开始前默认按今年的 Handbook 回答，在 `.env` 里设 `WXBOT_HUB_YEAR=2026` 并重启 |
| Monash Hub 挂了时问题被转给了作者 | 已修复：现在只提示对方稍后再问，不转人工 |

## 8. 备份、数据保留、到期

- **每晚备份。** `wechat-bot-backup.timer`（03:30）运行 `python -m wxbot backup`，用 SQLite 在线备份把一致的副本写到 `data/backups/kb-YYYYmmdd-HHMMSS.sqlite`，保留最新 14 份。首次启用：`systemctl enable --now wechat-bot-backup.timer`。这些副本和原文件在同一块盘上，还要把 `/opt/wechat-bot/data/backups` 加进异地备份或 j1900 的拉取（[issue #1](https://github.com/Waldo0926/wechat-bot/issues/1)）。
- **恢复：** `systemctl stop wechat-bot`，先删掉 `kb.sqlite-wal` 和 `kb.sqlite-shm`，再用选好的 `kb-*.sqlite` 覆盖 `data/kb.sqlite`（属主 `wxbot`），然后 `systemctl start wechat-bot`。
- **备份过期检查与临时库恢复演练：** `python -m wxbot backup-check --max-age-hours 36 --notify`（或 `deploy/check-backup-freshness.sh`）以 `mode=ro&immutable=1` 打开最新 `kb-*.sqlite`（适配只读目录中的 WAL 模式备份且不生成 `-wal`/`-shm` 文件），检查 `PRAGMA quick_check` 且未超过 36 小时，缺失、损坏或过期时返回非零退出码。`python -m wxbot backup-drill --notify`（或 `deploy/backup-drill.sh`）把最新备份复制到临时目录，执行 `PRAGMA integrity_check`，核对表数量与核心表行数（默认要求 `qa`、`qa_phrase`、`article` 均不少于 1 行，`pending` 与 `outbox` 可为 0）并确认 `KB()` 能正常打开，结束后自动清理临时副本，不触碰线上 `data/kb.sqlite` 与现有备份。带 `--notify` 时，失败会发送提醒，渠道和顺序与机器人自己的告警相同（见 §1）：MonashGuide、邮件、ClawBot（会话凭证以只读方式从线上 `data/kb.sqlite` 读取），同类失败 24 小时内只发一次（状态存在 `STATE_DIRECTORY` 即 `/var/lib/wechat-bot-backup-alerts`）。`deploy/install.sh` 会自动安装这 4 个 unit 文件（`wechat-bot-backup-check.{service,timer}` 每日 05:00、`wechat-bot-backup-drill.{service,timer}` 每周日 05:30），但不自动启用，需手动 `systemctl enable --now`。
- **单独导出教过的问答：** `python -m wxbot export-qa > qa.json` 导出所有问答（问法、答案、链接），不含任何用户信息；`python -m wxbot import-qa qa.json` 导入到另一个数据库（已有的问答只补上缺的问法）。适合审阅，或者迁移服务器。
- 超过 `WXBOT_OUTBOX_DAYS`（30）天还没送出的公众号回复不再显示，`统计` 里会显示条数。
- **数据保留**（[issue #10](https://github.com/Waldo0926/wechat-bot/issues/10)）。机器人每天删一次：`log` 里超过 `WXBOT_LOG_DAYS`（90）天的提问、已处理的待答和没送出的回复，以及送出超过 `WXBOT_OUTBOX_DAYS`（30）天的回复。`python -m wxbot purge` 可以立刻删一次。教过的问答、还没处理的待答和联系人不删。数据库开了 `secure_delete`，删掉的内容在文件里会被覆盖；每晚的备份里还有，等 14 天后轮换掉。
- **研究存档（可选）。** 在 `.env` 里设置 `WXBOT_RESEARCH_SALT` 后，每条提问还会写进 `research_log`，用户 ID 换成它的 HMAC（同一个人在群里和私聊里是同一个 ID），保留 `WXBOT_RESEARCH_DAYS`（730）天，不是 90 天。盐值不进 `kb.sqlite`，所以只拿到数据库或备份没法把记录对回到人；盐值不要进 git，也不要放进备份。「删除我的数据」会一起删掉这些记录。换盐值会换一套 ID，所以只设一次。打开后提问文字保存时间超过之前告诉用户的 90 天，打开前先改好用户能看到的隐私说明。
- **删除某个人的数据。** 用户发「删除我的数据」，他的提问、待答、待发回复和联系人记录全部删除，这条请求本身也不记录。如果是找作者要求删除，用 `删数据 <待答编号>` 删掉提这个问题的人的数据。用他的问题教出来的问答保留。
- 服务器到期日：待本人确认；迁移计划见第 9 节。

## 9. 迁到别的机器（服务器到期日：待本人确认）

机器人需要的东西都在 `/opt/wechat-bot` 里，外加一个 Docker 卷，所以迁移就是复制加改 DNS。选定目标机器和切换窗口前，先核对同一台 VPS 上共用的全部服务与实测内存占用：

| 同机运行的服务 | 实测内存 / 说明 |
|---|---|
| `wechat-bot.service`（机器人主进程与向量模型） | 常驻约 2.2 至 2.4 GB，峰值 2.8 GB（建议在 systemd 中配置 `MemoryHigh=3G`、`MemoryMax=4G`） |
| `wxbot-wechat` 容器（MonashGuide PC 微信，可选群聊通道） | 实测常驻约 1.6 GB（容器内存上限仍可保留 3 GB 留出余量） |
| 同机部署的 Monash Hub 服务（API 位于 `127.0.0.1:8100`） | Hub API 常驻约 0.5 GB，另含前端与 PostgreSQL（完整整机迁移步骤见 `monash-hub/docs/DEPLOYMENT.md`） |
| 共用的 `nginx`、Let's Encrypt 证书（`certbot` 定时器）与 systemd 定时器 | `wechat-bot-mamo.timer`、`wechat-bot-backup.timer`、可选备份检查与演练定时器，以及 Monash Hub 定时任务 |

当前 VPS 上机器人各部分怎么搬：

| 现在在当前 VPS 上 | 到新机器上 |
|---|---|
| 代码和 venv，`/opt/wechat-bot` | 像 `push.sh` 那样 `rsync` 仓库（换成新机器的 SSH 别名），然后跑 `deploy/install.sh` |
| `data/kb.sqlite`、`data/account.json`、`data/hub-i18n/`、`data/mamo.ts` | 以 `wxbot` 用户复制 `data/`（权限 700）；数据库用刚跑的 `python -m wxbot backup` 生成的文件，不要直接拷正在用的那个 |
| `.env` | 复制过去，然后加 `WXBOT_HUB_API=https://monashhub.secureview.tech/api/v1` 和 `WXBOT_HUB_FILES_URL=https://raw.githubusercontent.com/Waldo0926/monash-hub/main`（Monash Hub 也搬到同一台机器时不用改） |
| 同机的 Monash Hub（`127.0.0.1:8100`，`/opt/monash-hub/repo`） | 分机部署时改走公网 API；`mamo-sync` 从 Hub 的仓库下载推文列表和中文文件（`wechat-bot-mamo.service` 里的 `install` 步骤允许失败） |
| nginx + Let's Encrypt，有公网 IP | 还是公网 IP 的话用同一份 nginx 配置并重新签证书；家用网络没有公网 IP 时改走隧道（见下） |
| `wxbot-wechat` 容器（MonashGuide 的 PC 微信，卷 `wxbot-wechat-home`） | 用同一个镜像 `docker run`（第 5b 节），卷可以复制（`docker run --rm -v wxbot-wechat-home:/from -v $PWD:/to alpine tar czf /to/home.tgz -C /from .`），也可以重新扫码登录；实测内存约 1.6 GB（上限可留 3 GB） |
| 定时器和 root 的 nginx reload | `systemctl enable --now wechat-bot-mamo.timer wechat-bot-backup.timer wechat-bot.service`（以及可选备份检查与演练定时器） |

**目标主机规格与选型。** 仅机器人（常驻 2.2 至 2.4 GB，峰值 2.8 GB）加上 `wxbot-wechat` 容器（约 1.6 GB）就已占约 3.8 至 4.4 GB；若同机再放 Monash Hub（API 约 0.5 GB，加前端和 PostgreSQL），总内存需求需要按 8 GB 级别规划。两种不额外增费或低成本方案：

- **家用 Linux 主机**（Debian，4 核，7.8 GB 内存，动态 IP）。7.8 GB 内存可以同时跑 `wechat-bot`（常驻 2.2 至 2.4 GB，峰值 2.8 GB）和 `wxbot-wechat` 容器（约 1.6 GB），前提是机器上没有其他大内存服务争抢资源；如果打算把 Monash Hub 也搬到同一台，需紧盯总内存余量，或把 Monash Hub 拆分到独立主机。公众号回调需要固定 HTTPS 地址，没有公网 IP 的主机可用免费的 **Cloudflare Tunnel**：在家用 Linux 主机上跑 `cloudflared`，把 `wxbot.secureview.tech` 路由到 `http://127.0.0.1:80`（前面保留 nginx，只开放 `/mp`、`/health` 和 `/web/ask` 三个 location；TLS 由隧道终结，80 端口 server 块就够用，不需要 certbot）。前提是 `secureview.tech` 域的 DNS 托管在 Cloudflare（免费套餐，在域名商处改 nameserver；`monashhub` 等其他记录原样导入并可保持“仅 DNS”）。
- **另一台 VPS**（单跑机器人建议至少 4 GB 内存；若与 `wxbot-wechat` 和 Monash Hub 同机部署，建议 8 GB 内存）：按第 3 节步骤部署。

Monash Hub 也搬到同一台机器的话，`WXBOT_HUB_API` 保持本机地址，`WXBOT_HUB_FILES_URL` 留空，同步任务继续从本地代码目录复制。

**迁移顺序与预计停机时间。** 切换前至少 24 小时把 `wxbot.secureview.tech` 的 DNS TTL 调低到 60 至 300 秒。旧机器会一直服务到第 2 步，机器人主服务预计停机约 **5 至 15 分钟**（另加残余 DNS 缓存刷新时间）；群聊通道（`wxbot-wechat`）在迁移卷或重新扫码期间可能额外中断约 5 至 10 分钟。

1. 把新机器完整准备好（安装、`.env`、nginx 或隧道、定时器），用昨天的备份先跑起来，在新机器上自测：`python -m wxbot ask "FIT2102学什么"`、`curl -s 127.0.0.1:8102/health`，以及同步任务（`systemctl start wechat-bot-mamo.service`，确认 `data/hub-i18n/` 有文件）。
2. 旧机器上 `systemctl stop wechat-bot`（两个实例不能用同一个游标轮询 iLink），跑 `python -m wxbot backup`，把新的备份文件、`account.json` 和 `.env` 拷到新机器。
3. 在新机器上恢复备份（第 8 节），`systemctl start wechat-bot`。确认 `python -m wxbot status` 显示已登录且一分钟内有新的轮询，`journalctl -u wechat-bot` 不能出现 `session expired`（出现则按第 4 节重新扫码）。
4. 切换 `wxbot.secureview.tech` 的 DNS（A 记录或 Cloudflare Tunnel 路由）。公众号后台 URL 和 Token 都不变，给公众号发一条消息，确认回复来自新机器。
5. 迁移或重新登录 `wxbot-wechat`（第 5b 节），检查 `docker logs` 并在群里 `@` 实测一次。
6. 把异地备份拉取目标（第 8 节）改指向新机器，观察 24 至 48 小时 `/health` 和告警无异常后再下线旧机器。

**回滚办法。** 切换后保留旧机器原状（`wechat-bot` 保持停止状态，不要清空数据）至少 24 至 48 小时。如新机器健康检查异常、发生内存不足或回调失败：

1. 在新机器上执行 `systemctl stop wechat-bot`（如已迁移群聊容器也一并停止），避免双端同时轮询 iLink。
2. 将 `wxbot.secureview.tech` 的 DNS A 记录或 Cloudflare Tunnel 路由切回旧机器。
3. 在旧机器上执行 `systemctl start wechat-bot`（需要时一并 `docker start wxbot-wechat`），核对 `python -m wxbot status`、`https://wxbot.secureview.tech/health` 以及一次公众号实测回复。
4. 若回滚前在新机器上新教过问答，可在新机器运行 `python -m wxbot export-qa` 导出，再到旧机器用 `python -m wxbot import-qa` 合并补回。

## 10. RAG 模式的片段索引（可选）

可选的 RAG 模式会读这个索引：教过的问答、马莫百科推文、Monash Hub 的中文指南页和 FAQ，切成最多 500 字的片段（`kb.sqlite` 里的 `chunk` 表）。不做下面这几步，机器人和以前完全一样。

1. 在 `/opt/wechat-bot/.env` 里加一行 `WXBOT_RAG=0`。只要有 `WXBOT_RAG` 这一行，`deploy/install.sh` 就会装 `requirements-rag.txt`（onnxruntime、tokenizers 和 numpy，只用 CPU，不装 PyTorch），所以再用 `./deploy/push.sh` 部署一次。
2. 建一次索引（第一次会把向量模型下载到 `data/models/`，大约 90 MB，并从 Hub 取所有中文指南页，要几分钟）：
   ```bash
   sh /opt/wechat-bot/deploy/cli.sh index
   ```
3. 看一个问题能找到什么：`... -m wxbot search "学生签证怎么续签"` 打印前 5 条，带词语分数（`lex`）、余弦相似度（`cos`）和融合后的分数。

建过一次以后它会自己保持更新：`mamo-sync`（每 6 小时）和 `import-qa` 都会更新索引，只有变了的片段才重新算向量。Hub 的页面只有 `last_changed` 变了才重新取，`index --full` 全部重取。在微信里 `教`、`改` 的问答，下一次同步时进索引。没装 onnxruntime 或设置 `WXBOT_EMBED_MODEL=off` 时，索引只用词语重叠。Hub 上没有中文的页面、页面里的英文句子都不收，和机器人从不贴英文 Handbook 段落是同一个原因。

**更好的向量模型。** `WXBOT_EMBED_MODEL=BAAI/bge-m3`（570 MB，运行时大约占 1 GB 内存）在 1081 道有答案的评测题上，前 5 段里有正确页面的比例是 77%，bge-small 是 71%，每题 0.13 秒。换模型要把所有片段重新算一遍向量（服务器上 1.1 万段大约 40 分钟），这段时间里还在用旧模型的机器人只能靠词语找到已经换过的片段，所以放在晚上做：先跑 `WXBOT_EMBED_MODEL=BAAI/bge-m3 ... -m wxbot index`，再把同一行写进 `.env`，重启机器人。其他要检索的命令（`ask`、`coverage`、`eval`）也要带这一行，所以运行时要加载 `.env`：如果用默认的 bge-small，bge-m3 的片段就只能靠词语找到（有一次评测因此只找到 67% 的正确页面，正常是 79%），日志里会写 `search: only N of M passages have … vectors`。服务器从 2026-12-06 起用 bge-m3：1208 道评测题由同一个本地模型回答和打分，答对率从 57% 提到 61%。`WXBOT_RERANK_MODEL=Xenova/bge-reranker-base:onnx/model_quantized.onnx` 会把前 10 段再重新排一次（和 bge-m3 一起是 79%），每题多大约 0.7 秒；检索在规则之前就开始，所以大部分时间藏在等 Hub 的时候。同一次评测里它只把答对率从 61% 提到 63%，差异不显著，所以没开。配合按编号挑句子时差异显著（63.1% 到 66.0%，77 对 46，卡方 7.3）。

**放在另一台机器上的重排。** `WXBOT_RERANK_URL` 指向任何接收 `{query, documents, top_n, model}`、返回 `results`（每条是 `{index, relevance_score}`）的服务，比如经隧道访问的 GPU 机器 `http://127.0.0.1:11436/v1/rerank`，模型名用 `WXBOT_RERANK_URL_MODEL`（默认 `BAAI/bge-reranker-v2-m3`）。它会先被调用，按链接多样化取 `WXBOT_RERANK_REMOTE_POOL`（50）段候选（每路 RRF 取 `WXBOT_RAG_CANDIDATES` 即 80 段）重排。当远程服务返回 `[0, 1]` 区间 sigmoid 分数时，第一名低于 `WXBOT_RERANK_MIN`（0.02）会直接放弃调模型，低于 `WXBOT_RERANK_CHUNK_MIN`（0.002）的尾部噪声片段会被过滤，再将前 `WXBOT_RAG_LIMIT`（6）段送入提示词。调用失败（机器重启，或者显存满了返回 500）或者超过 `WXBOT_RERANK_TIMEOUT`（1.5 秒）时，如果设置了本地的 `WXBOT_RERANK_MODEL` 就改用本地模型重排前 `WXBOT_RERANK_POOL`（10）段，没设置就保持检索原来的顺序，日志里会写 `reranker … failed (…), skipped for 60 s`，60 秒后再试远程服务。如果 0.7 秒的 CPU 和 300 MB 内存可以接受，建议本地模型也留着，这样 GPU 机器不在时只是慢一点，答案不会变差。用 `... -m wxbot search "学生签证怎么续签"` 检查：有重排模型回应时，每行会多一个 `rr` 分数。

模型运行时大约占 300 MB 内存。要全部去掉：删掉 `data/models/`，从 `.env` 里去掉 `WXBOT_RAG`，再用 Python 执行 `DELETE FROM chunk`（VPS 上没装 `sqlite3` 命令）。

**试用和打开 RAG 回答。** 把模型配置写进 `.env`（`WXBOT_LLM_KEY`；不用智谱 glm-4-flash 时还有 `WXBOT_LLM_BASE`、`WXBOT_LLM_MODEL`、`WXBOT_LLM_EXTRA`，见 `.env.example`）。`wxbot` 用户读不了 `.env`（root，600），所以要用 key 的命令通过 systemd 跑，由它替命令读这个文件：

```bash
systemd-run --quiet --pipe --wait --uid=wxbot --gid=wxbot -p WorkingDirectory=/opt/wechat-bot \
  -p EnvironmentFile=/opt/wechat-bot/.env -E WXBOT_HOME=/opt/wechat-bot \
  /opt/wechat-bot/venv/bin/python -m wxbot ask --rag "学生签证怎么续签"
```

`ask --rag` 在 `WXBOT_RAG` 还是 `0` 的时候也会试 RAG 回答，并打印来源（`rag`）、用到的片段编号、token 数和耗时。评测（[docs/EVAL.md](EVAL.md)）没问题后，设置 `WXBOT_RAG=1` 再 `systemctl restart wechat-bot`，日志里会有 `rag: on, model …`。之后 `log` 表里会有 `route='rag'` 的记录；RAG 没能替代规则答案时，`detail` 里写了原因（`| rag … timeout`、`uncited`（没有摘句）、`unsure`、`unsupported`（摘的句子在资料里都找不到）、`fragment`（找到了，但离开上下文都会看错）、`error`、`no chunks`；`ok cut N` 是有 N 句没发，日志里有这几句和原因）。如果经常超时或答得不好，改回 `WXBOT_RAG=0` 再重启，规则那边不受影响。

**评测。** `eval` 把 `eval/questions.jsonl` 交给规则（`--mode rule`）或规则加 RAG 回答（`--mode rag`，可以用 `--model` 换模型；缓存关掉，每道题都会调用模型；`--gap 15` 每次调用后等 15 秒，免得免费额度的每分钟 token 上限把一轮评测变成一串 429）回答，用和公众号一样的 4 秒预算。`--judge` 用固定的裁判模型对照参考要点给每个回答打 0/1（`WXBOT_JUDGE_MODEL`，默认 glm-4-flash；`WXBOT_JUDGE_BASE` / `WXBOT_JUDGE_KEY` 默认用 `WXBOT_LLM_*` 的；裁判换成 Groq 的 `openai/gpt-oss-120b` 这类推理模型时，还要设 `WXBOT_JUDGE_MAX_TOKENS=200` 和 `WXBOT_JUDGE_EXTRA={"reasoning_effort": "low"}`），这样不同模型的结果可以放在一起比。每次运行按 `--name` 存在 `data/eval/results.json` 里，包含所有运行的报告写到 `data/eval/EVAL.md`（`wxbot` 用户写不了 `docs/`）。和上面一样用 `systemd-run` 跑，比如 `... -m wxbot eval --mode rag --judge`，然后在笔记本上把报告拷回仓库：`scp mcs21-vps:/opt/wechat-bot/data/eval/EVAL.md docs/EVAL.md`。只想用另一家模型跑一次，就把它的三行 `WXBOT_LLM_*` 写进一个只有 root 能读的文件（比如 `/root/groq.env`，权限 600），在 `systemd-run` 那行第一个 EnvironmentFile 后面再加 `-p EnvironmentFile=/root/groq.env`：后面的文件优先，`.env` 不用改，key 也不会出现在命令行里。人工标注写在 `eval/labels.jsonl`（每行 `{"id": "q01", "run": "rag glm-4-flash", "correct": 1}`），报告里会显示裁判和人工的一致率。另外两个参数：`--baseline` 不用规则也不用模型，只回检索第一名的链接，用 `--name "baseline top1"` 跑一次，报告里就能看出规则和模型在纯检索之上多做了多少；`--variants` 会把每道能答的题换几种说法再问一遍（签证换成 sp、准证，换成英文词，前面加一句无关的话，见 `wxbot/metamorphic.py`），报告里多一列“换说法仍带对链接”。每个说法都要调用一次，所以最好配 `--mode rule` 用，用免费模型时记得加 `--gap`。题少的比例（7 道没有答案的题、裁判打分的题）会带 95% 置信区间，两次运行的区间重叠，就说明这套题分不出谁更好。评测默认不走网页搜索和 AI 生活回答这两层，加 `--web` 才走，这样结果能和以前的比，也不会用光 Tavily 的额度；就算加了 `--web`，它们找到的答案也不会存进知识库。

**更大的题库。** 50 道题的置信区间大约有 25 个百分点宽，两个模型基本分不出高低。`eval-generate` 从机器人回答用的资料里再出大约 1000 道：带链接的已教问答、公众号文章、Hub 的 FAQ，以及固定抽样的 400 个 Hub 页面（马来西亚 270 个，通用 130 个），每份两道；另外出大约 120 道应该转人工的题。出题模型（`openai/gpt-oss-120b`）必须从资料里一字不差地摘参考要点，摘的不在原文里就丢掉；照抄标题或已教问法的题、几乎重复的题也丢掉。生成的 `data/eval/questions-big.jsonl` 前面是 50 道人工写的题，后面是生成的（`g0001` 开始，每道带 `from` 说明出自哪份资料）。中途停了再跑一次会接着做。之后给 `eval` 加 `--questions data/eval/questions-big.jsonl`。

**在免费额度上跑长评测。** 每做完一道题就写进 `data/eval/progress/<名字>.jsonl`，同名的评测停了再跑会接着来（`--fresh` 从头开始）。遇到 429 不算作答案，按服务商给的时间等完再问一次。Groq 每个模型每天 1000 次请求、每分钟 8000 token；评测会给线上机器人自己用的模型留出 300 次请求（`WXBOT_EVAL_RESERVE`）和每分钟 4000 token（`WXBOT_EVAL_TOKEN_RESERVE`），用到这条线就停下来等。模型评测一天能跑多少题，主要看下面说的每天 token 上限。这种评测不要用 `--pipe --wait`，换成起一个有名字的后台单元，比如 `systemd-run --unit=wxbot-eval-qwen ...`，用 `journalctl -u wxbot-eval-qwen -f` 看进度。

Groq 还限制**每天的 token**，每个模型 20 万，到了上限之前返回头里看不出来。评测每次调用都会记进 `data/eval/tokens.jsonl`；线上机器人用的模型，评测每天最多用 12 万（`WXBOT_EVAL_LIVE_DAILY_TOKENS`；机器人平时一天大约用 1 万，最多的一天是迎新那天，57740），其他模型最多 19 万（`WXBOT_EVAL_DAILY_TOKENS`）。一次 RAG 回答大约 1500 token，所以每个模型一天大约只能测 80 道题。跑模型的评测要加 `--sample N`：从题库里固定随机取 N 道，每次运行取到的都一样；N 调大时，原来那些题都还在里面，只会补问新加的题。规则和基线不用模型，可以跑全部题目。

问题原文会发给模型服务商（不含用户 id）。回答按问题的哈希存在 `rag_cache` 里，缓存 `WXBOT_RAG_CACHE_DAYS`（7）天；超过回复时间的调用会在后台跑完并写进缓存。模型摘的句子一句都发不出去时，会把原因发回给模型在后台再问一次（`WXBOT_RAG_RETRY=1`；设置 `WXBOT_RAG_SYNC_RETRY=1` 且回复预算至少还剩 `WXBOT_RAG_SYNC_RETRY_MIN_S`（1.5 秒）时，会在本次回复预算内直接重问一次）；日志里会写 `rag: retry for … found quotes` 或 `still has nothing to send`，重试得到的缓存回答，详情里带 `retry after …`。

**按编号挑句子。** 设置 `WXBOT_RAG_PICK=ids` 后，每段资料会显示成带编号的句子（`[2.3] …`），模型只回编号，程序照原文复制这些句子，之后的检查和摘句时完全一样。编号指不到任何句子的，算作摘句对不上原文。在 1208 道评测题上（2026-12-06，gemma4:26b 回答并打分，用 `wxbot/evaluate.py` 里的裁判），1081 道有答案的题答对率从 67.1% 提到 69.0%（59 题由错变对，38 题由对变错，McNemar 卡方 4.1）；摘句对不上原文的从 38 次降到 5 次，转给作者的从 146 题降到 108 题，P50 从 1.51 秒降到 1.22 秒，代价是提示词多用大约 20% 的 token（每题 2185 对 1800）。打开方法是在 `.env` 里写 `WXBOT_RAG_PICK=ids` 再重启；缓存的键里包含提示词，所以旧回答不会被沿用。上面的数字来自一个本地模型，打开前先用线上模型跑一次小的 `eval --sample` 确认。

**提示词字符预算。** 设置 `WXBOT_RAG_PROMPT_BUDGET`（默认 `0` 不启用）可限制发给模型的提示词总字符数，用于压低本地模型延迟（对应 #114）。调用模型前 `rag.pack_hits()` 会先去掉空白归一化后完全重复的片段（记为 `duplicate`）；开启正数预算时预留 10% 安全余量，并整段剔除超出预算的尾部片段（记为 `budget_exceeded`），同时始终保留第 1 段并保持 `[n]` 引用编号严格对齐。正数预算会写入 `rag_cache` 缓存键以便隔离旧缓存，日志或 `ask --rag` 的 `detail` 会记录 `omitted=...(duplicate/budget_exceeded)` 供排查。

告警送达记账：成功后才开始正常冷却；失败时在 60 秒后的下一条同类日志出现时重试，不增加定时器。原始日志留在本机。管理员若只有 MP/PC 渠道，改用已配置的 MonashGuide 作者账号兜底，不能把空 ClawBot 收件人列表当成成功。本次仅本地测试，未部署生产。

## 11. 分析机器人的表现（`wxbot/study.py`）

三个命令只读已有的数据，写出一个文件给人看，不会改知识库。文件在服务器的 `data/study/` 和 `data/eval/` 下。里面有学生的提问原文（没有用户 id），拷到笔记本上看就好，不要提交进仓库。

```bash
# 下面命令的简写
W='systemd-run --quiet --pipe --wait --uid=wxbot --gid=wxbot -p WorkingDirectory=/opt/wechat-bot -p EnvironmentFile=/opt/wechat-bot/.env -E WXBOT_HOME=/opt/wechat-bot /opt/wechat-bot/venv/bin/python -m wxbot'
```

**给裁判做人工标注。** `$W label-export "rag qwen/qwen3.8-27b"` 把这次运行导出成表格。拷到笔记本（`scp mcs21-vps:/opt/wechat-bot/data/study/labels-*.csv .`），在“人工打分”一列填 1 或 0，然后在仓库里运行 `python -m wxbot label-import labels-….csv`，结果写进 `eval/labels.jsonl`。下次的评测报告会显示裁判和你的一致率，以及 Cohen's kappa。引用的时候用 kappa：几乎所有回答都对的时候，一致率高说明不了什么。

**机器人答不上的问题。** `$W misses-export --days 90` 写出 `data/study/misses.csv`：最近 90 天转给作者的、被拦下的、只猜了一个“你问的是不是…”的、走了 AI 生活回答的问题，同一个问题合成一行，带出现次数和自动猜的原因。在“人工归类”一列改正自动猜错的，再运行 `python -m wxbot misses-summary misses.csv`，就会按“结果 × 原因”统计。

**真实提问测试集。** 大题库是模型按机器人自己的资料出的题，而且写拒答规则的时候看过里面那批不可回答题，分数会偏高。`$W real-export` 从日志里抽 150 道真人发过的不同问题（当时答上和没答上的各一半，固定随机种子，再跑一次得到同一张表），写到 `data/eval/real-candidates.csv`。会排除作者的管理员对话和作者自己的微信（`WXBOT_OWNER_WXID`）、命令、闲聊、打招呼、被拦下的消息、重复的问题、已经原样教过的问法，以及 `eval/questions.jsonl` 里已有的题；电话、邮箱和学号换成 `[号码]`。每条候选还会用现在的过滤规则（`triage.screen_miss`）再筛一遍，因为 2026-11-16 之前闲聊是按普通“没答上”记的；会打印各类被筛掉多少条。“当时的结果”一栏写明当时机器人有什么（2026-10-24 之前只有规则，之后有 RAG，2026-11-28 起有官网补查）：评测跑的是现在的机器人，所以早期没答上的问题照样有用。`--n 0` 按时间顺序写出全部真实提问，趁日志还没过 90 天先跑一次。拷到笔记本，填“能答吗”（1、0，或者 x 表示不是问题），能答的再填至少一个参考链接和参考要点，然后 `python -m wxbot real-import real-candidates.csv` 写出 `data/eval/questions-real.jsonl`（空着的行和 x 行跳过，能答却没填链接的会列出来）。用 `eval --mode rag --judge --questions data/eval/questions-real.jsonl` 打分，再用上面的 `label-export` 给这次运行的裁判做人工标注。这两个文件都不要提交，里面是真人打的字。

**知识库是怎么变的。** `$W research-export` 写出 `data/research/<日期>/`：`questions.jsonl`（上面的研究存档）、`qa.jsonl`（每条问答的来源 `owner` / `auto_web` / `auto_ai`、创建和更新时间、命中次数、答案长度）、`revisions.jsonl`、`proposals.jsonl`（带 `decided_at` 和 `decided_via`：`single` 是单条处理，`bulk` 是「采纳/驳回 全部」，`auto` 是机器人自己关掉的）和 `events.jsonl`（机器人让作者选数字时选了几、隔了多久，每次「撤销」，以及转给作者的问题怎么结案的：`handoff_closed` 带 `status`（`answered` / `ignored`）、`waited_s`、`asked_at`、`channel`、`by`（`owner` 是作者自己处理，`user_rule` 是「不转」「拉黑」时一起关掉的），没有问题原文和用户 ID，所以不随 90 天日志删除）。不导出答案原文。2026-12-20 之前关掉的建议没有处理时间。`questions.jsonl` 的 `detail` 里，`top=` 是重排最高分（带 `raw` 的是本机模型的原始分，不能和远程的概率比），`human` 那几行的 `after rag` 表示这个人刚收到 RAG 的回答就要求找人。

**两个模型对比与消融实验。** 用不同的名字跑两次评测（或者用 `--ablate lexical-only` / `no-rerank` / `no-rules` / `no-abstain-guard` / `pick-ids`），然后 `$W eval-diff "rag a" "rag b"`（含精确双侧 McNemar p 值）或 `$W eval-ablate "基线" "消融1" "消融2"` 输出含选择性准确率、误答风险和澳洲术语泄漏率的消融汇总表。

**人工盲评与跨家族裁判偏差审计。** 用 `blind-export "run1" "run2" --out blind.csv --key blind.key.json` 隐藏运行名、路由和裁判打分后再盲评，标完运行 `blind-import blind.csv --key blind.key.json` 回写 `eval/labels.jsonl`。用 `eval-judge <run> --judge-model ...` 对既有运行换跨家族裁判重评，再用 `judge-audit <run>` 查看 Fleiss' kappa、同源裁判警告、Rogan-Gladen 偏差校正准确率和校区术语泄漏率。
