# Operations runbook

[中文](OPERATIONS.zh-CN.md) · English

Production is one systemd service on the VPS reached as `ssh mcs21-vps` (the same box as Monash Hub).
Nothing here needs the model-based tooling: every step is a shell command.

## 1. What runs where

| Thing | Where |
|---|---|
| Code, venv | `/opt/wechat-bot/` (root-owned; the service cannot modify its own code) |
| Data | `/opt/wechat-bot/data/` (owner `wxbot`, mode 700): `kb.sqlite`, `account.json` (iLink token, mode 600), `mamo.ts`, `hub-i18n/` |
| Secrets | `/opt/wechat-bot/.env` (root, mode 600; `WXBOT_MP_TOKEN`) |
| Service | `wechat-bot.service`, one process: the `/mp` server on `127.0.0.1:8102` **and** the iLink long-poll loop (`MemoryHigh=3G`, `MemoryMax=4G`) |
| Sync job | `wechat-bot-mamo.timer` (every 6 h) → `wechat-bot-mamo.service`: copies Monash Hub's `frontend/data/mamo.ts` and `frontend/i18n/{index,handbook-terms}.ts` into `data/` (as root, because `/opt/monash-hub` is not readable by `wxbot`) and indexes new 马莫百科 posts |
| Backup | `wechat-bot-backup.timer` (03:30) → `wechat-bot-backup.service`: `python -m wxbot backup`, a copy of `kb.sqlite` in `data/backups/`, newest 14 kept (§8) |
| nginx | site `wxbot` (`/etc/nginx/sites-available/wxbot`, source `deploy/nginx-wxbot.conf`): `/mp`, `/health` and `/web/ask` (§5c) are proxied; everything else is 404 |
| Certificate | Let's Encrypt via certbot webroot `/var/www/html`, renewed by the existing certbot timer |
| DNS | `wxbot.secureview.tech` A record → the VPS (set at name.com) |
| Monash Hub | `127.0.0.1:8100` (API), checkout `/opt/monash-hub/repo` |

