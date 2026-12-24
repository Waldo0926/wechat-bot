# AGENTS.md: read this before changing anything

For AI coding agents and for human maintainers taking over. The previous maintainer worked in a tool session whose
notes do not carry over, so what a newcomer needs is written here. Start with [README.md](README.md) (what it is),
[docs/OPERATIONS.md](docs/OPERATIONS.md) (how it runs), [TODO.md](TODO.md) and the open issues (what is left).

## Working agreements with the owner

- **The owner (GitHub `Waldo0926`, "Waldo") reads Chinese. Reply to them in Simplified Chinese**, including when relaying
  English tool output. Code, commit messages, issues and docs here are English (Chinese where users see it).
- **No AI attribution** in commit messages or PR descriptions: no `Co-Authored-By: Claude`, no "Generated with" lines.
- **Do not watch logs or run long monitors in the chat** to report routine traffic; it burns the owner's quota. Verify
  once after a deploy, and rely on `wxbot/alerts.py`, which pushes real problems to the owner's WeChat.
- Check CI/test results before merging; "the watch finished" does not mean "passed".
- Never commit secrets: `WXBOT_MP_TOKEN`, `data/account.json` (iLink bot token), AppSecret, user openids. `.env` and
  `data/` are git-ignored. The repository is public, so issues and pull requests are public too.
- Anything outward-facing (changing what the public 公众号 says, sending messages as the owner, rotating the token,
  re-scanning the QR) is the owner's call; propose it, do not do it unprompted.

## The constraint that shapes the code: rules first, a language model only as an option

