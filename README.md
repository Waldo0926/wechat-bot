# wechat-bot: 马莫百科 Q&A bot

> This is the repository the bot is deployed from, with the latest features. [mumguide-wechat-bot](https://github.com/Waldo0926/mumguide-wechat-bot) is an earlier public copy and may be behind. Keep tokens, chats and deployment values out of issues.

[![tests](https://github.com/Waldo0926/wechat-bot/actions/workflows/test.yml/badge.svg)](https://github.com/Waldo0926/wechat-bot/actions/workflows/test.yml)
[![Uptime](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FWaldo0926%2Fuptime%2FHEAD%2Fapi%2Fmumguide-bot%2Fuptime.json)](https://waldo0926.github.io/uptime/history/mumguide-bot)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![aiohttp](https://img.shields.io/badge/aiohttp-3.9%2B-2C5BB4?logo=aiohttp&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL-003B57?logo=sqlite&logoColor=white)
![WeChat](https://img.shields.io/badge/WeChat-%E5%85%AC%E4%BC%97%E5%8F%B7%20%2B%20iLink-07C160?logo=wechat&logoColor=white)
![LLM: optional, quote-only](https://img.shields.io/badge/LLM-optional%2C%20quote--only-lightgrey)
[![Docs](https://img.shields.io/badge/docs-docs.sxwen.com-1e5eff)](https://docs.sxwen.com/wechat-bot/)

[中文](README.zh-CN.md) · English

A WeChat question-answering bot for the **马莫百科** (MUMGuide) official account, serving Monash University Malaysia students. A student messages the official account; the bot answers in Chinese from three sources by rules, **with no language model and no token cost**, and attaches the official link so the student can verify the English original. An optional RAG mode (off by default in code, on in production since 2026-10-24) lets a free chat model pick verbatim sentences checked word for word in code when the rules miss. Unanswered questions are forwarded to the owner, whose reply is delivered back and remembered.

> Independent student project. Not affiliated with Monash University. Answers about enrolment, graduation or visas must be confirmed against the university's official pages.

## Try it

1. In WeChat, follow the official account **马莫百科**.
2. Send a specific Chinese question (for example `FIT2102 的先修课是什么` or `怎么申请 special consideration`).
3. The reply arrives within seconds with an official source link and Monash Hub link.
4. If nothing matched, the bot forwards the question and delivers the owner's reply on your next message (unverified subscription accounts cannot push proactively).

Student guide: [docs.sxwen.com/wechat-bot](https://docs.sxwen.com/wechat-bot/).

## How it answers

Direct requests for an academic transcript return Monash Malaysia's application steps. Other questions match in order:

1. **Owner-taught Q&A** (`教 问题 | 答案`): fuzzy-matched, with extra phrasings (`也问`).
2. **[Monash Hub](https://monashhub.secureview.tech)** (`POST /api/v1/ask?locale=zh`): Handbook facts for unit codes, curated FAQs, official pages, and up to two solved student community posts marked as non-official experience.
3. **马莫百科 articles**: title, digest, and body match mapped to article terminology (Moodle → 学习平台, Allocate → 课表系统, 学费 → 缴费).

When all layers miss, `wxbot/triage.py` filters out small talk, noise, adverts, and graded-work requests (`未命中` lists held messages so false positives stay visible). Real questions wait `WXBOT_PENDING_QUIET_S` (90 s) to merge multi-message splits into one "待答 #N" note for the owner (`答 N <answer>` queues the reply and saves a single-message Q&A). Answers without a specific Hub page link the Hub homepage and `/mamo` without encoding Chinese queries into search URLs. `python -m wxbot coverage` checks `eval/common-questions.txt` to surface common gaps.

```text
Student ──► 马莫百科 公众号 ──► https://wxbot.secureview.tech/mp (nginx) ──► wxbot (aiohttp, 127.0.0.1:8102)
                                                                               │
                                           ┌──────────────┬───────────────┬────┴─────────────┐
                                           ▼              ▼               ▼                  ▼
                                   taught Q&A       Monash Hub API   马莫百科 articles   outbox / pending
                                   (SQLite)       (127.0.0.1:8100)     (SQLite)          (SQLite)
Owner ◄──► "WeChat ClawBot" chat (Tencent iLink long-poll, admin console + alerts) ◄─────────────┘
```

| Channel | Who uses it | Why |
|---|---|---|
| 公众号 message callback | everyone | public front door; unverified 订阅号 only allows passive replies (≤ 5 s, ≤ 2048 bytes, 1 reply per message) |
| iLink "ClawBot" (Tencent official bot API) | owner only | private to the scanned account; serves as admin console and alert channel |
| MonashGuide personal account via jwping/wxbot (`wxbot/pcwx.py`) | group chats, private chats | replies when @-ed in groups; unofficial small account (ban risk accepted); forwards 待答 notes with `WXBOT_OWNER_WXID` and serves as ClawBot alert backup |

Calendar questions can specify a year and teaching period. The bot distinguishes mid-semester breaks, public holidays and the end of the exam period.

## Why quote-only, and not a usual RAG bot

Most chat bots such as [CowAgent](https://github.com/zhayujie/CowAgent) let a model generate replies over retrieved context. Even with citations attached, an audit of four generative search engines ([Liu, Zhang and Liang, Findings of EMNLP 2023](https://aclanthology.org/2023.findings-emnlp.467/)) found only 51.5% of generated sentences fully supported. For visas, enrolment, or graduation, an invented step is worse than no answer.

| | A model writes the reply | This bot |
| --- | --- | --- |
| Source of reply | Model output with sources attached | Taught Q&A, Handbook field, article, or sentences copied verbatim from a passage |
| Unverified sentence | Can get through | Dropped by word-for-word verification |
| Nothing fits | Depends on prompt | Forwarded to a human |
| Cost per message | A model call | Rules cost nothing; optional model uses a free tier |

Measured results from [docs/EVAL.md](docs/EVAL.md) (1177 questions, 2026-12-15, `r10-abstain-opt`, local `gemma4:26b` answering, `bge-m3` retrieval):

| | Result |
| --- | --- |
| Right source in the top 5 passages | 80% (835/1047) |
| Correct answers (judged by `gemma4:26b`) | 83% (874/1047, 95% interval 81% to 86%) |
| Correct answers (earlier 1208-question `r7`, judged again by `deepseek-flash`) | 79% (854/1081) |
| Questions with no answer left unanswered (sent to human) | 87% (113/130, interval 80% to 92%) |
| Model calls where code stripped at least one quote | 18% (188/1027) |
| Model calls where no quote passed, sent to human | 2% (17/1027) |
| Replies over the 4 s WeChat budget | 4 of 1177 |

53 of the 1177 questions were written by hand (43 answerable, 10 unanswerable) and 1124 by `eval-generate` from the 2026-12-15 sources (1047 answerable, 130 unanswerable in total), raising abstention from 62% (`r9-20261215`) to 87%. Some things to keep in mind: in the full runs the same local model answers and judges; in the earlier 1208-question series, 60 stratified `r5` questions were also marked by four judges, with 86.7% to 94.9% agreement against `gemma4:26b` and `deepseek-flash`. The live model `qwen/qwen3.8-27b` has only been run on a fixed sample of 80 questions, see [docs/EVAL-models-80.md](docs/EVAL-models-80.md). The October 2026 comparison of rules only and rules plus RAG on 50 questions is kept in [docs/EVAL-50.md](docs/EVAL-50.md).

## Rules first, a model only as an option

Main path matching uses `jieba` words + CJK bigrams with IDF weighting (`wxbot/kb.py`). When `WXBOT_RAG=1` (production uses Groq's free `qwen/qwen3.8-27b`), rules still run first and unit/degree codes bypass RAG:

1. **Hybrid retrieval**: word overlap plus local `bge-small-zh` vectors (or remote GPU `bge-m3` / reranker when configured), fused with RRF.
2. **Verbatim quote selection**: a free OpenAI-compatible model (default `glm-4-flash`) picks up to 4 sentences as `[n] sentence` (or sentence IDs under `WXBOT_RAG_PICK=ids`), or says "这个我不确定".
3. **Deterministic verification**: `wxbot/rag.py` checks every quote word for word (ignoring spaces) against its passage, expands to full sentences, drops context-dependent fragments (list items, trailing colons, `；并且`), pairs lead-ins (`此流程`, `是的，`, `不，`) with their preceding question sentence, separates Australian rules at the bottom, and forwards to the owner if nothing survives.
4. **Strict 4 s WeChat budget**: 公众号 replies never block past the 4 s budget; slow background runs still cache for 7 days.

Benchmarking uses `eval/questions.jsonl` (50 curated questions) and `eval-generate` (1177 questions in the refreshed 2026-12-15 set); full runs and metrics live in [docs/EVAL.md](docs/EVAL.md) and [docs/OPERATIONS.md](docs/OPERATIONS.md) (§10, §11), including shuffled blind human grading (`blind-export` / `blind-import`), cross-family judge re-scoring and calibration (`eval-judge`, `judge-audit`), and paired single-factor ablations with exact McNemar p-values (`eval --ablate`, `eval-ablate`).

## Features

- **Handbook & campus rules**: uses Monash Hub's reviewed Chinese translations (unknown text keeps links to the English original), falls back to the latest available Handbook year when a unit drops out, supports explicit year queries (`FIT2102 2026`), and preserves Malaysia-first ordering.
- **Free study tools Q&A (`tools_docs`)**: indexes public Chinese guides from `monash-tools-docs` (`WXBOT_TOOLS_DOCS_DIR`, skipping private pages) alongside `qa/tools-topics.json` so students can ask about Study Kit, Attendance Helper, Ed Web, and Monash Hub.
- **Owner WeChat console**: teach (`教`), add phrasings (`也问`/`不问`), edit/delete/inspect (`改`/`删`/`看`), 20-version revision history & rollback (`历史`/`回滚`), plain-text auto-teaching (`wxbot/teach.py`), review reminders (`复查`), full proposal previews (`建议 P编号` via `propose-update`), weekly Monday `qa-diff` drift checks in `本周小结`, stale-miss digest (`未命中`), synonyms (`同义词`), multi-admin pairing (`管理员`), and restriction lists (`不转`/`拉黑`). Full command table: **[docs/REFERENCE.md#owner-commands](docs/REFERENCE.md#owner-commands)**.
- **Operations & privacy**: automated `未命中` digests, ClawBot/MonashGuide rate-limited alerts, `GET /health` (503 if admins unreachable), nightly KB backups, 90-day log retention (`WXBOT_LOG_DAYS`), and instant `删除我的数据` self-deletion.

## Constraints worth knowing

- Unverified personal 订阅号 accounts cannot push proactively ([#11](https://github.com/Waldo0926/wechat-bot/issues/11)); queued replies expire after `WXBOT_OUTBOX_DAYS` (30 days).
- ClawBot cannot join groups ([#15](https://github.com/Waldo0926/wechat-bot/issues/15)); group chats rely on MonashGuide (unofficial personal account).
- iLink login sessions expire periodically; re-scan via `python -m wxbot login` ([docs/OPERATIONS.md](docs/OPERATIONS.md)).

## Quick start (development)

Requires Python 3.12:

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q                          # offline suite, no network needed
WXBOT_HOME=.scratch WXBOT_HUB_API=https://monashhub.secureview.tech/api/v1 \
  .venv/bin/python -m wxbot ask "FIT2102学什么"
```

Key environment variables: `WXBOT_HOME`, `WXBOT_HUB_API`, `WXBOT_MP_TOKEN` (`8102`), `WXBOT_RAG` (`0`), `WXBOT_LLM_BASE` / `WXBOT_LLM_KEY`. See **[docs/REFERENCE.md](docs/REFERENCE.md)** ([CLI subcommands](docs/REFERENCE.md#cli-subcommands), [full environment variable table](docs/REFERENCE.md#configuration-environment-variables)) and [.env.example](.env.example).

## Project layout

```text
wxbot/
  bot.py        runtime: QR login, iLink long-poll loop, wiring
  mp.py         公众号 message server (signature check, retries, welcome, outbox)
  brain.py      answering logic and owner commands (pure, no WeChat I/O)
  kb.py         SQLite store + matching index (Q&A, articles, pending, outbox, log)
  hub.py        Monash Hub client and message formatting
  hub_i18n.py   reads Monash Hub TypeScript Chinese UI strings and glossary
  ilink.py      Tencent iLink Bot API client
  pcwx.py       MonashGuide personal account (group chats) via jwping/wxbot
  mamo.py       马莫百科 article fetching and sync
  chunks.py     chunk index for optional RAG mode
  embed.py      local sentence vectors (onnxruntime, optional)
  retrieve.py   hybrid search over chunks (word overlap + vectors, RRF)
  llm.py        OpenAI-compatible chat client (plain aiohttp)
  rag.py        RAG prompt, citation verification, cache, timeout
  teach.py      plain-message owner teaching parser
  triage.py     pre-forward screening for misses
  coverage.py   `coverage`: common-question coverage report
  evaluate.py   `eval`: compares rule vs RAG runs on eval/questions.jsonl
  alerts.py     logging handler pushing alerts to ClawBot (MonashGuide backup)
  tasks.py      spawn(): keeps background tasks referenced until done
eval/           evaluation questions and optional labels
deploy/         systemd units, nginx config, install and push scripts
qa/             Curated Q&A JSON files (mamo-topics, parents-topics, tools-topics) for `import-qa`
tests/          offline pytest suites (fake Hub, iLink, and 公众号 requests)
docs/           ARCHITECTURE.md, EVAL.md, OPERATIONS(.zh-CN).md, REFERENCE(.zh-CN).md
```

## Deployment

Runs on the VPS under `/opt/wechat-bot` as user `wxbot`; deploy from `origin/main` via `./deploy/push.sh` (and GitHub Actions auto-deploy). Full runbook: [docs/OPERATIONS.md](docs/OPERATIONS.md) ([中文](docs/OPERATIONS.zh-CN.md)).

## Project status

See [CHANGELOG.md](CHANGELOG.md), [TODO.md](TODO.md), [open issues](https://github.com/Waldo0926/wechat-bot/issues), and [AGENTS.md](AGENTS.md).

The standalone quote-verification core lives in [quotegate](https://github.com/Waldo0926/quotegate), and `wechat-bot` now depends on `quotegate>=0.2.0` from PyPI (`wxbot/rag.py` delegates quote parsing and sentence expansion to `quotegate.parse()` and `quotegate.sentence()`). Alert cooldowns begin only after successful delivery, with a 60 s backoff on failed sends and fixed summary payloads.

## License

Copyright (c) 2026 Waldo (github.com/Waldo0926). All rights reserved. Public for portfolio review and code inspection only; see [LICENSE](LICENSE).