Health: `systemctl is-active wechat-bot`, `journalctl -u wechat-bot -n 50`, and
`cd /opt/wechat-bot && sudo -u wxbot WXBOT_HOME=/opt/wechat-bot venv/bin/python -m wxbot status` (JSON: login state,
age of the last iLink poll, counts, pending questions). Normal operation needs no log-watching: problems are
pushed by `wxbot/alerts.py` to the owner's own WeChat through MonashGuide (`WXBOT_OWNER_WXID`). When MonashGuide is
logged out or cannot send, alerts go to the owner's mail, if `WXBOT_ALERT_EMAIL`, `WXBOT_ALERT_FROM` and
`WXBOT_RESEND_API_KEY` are all set (Resend, the provider Monash Hub uses; the sender's domain must be verified there).
ClawBot is tried last, and first only where MonashGuide is not set up. Each channel that did not take an alert is in
the journal with the reason. Mail carries alerts only, not 待答 notes or digests. Questions that have waited over a day
get the owner one reminder a day ("⏰ 有 N 个问题等了超过一天还没回复").
Every evening at 22:00 (`WXBOT_AUTO_DIGEST_HOUR`) the owner gets "🌙 今日知识库动态": auto-added Q&As, proposals to
approve, answers that no longer match the official pages and answers due for review. A quiet day still gets the one line
"今天知识库没有新动态", so no message at all means something is wrong. The 22:00 digest, the weekly digest and the 待答
reminder are only marked as sent once the send worked; otherwise they are retried on the next check and the owner gets
one alert ("…没发出去，机器人会自动重试"). The 22:00 text is kept in `kv.auto_digest_pending` until it goes out, so a retry
sends the same items. `journalctl -u wechat-bot | grep digest` shows each send ("sent to N recipient(s)").

For a check from outside the box, `GET /health` on the bot (`127.0.0.1:8102/health`) answers 200 while the owner can be
reached and 503 when the ClawBot session expired or its polling stopped for 15 minutes, with counts only
(`last_poll_age_s`, `session_expired`, `pending`). `deploy/nginx-wxbot.conf` has a `location = /health` block that
exposes it as `https://wxbot.secureview.tech/health`; install the updated file and `nginx -t && systemctl reload nginx`,
then point any free uptime monitor, or a cron `curl -fsS` on the home server, at it. Delete the block to keep it local.

## 2. Deploy a change

The receiver makes the staging directory traversable (755) before rsync; mktemp defaults to 700, which would prevent the service user from entering the application directory.

Unanswered replies link the Hub homepage and `/mamo`; they do not embed the question in a search URL.
This applies to official-account, private-chat and group-chat replies. No configuration or data migration is needed.

Answers without a specific Hub page also link the Hub homepage, including taught Q&A, articles, RAG sources and owner replies. Chinese questions are never appended as encoded search queries.

**Merging to `main` deploys.** When the tests pass on a push to `main`, `.github/workflows/deploy.yml` sends that
commit's files to the VPS. The deploy key in the repository secrets can do one thing there: root's `authorized_keys`
runs it as `command="/usr/local/sbin/wechat-bot-receive",restrict`, which is `deploy/receive.sh`. It rsyncs the files
into `/opt/wechat-bot` the same way `push.sh` does, writes the commit to `DEPLOYED_COMMIT`, runs `install.sh` and
restarts. If the bot is not active 8 seconds later, the previous code goes back and the workflow fails. A Q&A file
change is not imported automatically (an import can add a second copy of a pair whose answer was edited); the
workflow leaves a notice, and §6 has the commands. Rerun a deploy from the Actions tab with "Run workflow".

Set it up once with `sh deploy/setup-actions-deploy.sh` from a laptop checkout (`mcs21-vps` alias and `gh` logged in).
Secrets: `DEPLOY_HOST`, `DEPLOY_PORT` (optional, default 22), `DEPLOY_SSH_KEY` (the private half of a key used for
nothing else) and `DEPLOY_KNOWN_HOSTS` (`ssh-keyscan` of the VPS). Revoke by deleting the key's line from root's
`authorized_keys`.

By hand, from a laptop checkout of this repo, with the `mcs21-vps` SSH alias working:

```bash
.venv/bin/python -m pytest -q && ./deploy/push.sh
```

The first time on a laptop there is no `.venv` yet: `python3 -m venv .venv && .venv/bin/pip install -r
requirements-dev.txt`. When the same commit has already passed CI on GitHub, `./deploy/push.sh` alone is enough.
`push.sh` refuses to run from a checkout that is not exactly `origin/main` with no local changes, because the server
once ran a laptop copy that was ten pull requests behind. `WXBOT_PUSH_ANY=1 ./deploy/push.sh` overrides that.

`push.sh` rsyncs the code (excluding `venv/`, `data/`, `.env`), runs `deploy/install.sh` (creates the `wxbot` user and
venv if missing, installs requirements, installs the systemd units) and restarts the service. **Do not rsync by hand
with `--delete`**: that once removed the VPS venv. The iLink update cursor is stored in the database, so a restart
loses no messages.

## 3. First install on a fresh server

1. `rsync` the repo to `/opt/wechat-bot/` and run `sh /opt/wechat-bot/deploy/install.sh` as root.
2. `/opt/wechat-bot/.env` with a random `WXBOT_MP_TOKEN` (see `.env.example`), `chmod 600`.
3. DNS: an A record for the callback host (`wxbot.secureview.tech`) to the server.
4. nginx: install `deploy/nginx-wxbot.conf` as `/etc/nginx/sites-available/wxbot`, symlink into `sites-enabled`.
   Start with only the port-80 `server` block, run
   `certbot certonly --webroot -w /var/www/html -d <host>`, then install the full file and `nginx -t && systemctl reload nginx`.
5. If Monash Hub is on the same box, the sync job works as is. Otherwise set `WXBOT_HUB_API=https://monashhub.secureview.tech/api/v1`
   and `WXBOT_HUB_FILES_URL=https://raw.githubusercontent.com/Waldo0926/monash-hub/main` in `.env`: `mamo-sync` then downloads
   `mamo.ts` and the i18n files from the Hub's repository instead of copying them from `/opt/monash-hub` (§9).
6. `systemctl enable --now wechat-bot-mamo.timer wechat-bot-backup.timer wechat-bot.service`.
7. Log in (§4) and configure the 公众号 (§5).

## 4. iLink (ClawBot) login: first time, and whenever the session expires

Symptoms of an expired session: the owner's chat stops answering; `status` shows `session_expired`; the log says
`iLink session expired`. (The 公众号 side keeps working.)

```bash
ssh mcs21-vps 'systemctl stop wechat-bot-login 2>/dev/null; systemd-run --unit=wechat-bot-login --uid=wxbot --gid=wxbot \
  -p WorkingDirectory=/opt/wechat-bot -E WXBOT_HOME=/opt/wechat-bot \
  /opt/wechat-bot/venv/bin/python -m wxbot login'
scp mcs21-vps:/opt/wechat-bot/data/login-qr.png .     # open it and scan with WeChat on the phone
```

- The QR code lasts about 2 minutes and is refreshed up to 10 times (`journalctl -u wechat-bot-login` shows the status);
  re-copy `login-qr.png` after a refresh.
- **Whoever scans becomes the owner/admin**, so scan with the account that should receive "待答" notes. In WeChat answer
  "接入 OpenClaw: 是" and a chat named "WeChat ClawBot" appears; the bot's iLink identity is `…@im.bot`.
- Accounts outside mainland China are served from `ilinkai.wechat.com`, which sits behind a CDN that ends long polls with
  HTTP 524 after ~15 s. The client treats 524/504 as "no messages yet" (`ilink.EMPTY_POLL_STATUSES`).
- Afterwards: `systemctl restart wechat-bot`.

## 5. 公众号 (official account) setup

微信开发者平台 (developers.weixin.qq.com) → 公众号 → 基础信息 → **域名与消息推送配置 → 消息推送 → 启用**:

| Field | Value |
|---|---|
| URL | `https://wxbot.secureview.tech/mp` |
| Token | the value of `WXBOT_MP_TOKEN` in `/opt/wechat-bot/.env` |
| EncodingAESKey | "random generate" (unused in plaintext mode) |
| Message encryption | **明文模式 (plaintext)**, data format **XML** |

Tencent immediately calls the URL with a signed `GET`; the bot answers it (HTTP 200 with the `echostr`). Notes:

- Enabling the server configuration switches off the backend's own auto-replies, including the welcome message.
  The bot sends the welcome itself: set it from the owner chat with `关注语 <text>`.
- Turn off 位置上报 (users' location is sent on every visit and ignored; [issue #16](https://github.com/Waldo0926/wechat-bot/issues/16)).
- Unverified personal accounts cannot use the customer-service push API, so replies are passive only (≤ 5 s, ≤ 2048 bytes).
- Changing the token needs the same value in `.env` and the backend, then `systemctl restart wechat-bot`.

## 5b. MonashGuide personal account (group chats)

Students @ the **MonashGuide** WeChat account (nickname 马莫百科) in group chats, or message it privately. It is a
separate small account logged in to PC WeChat 3.9.8.25 inside the unofficial
[jwping/wxbot](https://github.com/jwping/wxbot) Docker image, which hooks the client. **The account can be banned**;
never log the owner's main account in here. The image is closed-source, so it runs isolated with only a loopback port.

| Thing | Value |
|---|---|
| Container | `wxbot-wechat` (`--restart unless-stopped`, volume `wxbot-wechat-home`, 3 GB memory cap) |
| wxbot API | `127.0.0.1:8110` (no auth; it also returns the account's database key - keep it on loopback) |
| Our callback | `http://172.17.0.1:8112/pcwx/<WXBOT_PCWX_SECRET>` on the docker bridge; registered by the bot on start |
| `.env` | `WXBOT_PCWX_API=http://127.0.0.1:8110`, `WXBOT_PCWX_SECRET=<random>` |
| Owner | `WXBOT_OWNER_WXID=<owner's wxid>`: misses in a group @ him there (his reply @-ing the asker is learned); other misses are sent to his WeChat, where admin commands work |

Only group messages that @ the account and private messages are handled; everything else said in a group is dropped
unread. Replies in a group @ the asker; a forwarded question answered with 「答」 goes back to that group.

First run / re-login: `docker run -d --name wxbot-wechat --restart unless-stopped --security-opt seccomp=unconfined
-p 127.0.0.1:8110:8080 -v wxbot-wechat-home:/home/wxbot --memory 3g -e WXBOT_ARGS="-w -b"
registry.cn-shanghai.aliyuncs.com/jwping/wxbot:v1.10.1-9-3.9.8.25`, wait 3-5 min, then
`docker logs --tail 3 wxbot-wechat` shows `Not logged in, please login http://weixin.qq.com/x/...`: turn that URL into a QR
code (`python -c "import qrcode,sys;qrcode.make(sys.argv[1]).save('qr.png')" URL`) and scan it with MonashGuide's phone.
It expires in a few minutes. After a container restart `-b` clicks "log in" and the phone only has to confirm.
Check: `curl -s 127.0.0.1:8110/api/checklogin` → `"status":1`. The bot checks this every 10 minutes and mails the
owner (§1) when the account has been logged out for 10 minutes (logged out on the phone, or `wxbot-wechat`
restarted, for example by a Docker restart or prune); `docker restart wxbot-wechat` and confirm on the MonashGuide
phone. It picks the account up again by itself, no bot restart needed. Known risk: Tencent may refuse 3.9.8.25 ("版本太低").

## 5c. Monash Hub's Ask panel (`/web/ask`)

The "提问" panel in the corner of every Monash Hub page asks the bot through `POST /web/ask` (`wxbot/web.py`), so
the website gets the same taught answers, 马莫百科 articles and RAG quotes as the 公众号. Monash Hub's backend
makes the call, never the browser, with `Authorization: Bearer <WXBOT_WEB_SECRET>`.

1. Generate one value (`openssl rand -hex 32`) and put it in both `/opt/wechat-bot/.env` as `WXBOT_WEB_SECRET` and
   Monash Hub's `.env` as `WXBOT_WEB_SECRET`, with `WXBOT_URL=https://wxbot.secureview.tech` on the Hub side.
2. Install the updated `deploy/nginx-wxbot.conf` (it has a `location = /web/ask` block), `nginx -t && systemctl
   reload nginx`.
3. `systemctl restart wechat-bot`, then restart the Hub's API container.
4. Check: ask something you taught in the panel; the reply is labelled 马莫百科.

The Hub's API runs in a Docker container, which cannot reach this host's `127.0.0.1:8102`, so the call goes through
nginx like the 公众号's does. The bearer token is the only thing that lets a caller in; without it the route answers
401, and with `WXBOT_WEB_SECRET` empty it does not exist. The same setup keeps working after a move (§9).

**Forwarding to the owner.** With `"forward": true` in the request, a question nothing answers goes into the 待答
list like one from the 公众号 (route `forwarded`), and the owner answers it the same way (`答 N ...` or quoting the
note). Nothing is pushed to the visitor: the website and the App call again with `"replies": true` and the same
visitor id and get the replies of the last 30 days. Small talk, noise and adverts are not forwarded, one visitor gets
`WXBOT_PENDING_DAILY` (5) a day. There is no cap across visitors: notes about web questions reach the owner at most once every `WXBOT_WEB_NOTE_GAP_S` (600) seconds, the ones in between as one list. Without `forward`
the route behaves as before. Web visitors are logged as `web:<hash>` (a hash of the browser's
id, never the id itself) and purged on the same schedule as everything else (§8). One visitor gets 8 questions a
minute, like everyone else.

## 5d. New 马莫百科 posts on Monash Hub (`wxbot/hubpost.py`)

The post list is `frontend/data/mamo-posts.json` in the monash-hub repository. The website, the mainland site
and the mini program read it, and `mamo-sync` copies it here. Nothing can list the account's posts for us
(personal 订阅号 lost the publish-list API in July 2025, and the links are not searchable), so the owner sends the
article link once:

1. The owner sends the link to the bot, alone or as `收录 <link> [topic]` (topic: 政策, 新生, 签证, 交换, 系统;
   guessed from the title when left out).
2. The bot stores the article and indexes it for the RAG answer right away (it used to wait for the 6-hour sync).
3. With `WXBOT_GITHUB_TOKEN` set, it reads the cover and date off the article page, makes the 720x306 cover,
   commits both to a `mamo/post-…` branch through the GitHub API and opens a pull request.
4. When every check on the pull request has passed it merges it (squash), which deploys the Hub as usual, and
   tells the owner. A failed check, or checks still running after 40 minutes, is left for the owner with the
   link. `WXBOT_HUB_AUTOMERGE=0` always leaves the merge to him.

The token: GitHub → Settings → Developer settings → Fine-grained tokens, repository access `monash-hub` only,
permissions Contents and Pull requests set to read and write. Put it in `.env` as `WXBOT_GITHUB_TOKEN=` and
restart `wechat-bot`. Posts from another account are only stored, never put on the Hub.

The 公众号 server also listens for `MASSSENDJOBFINISH` and `PUBLISHJOBFINISH`. If WeChat sends one with article
links after a post goes out, the bot does the same as 收录 on its own and tells the owner. Whether it does for
posts sent from the 公众号 backend is not documented; `journalctl -u wechat-bot | grep JOBFINISH` after the next
post shows whether anything arrived.

## 6. Everyday administration

All from the owner's ClawBot chat (list: `管理`). Typical flow: a "❓ 待答 #12" note arrives → reply
`答 12 <answer> | <link>` (or just `12 <answer>`; or quote the note and write the answer). The asker sees the answer on their next
message and the pair is stored as a new Q&A; add other ways to ask it with `也问 <id> <phrasing>`. `试 <question>` shows what
a stranger would get and which route produced it.

Once a week (Monday from 09:00 server time) the owner gets "📊 本周小结": the questions nobody answered, each with the
Q&A it almost hit and the `也问` to send, and the questions answered with "你问的是不是…". `未命中 [days]` shows the same
at any time. When students use another word for a taught topic (visa for 签证), `同义词 签证=visa=EMGS` makes them one
word for matching; `同义词` lists the groups and `同义词 删 visa` removes a word. The thresholds (`WXBOT_QA_STRONG`,
`WXBOT_QA_WEAK`, `WXBOT_QA_NEAR`) are checked against the labelled questions in `tests/test_qa_files.py`.
A taught phrasing that shares only words like 最晚, 什么时候 or 多久 with a question counts half, so a deadline
question about something else never gets that answer directly; it still shows up as an almost hit. Avoid phrasings
that are mostly such words ("最晚什么时候到学校" is fine because of 到学校).

A second admin: send `管理员 配对`, which gives a six-digit code valid for 10 minutes. The new admin sends `配对 <code>`
from their own WeChat, privately to MonashGuide or to the 公众号 (not in a group), and the owner is told who joined. Five wrong
codes void it, and a restart does too. `管理员` lists everyone with a number and `管理员 删 <number>` removes an admin
added this way; the QR scanner and `WXBOT_OWNER_WXID` are fixed. Admins on the 公众号 can use every command but get no
待答 notes or alerts, because a personal 订阅号 cannot push to them; alerts only go to the owner (MonashGuide, then mail, then ClawBot).

From the server, as root (e.g. before the owner chat is logged in again). `deploy/cli.sh` runs a command as `wxbot` with
the service's `.env`. Without that file a command falls back to the default vector model, and an import run that way on
2026-12-24 began to overwrite the index of the live bot.

```bash
sh /opt/wechat-bot/deploy/cli.sh teach "问题" "答案" --url https://...
sh /opt/wechat-bot/deploy/cli.sh ask "FIT2102学什么"
sh /opt/wechat-bot/deploy/cli.sh mamo-add https://mp.weixin.qq.com/s/...
```

The running service notices changes made by other processes (SQLite `PRAGMA data_version`), no restart needed.

`qa/mamo-topics.json` holds answers written from the 马莫百科 posts (选课, 缴费, Moodle, 交作业, 报到, Allocate,
交换, 入台证, 续签, 出勤, 毕业, 常用网站) and from monash.edu.my (General Studies / MPU, transport, campus map,
M-Pass, hurdles and supplementary assessment). After `deploy/push.sh` it is on the VPS; import it (again after it gains pairs):

```bash
sh /opt/wechat-bot/deploy/cli.sh import-qa /opt/wechat-bot/qa/mamo-topics.json
sh /opt/wechat-bot/deploy/cli.sh import-qa /opt/wechat-bot/qa/parents-topics.json
```

`qa/parents-topics.json` holds 23 answers for what parents and applicants ask (高考 and other entry scores, 没有高考成绩, MUFY,
Diploma, IELTS, scholarships, transfer to Australia, exchange programs, fees and the 6% service tax, visa cost, living costs,
accommodation, the health centre, insurance, campus security, the testamur, 学历认证, rankings, what the university may tell
parents, the campus, and applying through the author). Every sentence comes from the Monash Hub parents page, which was
checked against the official pages on the dates the answers give, and each answer ends with the official link. Fees, scores
and rankings change every year: when the parents page is updated, update this file and import it again with `--replace`.
`tests/test_qa_seeds.py` checks that no phrasing in `qa/` belongs to two pairs and that every phrasing finds its own pair.

`qa/hub-topics.json` sends people who ask about electives to Monash Hub: the electives page, the unit list filtered to
"no exam listed" or "no prerequisite listed", and the full unit list. The bot names no unit as easy; the answers say that
"not listed" is what the Handbook says and that the degree decides what counts as a free elective. Import it the same way:

```bash
sh /opt/wechat-bot/deploy/cli.sh import-qa /opt/wechat-bot/qa/hub-topics.json
```

Importing again skips pairs already there, but adds any new phrasings the file has for them. When a post changes, edit the answer with `改 <编号>` in ClawBot. If you
edit an answer in the file instead, import with `--replace`: the pair with the same first phrasing gets the new answer
and keeps its number. Without it, an edited pair is imported as a second copy. Phrasings taken out of the file stay
live until you remove them with `不问 <编号> <问法>`.

The bot and the files are both taught, so either can be ahead. `--replace` leaves alone a pair that was taught or
changed in chat since an import last found it the same as a file, and prints it as `kept`. Check first with:

```bash
sh /opt/wechat-bot/deploy/cli.sh qa-diff /opt/wechat-bot/qa/*.json
```

It changes nothing. It lists pairs that answer differently from the files (and whether they changed on the bot), and
pairs taught on the bot that are in no file; copy those into a file with `export-qa` and a pull request. When the file is
the right side, import again with `--replace --force`. A replaced answer is not lost: `历史 <编号>` lists the old versions
of a pair and `回滚 <编号> [序号]` puts one back (the newest 20 are kept in the `qa_revision` table). Adding a pair via
`教` runs a deterministic pre-write check (`KB.check_qa_conflict()`): exact duplicate answers are blocked with an `也问`
hint, and near-duplicate phrasings/answers warn to use `改`. Nightly `crosscheck` findings with single-sentence
disagreements also queue `update_qa` proposals (`采纳 P编号`) once in the 22:00 digest.

**When an official page an answer cites changes.** Every 6 hours `wxbot/watch.py` reads Monash Hub's
`/api/v1/official-changes` (needs Monash Hub after 2026-12-17) and sends the owner, in ClawBot, each changed page that one of
the bot's answers links (its `url` or a link in the text) or a Monash Hub FAQ cites: the page, which answers use it, and up
to 3 sentences added and 3 removed. It changes no answer. Monash Hub reads these pages every day. The cursor is the `kv`
row `official_watch_since`; the first run only sets it.

For the Malaysia calendar, the alert uses dated milestones from the Hub when available and marks cited answers that carry dates. Verify the live Hub API and use the Q&A import above to publish the revised holiday and withdrawal replies.

## 7. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Owner chat silent, `session_expired` in `status` | iLink session expired → §4 |
| `getupdates HTTP 524` in the log | normal on the international host; handled as an empty poll. Only a problem if it also says `ret=`/`errcode` |
| `hub GET /units failed after 0.4s: TimeoutError` at INFO | one Hub call ran out of reply time; three timeouts in a row alert as "连不上 Monash Hub" |
| `poll error (1/3)` or `(2/3)` with HTTP 522 | the CDN dropped one poll; the retry fixes it, so it is logged at INFO. Three in a row (`3/3`) alerts the owner |
| Followers get no reply at all | `systemctl status wechat-bot`; nginx/cert (`curl -I https://wxbot.secureview.tech/mp` should be 403 for an unsigned request); token mismatch → `bad signature` warnings |
| "我还在查，稍等几秒再发一次" | the answer took > 4 s (usually Monash Hub slow); WeChat gives up at 5 s. The retry usually hits the finished answer |
| Handbook answers in English | `data/hub-i18n/*.ts` missing/stale → `systemctl start wechat-bot-mamo.service` and check it succeeded |
| New 马莫百科 post not found | wait for the 6-hour timer or `mamo-add <link>`; the post must be listed in Monash Hub's `mamo.ts` for the timer to see it |
| `FIT…` "不在 2027 Handbook" shown with a 2026 answer | intended: the unit was dropped from the default year. Students can ask for a year themselves ("FIT2102 2026"); to answer from this year's Handbook by default until the new year, set `WXBOT_HUB_YEAR=2026` in `.env` and restart |
| A question was forwarded though Monash Hub was down | fixed: the asker now gets "查询服务暂时连不上" and nothing is forwarded |

## 8. Backups, retention, end of life

- **Nightly backup.** `wechat-bot-backup.timer` (03:30) runs `python -m wxbot backup`, which writes a consistent copy
  (SQLite online backup) to `data/backups/kb-YYYYmmdd-HHMMSS.sqlite` and keeps the newest 14. Enable it once with
  `systemctl enable --now wechat-bot-backup.timer`. These copies are on the same disk: add `/opt/wechat-bot/data/backups`
  to the off-site / j1900 pull ([issue #1](https://github.com/Waldo0926/wechat-bot/issues/1)).
- **Restore:** `systemctl stop wechat-bot`, copy the chosen `kb-*.sqlite` over `data/kb.sqlite` (owner `wxbot`, delete
  `kb.sqlite-wal` and `kb.sqlite-shm` first), `systemctl start wechat-bot`.
- **Freshness check and scratch restore drill:** `python -m wxbot backup-check --max-age-hours 36 --notify` (or
  `deploy/check-backup-freshness.sh`) opens the newest `kb-*.sqlite` with `mode=ro&immutable=1` (so WAL-mode backups
  inside read-only directories pass without creating `-wal` or `-shm` files), verifies `PRAGMA quick_check` and age
  under 36 hours, and exits non-zero if stale, missing, or corrupt. `python -m wxbot backup-drill --notify` (or
  `deploy/backup-drill.sh`) copies the newest backup into a temporary directory, runs `PRAGMA integrity_check`, checks
  total table count and non-empty core tables (`qa`, `qa_phrase`, `article` >= 1; `pending` and `outbox` may be 0),
  verifies `KB()` opens it cleanly, and deletes the temporary copy without touching live `data/kb.sqlite` or existing
  backups. With `--notify`, failures send an owner alert through the same channels in the same order as the bot's
  own alerts (§1): MonashGuide, mail, ClawBot (with the owner's session token read from live `data/kb.sqlite` opened
  read-only). Alerts are deduplicated per check type for 24 hours under
  `STATE_DIRECTORY` (`/var/lib/wechat-bot-backup-alerts`). `deploy/install.sh` installs the four optional units
  (`wechat-bot-backup-check.{service,timer}` daily 05:00 and `wechat-bot-backup-drill.{service,timer}` Sunday 05:30)
  without enabling them automatically; enable them explicitly with `systemctl enable --now`.
- **Taught answers on their own:** `python -m wxbot export-qa > qa.json` writes every Q&A with its phrasings, answer and
  link, and nothing about users; `python -m wxbot import-qa qa.json` adds them to another database (pairs already there
  only get their missing phrasings). Handy for review, or for moving to a new server.
- Undelivered 公众号 replies older than `WXBOT_OUTBOX_DAYS` (30) are no longer shown; `统计` counts them.
- **Retention** ([issue #10](https://github.com/Waldo0926/wechat-bot/issues/10)). Once a day the bot deletes questions
  in `log`, closed 待答 questions and undelivered replies older than `WXBOT_LOG_DAYS` (90), and delivered replies older
  than `WXBOT_OUTBOX_DAYS` (30). `python -m wxbot purge` does the same at once. Taught Q&A, open 待答 questions and
  contacts are kept. The database runs with `secure_delete`, so deleted text is overwritten in the file; the nightly
  backups still hold it until they rotate out (14 days).
- **Research archive (optional).** With `WXBOT_RESEARCH_SALT` set in `.env`, every logged question is also written to
  `research_log` with the user id replaced by an HMAC of it (the same person in a group and in a private chat gets one
  id), and kept for `WXBOT_RESEARCH_DAYS` (730) instead of 90. The salt never goes into `kb.sqlite`, so a copy of the
  database or a backup cannot link a row to a person on its own; keep the salt out of git and out of the backups.
  `删除我的数据` removes these rows too. Changing the salt starts new ids, so set it once. Turning it on keeps students'
  question text longer than the 90 days users were told about, so update the privacy note they see before enabling it.
- **Deleting one person.** A user sends `删除我的数据` and everything stored under their id goes (questions, 待答,
  queued replies, contact row); the request itself is not logged. When someone asks the owner instead, `删数据 <待答编号>`
  does it for the person who asked that question. Q&A taught from their question stay.
- Server expiry date: to be confirmed by the operator (待本人确认); the migration plan is in §9.

## 9. Moving to another host (server expiry date: to be confirmed by the operator)

Everything the bot needs is in `/opt/wechat-bot` plus one Docker volume, so the move is a copy and a DNS change. Before choosing a target machine or cutover window, check all services sharing the current VPS and their measured resource usage:

| Co-located service on the same VPS | Measured memory / notes |
|---|---|
| `wechat-bot.service` (bot + RAG embeddings) | 2.2 to 2.4 GB resident, 2.8 GB peak (set `MemoryHigh=3G`, `MemoryMax=4G` in systemd) |
| `wxbot-wechat` container (MonashGuide PC WeChat, optional group-chat channel) | about 1.6 GB resident (keep a 3 GB Docker memory cap for headroom) |
| Monash Hub API (`127.0.0.1:8100`, co-located stack) | about 0.5 GB resident; plus Monash Hub web frontend and PostgreSQL (see `monash-hub/docs/DEPLOYMENT.md` for its full migration runbook) |
| Shared `nginx`, Let's Encrypt (`certbot` timer), and systemd timers | `wechat-bot-mamo.timer`, `wechat-bot-backup.timer`, optional backup check/drill timers, plus Monash Hub timers |

What is specific to the current VPS and how each bot component moves:

| On the current VPS | On the new host |
|---|---|
| Code and venv in `/opt/wechat-bot` | `rsync` the repo (as `push.sh` does, pointed at the new SSH alias) and run `deploy/install.sh` |
| `data/kb.sqlite`, `data/account.json`, `data/hub-i18n/`, `data/mamo.ts` | copy `data/` as user `wxbot` (mode 700); take the database from a fresh `python -m wxbot backup` file, never the live file |
| `.env` | copy, then set `WXBOT_HUB_API=https://monashhub.secureview.tech/api/v1` and `WXBOT_HUB_FILES_URL=https://raw.githubusercontent.com/Waldo0926/monash-hub/main` unless Monash Hub moves to the same machine |
| Co-located Monash Hub (`127.0.0.1:8100`, `/opt/monash-hub/repo`) | switch to the public API if separated; `mamo-sync` then downloads the post list and Chinese files from the Hub repository (the `install` steps in `wechat-bot-mamo.service` are allowed to fail) |
| nginx + Let's Encrypt on a public IP | a public IP again (same nginx file, new certificate), or a tunnel when the host is behind a home connection (below) |
| `wxbot-wechat` container (MonashGuide's PC WeChat, volume `wxbot-wechat-home`) | `docker run` the same image (§5b) and either copy the volume (`docker run --rm -v wxbot-wechat-home:/from -v $PWD:/to alpine tar czf /to/home.tgz -C /from .`) or log in again by QR; measured usage is about 1.6 GB of RAM (3 GB cap) |
| Timers and nginx reload by root | `systemctl enable --now wechat-bot-mamo.timer wechat-bot-backup.timer wechat-bot.service` (plus optional backup check/drill timers) |

**Target host sizing and options.** Bot resident memory (2.2 to 2.4 GB, peak 2.8 GB) plus `wxbot-wechat` (~1.6 GB) total roughly 3.8 to 4.4 GB before counting Monash Hub (~0.5 GB API plus frontend and PostgreSQL). Two options avoid unnecessary spending:

- **Home Linux host** (Debian, 4 cores, 7.8 GB RAM, dynamic IP). With 7.8 GB RAM, the host can run `wechat-bot` (2.2 to 2.4 GB resident, 2.8 GB peak) and the `wxbot-wechat` container (~1.6 GB) together as long as no other heavy services compete for memory; if Monash Hub also moves to the same machine, monitor combined memory closely or split Monash Hub onto a separate host. The 公众号 callback needs a stable HTTPS URL, which a free **Cloudflare Tunnel** gives a host behind NAT: run `cloudflared` on the home Linux host and route `wxbot.secureview.tech` to `http://127.0.0.1:80` (keep nginx in front with only the `/mp`, `/health`, and `/web/ask` locations; the tunnel terminates TLS, so a port-80 server block is enough and certbot is not needed). The DNS zone `secureview.tech` must be on Cloudflare for that (free plan, change nameservers at the registrar; other records such as `monashhub` stay "DNS only").
- **Another VPS** (minimum 4 GB RAM for `wechat-bot` alone, or 8 GB RAM if co-locating `wxbot-wechat` and Monash Hub): follow the same steps as §3.

If Monash Hub moves to the same machine, keep `WXBOT_HUB_API` local and leave `WXBOT_HUB_FILES_URL` empty; the sync job then copies from the local checkout as it does now.

**Migration order and estimated downtime.** Lower the DNS TTL for `wxbot.secureview.tech` to 60 to 300 seconds at least 24 hours ahead. The old host stays live until step 2, so actual cutover downtime for `wechat-bot` is about **5 to 15 minutes** (plus any remaining DNS cache propagation); group chat (`wxbot-wechat`) may be offline for an extra 5 to 10 minutes during volume transfer or QR re-login.

1. Prepare the new host completely (install, `.env`, nginx or tunnel, timers) with a copy of yesterday's backup, and test locally on the new host: `python -m wxbot ask "FIT2102学什么"`, `curl -s 127.0.0.1:8102/health`, and the mamo sync (`systemctl start wechat-bot-mamo.service`; verify `data/hub-i18n/` is populated).
2. On the old host: `systemctl stop wechat-bot` (two instances must not poll iLink with the same cursor), run `python -m wxbot backup`, and copy the new backup file, `account.json`, and `.env` to the new host.
3. Restore the backup on the new host (§8) and `systemctl start wechat-bot`. Confirm `python -m wxbot status` shows a valid login and a fresh poll within one minute, and `journalctl -u wechat-bot` has no `session expired` error (if it does, scan again per §4).
4. Switch DNS (the A record or the Cloudflare Tunnel route) for `wxbot.secureview.tech`. The 公众号 backend keeps the same URL and token, so send a test message and confirm the reply comes from the new host.
5. Move or re-login `wxbot-wechat` (§5b), then check `docker logs` and a group `@` test.
6. Update off-site backup pulls (§8) to point at the new host, and watch `/health` and alerts for 24 to 48 hours before decommissioning the old host.

**Rollback procedure.** Keep the old host intact (with `wechat-bot` stopped, not deleted) for at least 24 to 48 hours after cutover. If the new host fails health checks, hits OOM, or breaks callbacks:

1. On the new host: `systemctl stop wechat-bot` (and stop `wxbot-wechat` if it was moved) so only one host polls iLink.
2. Point the `wxbot.secureview.tech` DNS A record or Cloudflare Tunnel route back to the old host.
3. On the old host: `systemctl start wechat-bot` (and `docker start wxbot-wechat` if needed), then verify `python -m wxbot status`, `https://wxbot.secureview.tech/health`, and one test 公众号 reply.
4. If new Q&A entries were taught on the new host before rollback, export them with `python -m wxbot export-qa` and merge them back on the old host with `python -m wxbot import-qa`.

## 10. Chunk index for the RAG mode (optional)

The index is what the optional RAG mode will read: taught Q&A, 马莫百科 articles, and Monash Hub's Chinese guide pages
and FAQ, cut into passages of up to 500 characters (`chunk` table in `kb.sqlite`). Without these steps the bot
behaves exactly as before.

1. Add `WXBOT_RAG=0` to `/opt/wechat-bot/.env`. Any `WXBOT_RAG` line makes `deploy/install.sh` install
   `requirements-rag.txt` (onnxruntime, tokenizers and numpy, CPU only, no PyTorch), so deploy once more with `./deploy/push.sh`.
2. Build it once (the first run downloads the vector model, about 90 MB, into `data/models/`, and fetches every Chinese
   guide page from the Hub; a few minutes):
   ```bash
   sh /opt/wechat-bot/deploy/cli.sh index
   ```
3. Check what a question finds: `... -m wxbot search "学生签证怎么续签"` prints the top 5 with the word score (`lex`),
   the cosine (`cos`) and the fused score.

After the first build it stays current on its own: `mamo-sync` (every 6 hours) and `import-qa` update it, and only
changed passages are embedded again. Hub pages are fetched again only when their `last_changed` moved;
`index --full` fetches them all. Q&A taught from WeChat (`教`, `改`) are picked up by the next sync. Without onnxruntime,
or with `WXBOT_EMBED_MODEL=off`, the index works on word overlap alone. Hub pages with no Chinese, and English lines
inside a page, are left out, for the same reason the bot never pastes English Handbook prose.

**A better vector model.** `WXBOT_EMBED_MODEL=BAAI/bge-m3` (570 MB, about 1 GB of memory) put the right page in the
5 passages for 77% of the 1081 answerable eval questions, against 71% with bge-small, at 0.13 s a question. Every
passage has to be embedded again (about 40 minutes on the VPS for 11 000 passages). While that runs, passages already
done with the new model are found by words only for a bot still on the old one, so do it at night: run
`WXBOT_EMBED_MODEL=BAAI/bge-m3 ... -m wxbot index`, then put the same line in `.env` and restart the bot.
Every other command that searches (`ask`, `coverage`, `eval`) needs that line too, so run it with `.env` loaded: on the
default bge-small it finds the bge-m3 passages by words only (67% of the right pages instead of 79% in one eval run),
and the log says `search: only N of M passages have … vectors`.
The VPS runs bge-m3 since 2026-12-06: on all 1208 eval questions, answered and judged by one local model, it took the
right answers from 57% to 61%. `WXBOT_RERANK_MODEL=Xenova/bge-reranker-base:onnx/model_quantized.onnx` adds a second look at the first 10 passages
(79% with bge-m3) for about 0.7 s more a question; the search starts before the rules, so most of that is hidden
while they wait for the Hub. In the same eval it took right answers only from 61% to 63%, not a significant step, so
it is off. With the pick by number prompt it was significant (63.1% to 66.0%, 77 against 46, chi2 7.3).

**A reranker on another machine.** `WXBOT_RERANK_URL` points at any service that takes
`{query, documents, top_n, model}` and answers `results` of `{index, relevance_score}`, for example a GPU box's
`http://127.0.0.1:11436/v1/rerank` through a loopback tunnel, with `WXBOT_RERANK_URL_MODEL` (default
`BAAI/bge-reranker-v2-m3`). It is asked first, over a URL-diversified pool of `WXBOT_RERANK_REMOTE_POOL` (50)
candidates drawn from `WXBOT_RAG_CANDIDATES` (80) lexical and vector hits. When the remote reranker returns
calibrated `[0, 1]` sigmoid scores, `WXBOT_RERANK_MIN` (0.02) drops off-topic queries before calling the LLM and
`WXBOT_RERANK_CHUNK_MIN` (0.002) strips tail noise before passing `WXBOT_RAG_LIMIT` (6) chunks to the prompt.
When it fails (a reboot, a 500 because the GPU is full) or takes longer than `WXBOT_RERANK_TIMEOUT` (1.5 s), the
local `WXBOT_RERANK_MODEL` reranks its smaller `WXBOT_RERANK_POOL` (10) budget if set, else the search keeps its own
order, and the log says `reranker … failed (…), skipped for 60 s`; the remote one is asked again after that. Keep the
local model set as well if the 0.7 s of CPU and 300 MB are fine, so a GPU box that goes away costs speed, not answers.
Check it with `... -m wxbot search "学生签证怎么续签"`: the lines show an `rr` score when a reranker answered.

The model needs about 300 MB of memory while it runs. To remove everything: delete `data/models/`, take `WXBOT_RAG`
out of `.env`, and run `DELETE FROM chunk` in Python (the `sqlite3` CLI is not installed).

**Trying and turning on the RAG answer.** Put the model settings in `.env` (`WXBOT_LLM_KEY`, and `WXBOT_LLM_BASE`,
`WXBOT_LLM_MODEL`, `WXBOT_LLM_EXTRA` for anything but Zhipu's glm-4-flash; see `.env.example`). The `wxbot` user cannot
read `.env` (root, 600), so a command that needs the key runs through systemd, which reads the file for it:

```bash
systemd-run --quiet --pipe --wait --uid=wxbot --gid=wxbot -p WorkingDirectory=/opt/wechat-bot \
  -p EnvironmentFile=/opt/wechat-bot/.env -E WXBOT_HOME=/opt/wechat-bot \
  /opt/wechat-bot/venv/bin/python -m wxbot ask --rag "学生签证怎么续签"
```

`ask --rag` tries the RAG answer while `WXBOT_RAG` is still `0`, and prints the route (`rag`) with the chunk ids, the
tokens and the time. Once the evaluation ([docs/EVAL.md](EVAL.md)) looks right, set `WXBOT_RAG=1` and
`systemctl restart wechat-bot`; the log says `rag: on, model …`. The `log` table then has `route='rag'` rows, and a
rules answer that the RAG answer could not improve says why in `detail` (`| rag … timeout`, `uncited` (no quote
lines), `unsure`, `unsupported` (no quote found in its passage), `fragment` (quotes found, but none
reads right without what is around it), `error`, `no chunks`; `ok cut N` means N quotes were
left out, and the log has them with the reason). If it times out often or answers badly, set `WXBOT_RAG=0` and restart: the rules are not touched.

**Evaluating.** `eval` runs `eval/questions.jsonl` through the rules (`--mode rule`) or the rules plus the RAG answer
(`--mode rag`, any `--model`; the cache is off so every question calls the model; `--gap 15` waits after each call,
so that a free tier's tokens-per-minute limit does not turn the run into 429 errors), with the same 4 s budget as the
公众号. `--judge` marks each answer 0/1 against its expected points with a fixed judge (`WXBOT_JUDGE_MODEL`, default
glm-4-flash, and `WXBOT_JUDGE_BASE` / `WXBOT_JUDGE_KEY`, defaulting to the `WXBOT_LLM_*` ones; for a reasoning model
such as Groq's `openai/gpt-oss-120b` also set `WXBOT_JUDGE_MAX_TOKENS=200` and `WXBOT_JUDGE_EXTRA={"reasoning_effort": "low"}`), so runs with different
models are comparable. Every run is kept in `data/eval/results.json` under its `--name`, and the report with all runs is
written to `data/eval/EVAL.md` (the `wxbot` user cannot write `docs/`). Run it through `systemd-run` as above, e.g.
`... -m wxbot eval --mode rag --judge`, then copy the report into the repository from the laptop:
`scp mcs21-vps:/opt/wechat-bot/data/eval/EVAL.md docs/EVAL.md`. To try another provider for one run, put its three
`WXBOT_LLM_*` lines in a root-only file (say `/root/groq.env`, mode 600) and add `-p EnvironmentFile=/root/groq.env`
after the first one: the later file wins, `.env` stays as it is, and the key is not on the command line.
Human labels go in `eval/labels.jsonl` (`{"id": "q01", "run": "rag glm-4-flash", "correct": 1}` per line); the report
then shows how often the judge agrees.
Two more flags. `--baseline` answers with nothing but the link of the top retrieved chunk (no rules, no model): run it
once with `--name "baseline top1"` so the report shows how much the bot adds over plain retrieval. `--variants` also
asks every answerable question reworded (synonyms such as 签证 / sp / 准证, the English word, an unrelated remark in
front; `wxbot/metamorphic.py`) and fills the column for rewordings that still get the expected link. It costs one
call per rewording, so use it with `--mode rule`, or with `--gap` on a free tier. Rates over few questions (the 7 with
no answer, the judged ones) show a 95% interval; two runs whose intervals overlap are not told apart by this set.
The web search and AI life layers are left out of an eval unless `--web` is given, so a run stays comparable with the
older ones and does not use up the Tavily quota; with `--web` nothing they find is saved into the knowledge base.

**A bigger question set.** 50 questions give an interval about 25 points wide, too wide to tell two models apart.
`eval-generate` writes about 1000 more from what the bot answers from: the taught pairs that have a link, the
articles, the Hub's FAQ and a fixed sample of 400 Hub pages (270 Malaysian, 130 global), two questions each, plus
about 120 that should be forwarded. The model (`openai/gpt-oss-120b`) must copy each reference point word for
word from the document; points that are not in it are dropped, and so are questions that copy the title or a
taught phrasing, and near duplicates. The file `data/eval/questions-big.jsonl` has the 50 hand-written questions
first, then the generated ones (`g0001`…, each with `from` saying which document). It is resumable: run it again
and it goes on. Then pass `--questions data/eval/questions-big.jsonl` to `eval`.

**Long runs on the free tier.** Each finished question is written to `data/eval/progress/<name>.jsonl` at once,
so a stopped run of the same name goes on from there (`--fresh` starts over). A 429 is not counted as an
answer: the question is asked again after the wait the provider names. Groq gives each model 1000 requests a day
and 8000 tokens a minute; eval keeps 300 requests (`WXBOT_EVAL_RESERVE`) and 4000 tokens a minute
(`WXBOT_EVAL_TOKEN_RESERVE`) of the live bot's own model free for students, and waits when it gets there. How many
questions a model run gets a day depends mostly on the daily token cap below. Start such a run in the background with a unit name instead
of `--pipe --wait`, e.g. `systemd-run --unit=wxbot-eval-qwen ...`, and follow it with
`journalctl -u wxbot-eval-qwen -f`.

Groq also caps **tokens a day** at 200000 per model, and says nothing about it in the headers until the cap is
reached. Every call eval makes is added to `data/eval/tokens.jsonl`; eval takes at most 120000 a day of the live
bot's model (`WXBOT_EVAL_LIVE_DAILY_TOKENS`; the bot used about 10000 on an ordinary day and 57740 on orientation
day) and 190000 of any other (`WXBOT_EVAL_DAILY_TOKENS`). A RAG answer costs about 1500 tokens, so a model run
gets about 80 questions a day. Use `--sample N` for model runs: a fixed random N of the questions, the same for
every run, and a bigger N keeps all of a smaller one, so a run can be made bigger later and only asks the new
questions. The rules and the baseline use no model and can take the whole set.

The question text goes to the model's provider (no user id). Answers are cached in `rag_cache` by a hash of the question
for `WXBOT_RAG_CACHE_DAYS` (7); a call that ran past the reply still finishes in the background and fills the cache.
When none of a reply's quotes could be sent, the reasons go back to the model once in the background (`WXBOT_RAG_RETRY=1`, or immediately inside the remaining reply budget when `WXBOT_RAG_SYNC_RETRY=1` and at least `WXBOT_RAG_SYNC_RETRY_MIN_S` (1.5 s) remain); the log says `rag: retry for … found quotes` or `still has nothing to send`, and a cached answer from a retry has `retry after …` in its detail.

**Picking sentences by number.** With `WXBOT_RAG_PICK=ids` each passage is shown as numbered sentences (`[2.3] …`)
and the model answers with numbers only; the code copies those sentences and runs the same checks as for quotes.
A number that names no sentence counts as a quote not found. On the 1208 eval questions with gemma4:26b answering
and judging (2026-12-06, the judge of `wxbot/evaluate.py`), the right answers on the 1081 answerable ones went from
67.1% to 69.0% (59 wrong to right, 38 the other way, McNemar chi2 4.1); quotes not found in their passage from 38 to
5, forwards to the owner from 146 to 108, p50 from 1.51 s to 1.22 s, for about 20% more prompt tokens (2185 against
1800 a question). Turn it on with `WXBOT_RAG_PICK=ids` in `.env` and a restart; the cache key includes the prompt, so
old answers are not reused. Try it on the live model with a small `eval --sample` first: the numbers above are from
one local model.

**Prompt character budget.** Set `WXBOT_RAG_PROMPT_BUDGET` (default `0`, off) to cap the prompt sent to the model when tuning local-model latency (issue #114). Before calling the model, `rag.pack_hits()` removes whitespace-identical duplicate passages (`duplicate`), reserves a 10% safety margin when a positive budget is configured, and drops trailing chunks atomically (`budget_exceeded`) while always keeping hit #1 and keeping `[n]` citation indices aligned across prompts and quotes. Any positive budget is part of the `rag_cache` key so tuned runs do not reuse unbudgeted entries; check `detail` in logs or `ask --rag` output for `omitted=...(duplicate/budget_exceeded)`.

Alert delivery accounting: normal cooldown starts after success. A failed delivery remains eligible for retry on the next matching event after 60 seconds; no new timer is installed. Raw log content is kept local. If the only admins belong to MP/PC channels, use the configured MonashGuide owner fallback instead of treating an empty ClawBot recipient list as success. This change is tested locally and is not a production deployment.

## 11. Studying how the bot does (`wxbot/study.py`)

Three commands that read what is stored and write a file for a person; none of them changes the knowledge base.
The files go under `data/study/` and `data/eval/` on the server. They hold students' question text (no user ids),
so copy them to the laptop to read and do not commit them.

```bash
# shorthand for the commands below
W='systemd-run --quiet --pipe --wait --uid=wxbot --gid=wxbot -p WorkingDirectory=/opt/wechat-bot -p EnvironmentFile=/opt/wechat-bot/.env -E WXBOT_HOME=/opt/wechat-bot /opt/wechat-bot/venv/bin/python -m wxbot'
```

**Hand labels for the judge.** `$W label-export "rag qwen/qwen3.8-27b"` writes that run as a spreadsheet; copy it
to the laptop (`scp mcs21-vps:/opt/wechat-bot/data/study/labels-*.csv .`), fill in the 人工打分 column with 1 or 0,
and import it in the repository with `python -m wxbot label-import labels-….csv`, which updates `eval/labels.jsonl`.
The next eval report shows the judge's agreement with you and Cohen's kappa. Kappa is what to quote: when almost
every answer is right, high agreement says little.

**What the bot failed on.** `$W misses-export --days 90` writes `data/study/misses.csv`: every question of the last
90 days that went to the owner, was held back, got only a "你问的是不是…" guess or an AI life answer, one row per
distinct question with how often it came, and a first guess at the cause. Correct the guesses in the 人工归类
column, then `python -m wxbot misses-summary misses.csv` prints symptom against cause.

**A test set from real questions.** The big set is written by a model from the bot's own sources, and its
unanswerable questions were looked at while the abstain rules were written, so it flatters the bot. `$W real-export`
samples 150 distinct questions people really sent (half the bot answered at the time, half it did not; a fixed seed
gives the same sheet again) into `data/eval/real-candidates.csv`. It leaves out the owner's admin chat and his own
WeChat (`WXBOT_OWNER_WXID`), commands, small talk, greetings, what the screen held, duplicates, phrasings taught
word for word and questions already in `eval/questions.jsonl`, and replaces phone numbers, emails and student ids
with `[号码]`. Today's screen (`triage.screen_miss`) is run over every candidate too, because before 2026-11-16 small
talk was logged as a plain miss; it prints how many it left out, by kind. The 当时的结果 column says what the bot
had then (rules only before 2026-10-24, RAG from then, the official site fallback from 2026-11-28): the eval runs
today's bot, so an early miss is still a useful question. `--n 0` writes every real question, oldest first; run it
before the 90 days of log run out. Copy it to the laptop, fill in 能答吗 (1, 0, or x for a row that is not a
question) and, for answerable rows, at least one reference link and the points, then
`python -m wxbot real-import real-candidates.csv` writes `data/eval/questions-real.jsonl` (rows left blank and x rows
are skipped, an answerable row with no link is reported). Score it with
`eval --mode rag --judge --questions data/eval/questions-real.jsonl`, and label the judge on that run with
`label-export` as above. Keep both files out of git: they are what real people typed.

**How the knowledge base changed.** `$W research-export` writes `data/research/<date>/`: `questions.jsonl` (the
research archive above), `qa.jsonl` (each pair's origin `owner` / `auto_web` / `auto_ai`, created and updated time, hits,
answer length), `revisions.jsonl`, `proposals.jsonl` (with `decided_at` and `decided_via`: `single`, `bulk` for
`采纳/驳回 全部`, or `auto` when the bot closed it) and `events.jsonl` (the digit the owner picked when asked, how long he
took, every `撤销`, and `handoff_closed` for each question that was sent to him: `status` `answered` / `ignored`, `waited_s`,
`asked_at`, `channel`, and `by`, which is `owner`, or `user_rule` when `不转` / `拉黑` closed it; it has no question text and no
user id, so it is not deleted with the 90 day log). Answer text is left out. Proposals closed before 2026-12-20 have no
decision time. In the `detail` of `questions.jsonl`, `top=` is the best rerank score (`raw`: a local model's logit, not
comparable with the remote probability), and `after rag` on a `human` row means the person asked for a human right after a
RAG answer to the same question.

**Two models side by side and controlled ablations.** Run `eval` under different names (or `--ablate lexical-only`, `no-rerank`, `no-rules`, `no-abstain-guard`, `pick-ids`), then `$W eval-diff "rag a" "rag b"` (includes exact two-sided McNemar p-values) or `$W eval-ablate "base" "ablation1" "ablation2"` for a summary table with selective accuracy, false-answer risk, and Australian-term leakage checks.

**Blind grading and cross-family judge audit.** Run `blind-export "run1" "run2" --out blind.csv --key blind.key.json` to strip run names, routes, and LLM judge scores before human review, then `blind-import blind.csv --key blind.key.json` to unblind into `eval/labels.jsonl`. Re-score any saved run with another judge model via `eval-judge <run> --judge-model ...`, and inspect `judge-audit <run>` for Fleiss' kappa, same-family warnings, Rogan-Gladen bias adjustment, and campus-leakage rate.