The main answering path has **no language model** and spends no tokens, matching the sister project Monash Hub
(`github.com/Waldo0926/monash-hub`, see its `AGENTS.md`). Matching is `jieba` words + CJK bigrams with IDF overlap
(`wxbot/kb.py`); improve it with phrasings, synonyms, thresholds and better routing (issues #7, #8).

On 2026-10-24 the owner decided to add an **optional RAG answer** (`wxbot/rag.py`, off unless `WXBOT_RAG=1`). It is
asked only when the rules found nothing or only a weak match, never for a unit or degree code, and the model never
writes the answer: it quotes up to 3 sentences from the chunks it was given (`wxbot/chunks.py`, `retrieve.py`), and only
quotes the code finds word for word in the passage they name are sent. The owner's rule (2026-10-24): better "不知道"
than a wrong procedure; free models answering in their own words added steps and changed facts, and a second model
checking them missed some, so do not go back to letting the model write. When the model says the passages do
not answer the question, or none of its quotes is found, the weak rule answer is withheld too and the question goes to the owner (owner's choice: a
"你问的是不是…" guess about something else is worse than "已转给作者"). A timeout or an error still falls back to the rules. Keep it that way: free models only (Zhipu glm-4-flash, Groq's free tier), no paid service, tests never call a
real model or download one, and the rules stay the fallback when the model is slow or down.

## Architecture in one screen

One process (`python -m wxbot run`, `wxbot/bot.py:run`) hosts:

- `mp.MPServer` (aiohttp, `127.0.0.1:8102`, `/mp` only): the 公众号 callback. User ids are `mp:<openid>`.
- `bot.Bot`: the iLink long-poll loop for the owner's ClawBot chat (admin console + alert sink). User ids are iLink ids
  (`…@im.wechat`). Admins = whoever scanned the QR + the `admins` row in `kv` (added with `管理员 配对`).
- Shared `brain.Brain` (`handle(user, text, quoted="")` → list of `Out(to, text)`), `kb.KB` (SQLite), `hub` (Monash Hub client).

`Brain.answer` order: taught Q&A (≥ 0.6 direct; 0.42–0.6 "你问的是不是…") → Monash Hub (strong answers return at once) →
articles → medium/weak hub answers → (RAG, when on and the rules were not sure; its "不确定" turns a weak answer into a
miss) → miss (creates a `pending` row, tells
the asker, notifies admins). Holiday questions, and questions that ask only for a date ("假期", "什么时候开学", "退课截止";
`hub.only_asks_date`), get the Hub's `/key-dates` before the taught Q&A. A unit-code question ignores a taught Q&A that does not mention that unit.

Some topics are always the owner's (`brain.FORWARD_TOPICS`: GWP, MPU3999, Level 1 / Level 3 unit limits): only an
answer he taught is given, nothing from the Hub, the RAG answer or the web, and the miss screen never holds them.

Not every miss is forwarded (owner, 2026-11-16: pointless notes spoil his mood and he stops wanting to answer).
`wxbot/triage.py` runs twice in `Brain.handle`: `screen_early` before the knowledge base (noise, swearing, small talk,
adverts, chasing, graded work) and `screen_miss` after a miss (too vague, general chatbot requests, remarks that ask
nothing). Held messages are logged as route `screened` with the kind in `detail`, and `未命中` lists them. When in
doubt it forwards; add a case to `tests/test_triage.py` (`REAL` or `HELD`) whenever the rules change.
The owner does not have to use commands (his words, 2026-11-17: the fixed formats are a chore, so he often does not
reply). `wxbot/teach.py` reads a plain message from him as knowledge (`问题？答案`, first line + rest, `标题：内容`, or a
statement), `Brain._owner_note` stores it, asks one digit when a pair about the same thing exists, and treats a line that
repeats a waiting question as its answer. Anything that would send text to an asker on a guess asks him first. A question
from him is still just answered. `忽略` takes any number of ids, ranges or `全部`.

Matching: a phrasing taught word for word wins a tie (`KB.match_qa`), and a near-identical phrasing that differs only by a
没有 / 不用 is offered as a guess, never given as the answer (`kb.denies`, `brain.OPPOSITE_FROM`). Words that say who asks
or where (a campus, 国际生/本地生, 新生, 学长; `kb._CONTEXT`) are taken out of both sides before matching, since 马来西亚
alone outweighed the topic; `tests/test_context_words.py` holds the cases.

`eval/common-questions.txt` is the list of what students and parents ask; `python -m wxbot coverage` reports which of
them the bot answers, and `tests/test_coverage.py` fails if the screen would hold any of them back.

## Things that will bite you (each cost real time)

**公众号 (订阅号) limits**
- One reply per incoming message, in the HTTP response, within 5 s (we budget 4 s: `mp.REPLY_BUDGET_S`), ≤ 2048 bytes
  (`mp.MAX_REPLY_BYTES`; Chinese is 3 bytes/char). WeChat retries the same `MsgId` up to 3 times → `MPServer._once` makes
  all retries share one answer. Never answer slowly and "push later": personal unverified accounts cannot push.
- The owner's answer to a forwarded question goes to `outbox` and is prepended to the asker's next reply.
- Enabling the server URL disables the backend's auto-replies, so the welcome text is ours (`kv.mp_welcome`, command `关注语`).
  A new follower's first message gets welcome + answer in one message (`mp.welcome_then`, which compacts the welcome when the
  answer is long; the answer is never the part that is cut).
- `LOCATION` and other events arrive and are deliberately ignored (empty reply, `success`).

**iLink (ClawBot)**
- It is the private channel of the account that scanned the QR code. Others cannot find it; it cannot join groups. That is why
  the public door is the 公众号.
- Group chats go through a different, unofficial channel: the MonashGuide account in jwping/wxbot (`wxbot/pcwx.py`,
  docs/OPERATIONS.md §5b). The owner chose it on 2026-10-02 knowing the ban risk; it must stay a separate small account,
  and group messages that do not @ it must never be stored.
- Accounts outside mainland China are served by `ilinkai.wechat.com`; its CDN returns **HTTP 524 after ~15 s**; that is an
  empty long poll (`ilink.EMPTY_POLL_STATUSES`), not an error. The update cursor (`kv.sync_buf`) only advances on success.
- `ret/errcode -14` (or `-2` + "unknown error") = session expired → the owner must re-scan (`python -m wxbot login`). Alerts
  cannot be delivered then (they go through iLink): issue #3.
- Protocol reference: Hermes Agent's `gateway/platforms/weixin.py` (on the home server j1900, `/root/.hermes/hermes-agent`).

**Monash Hub integration (`wxbot/hub.py`, `hub_i18n.py`)**
- Language is the query parameter **`?locale=zh`**; the API ignores `Accept-Language`.
- `/ask` answers a bare unit code ("FIT2102学什么") with only a `link` block (`handbook_overview`, by design in the Hub).
  We fetch `/units/{code}?locale=zh` and lay out summary → outcomes → assessment → offerings → prerequisites
  (`format_overview`, budget `OVERVIEW_BUDGET` = 1500 bytes, shrinking profiles).
- `/ask` has **no year fallback** (the unit pages do): with the default year 2027, FIT2004/FIT1008/FIT1058 are `unit_not_found`.
  `hub.ask` retries with `GET /units/{code}` → `academic_year` and tells the user (`year_notice`). Pass `year` explicitly only
  with a year the Hub says it has (explicit years are strict 404s).
- Chinese for Handbook vocabulary comes from the website's TypeScript: `frontend/i18n/index.ts` (`const zh/en: Messages`) and
  `frontend/i18n/handbook-terms.ts`, parsed by `hub_i18n.py` and copied to `data/hub-i18n/` by the sync job. The lookup rule is
  the website's: **unknown value → stays English, never guessed.** Do not machine-translate Handbook prose here; the Hub's
  translation policy allows it only under conditions the bot cannot meet. If Chinese is missing, point to the Handbook link.
- Always end an answer with the official link and the Monash Hub page; the owner's requirement is that students can
  verify the English original, and the bot exists to bring students to Monash Hub. Every reply that answers something has a
  Hub link: the unit, degree or guide page when there is one, otherwise the Hub homepage (`Brain._with_hub`). Do not put the question into a search URL: Chinese
  becomes a long percent-encoded string in WeChat.
  Any official link in a reply gets the same page on the Hub under it (`hub.with_guides`, from `hub.guides`, which reads
  `/guides` in the background every 6 hours).
  FAQ answers link the guide page they come from (`page_slug`, which needs Monash Hub after 2026-10-04).
- A unit code glued to Chinese ("FIT2004有…") was a Hub bug (`\b`), fixed there; don't re-add a workaround.

**Operations**
- Merging to `main` deploys (`.github/workflows/deploy.yml` → `deploy/receive.sh` on the VPS, rollback if the bot does
  not come up). By hand, only `deploy/push.sh`, which refuses a checkout that is not `origin/main`. A hand-written
  `rsync --delete` once wiped the server venv, and a stale laptop copy once undid ten merged pull requests.
- `/opt/monash-hub` is not readable by the `wxbot` user, hence `wechat-bot-mamo.service` copies files with `ExecStartPre=+`.
- The `sqlite3` CLI is not installed on the VPS; use Python.
- The VPS expires around February 2027 (issue #2). `kb.sqlite` is backed up nightly to `data/backups/` and pulled off-site daily (#1 closed).

## Testing

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

No network is needed: `tests/test_hub.py` runs a fake Monash Hub on `aiohttp.test_utils`; `tests/test_mp.py` posts signed
公众号 XML to the real `MPServer` app; `tests/test_brain.py` drives `Brain.handle` with a stubbed hub; `tests/test_ilink.py`
runs the iLink client against a fake iLink server; `tests/test_login.py` runs the QR login against a fake iLink server.
Add a test with every behaviour change (the existing ones show the style).
CI (`.github/workflows/test.yml`) runs `ruff check --select E9,F`, `python mypy_ratchet.py` (no new mypy errors), `pytest`, and `pip-audit` on every PR.

## Project-status synchronization

- Treat GitHub Issues (`priority:P0`–`P3`, `area:*`) as the executable backlog. `TODO.md` is the prioritized summary and
  must link to Issues rather than drifting into an independent list.
- When a PR changes user-visible behaviour, routing rules, ops scripts, or backlog status, update `CHANGELOG.md` (bilingual),
  `README.md`/`README.zh-CN.md`, `docs/OPERATIONS*.md`, `docs/ARCHITECTURE.md`, and `TODO.md` in the same PR (or note `N/A`).
- Use `.github/pull_request_template.md` for the verification checklist. Report skipped checks explicitly; never claim a
  skipped eval or test suite passed.
- A runtime change is not done on merge alone: confirm `deploy.yml` / `receive.sh` deploys the merged SHA, check `/health`
  and the affected reply route, and link evidence before closing its Issue.
- Keep private host IPs, internal paths, port mappings, tokens, and unrelated infrastructure details out of the public repo.

## Conventions

- Python 3.12, type hints, small modules, comments explain *why* (WeChat/Hub quirks), not what.
- User-visible strings are Chinese; keep replies short, and mind the byte budget.
- Keep `README.md`/`README.zh-CN.md`, `docs/OPERATIONS*.md` and `CHANGELOG.md` (bilingual entries) up to date with the change;
  tick `TODO.md` when an issue closes.
