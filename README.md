# wechat-bot: 马莫百科 Q&A bot

> This is the repository the bot is deployed from, with the latest features. [mumguide-wechat-bot](https://github.com/Waldo0926/mumguide-wechat-bot) is an earlier public copy and may be behind. Keep tokens, chats and deployment values out of issues.


[![tests](https://github.com/Waldo0926/wechat-bot/actions/workflows/test.yml/badge.svg)](https://github.com/Waldo0926/wechat-bot/actions/workflows/test.yml)
[![Uptime](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FWaldo0926%2Fuptime%2FHEAD%2Fapi%2Fmumguide-bot%2Fuptime.json)](https://waldo0926.github.io/uptime/history/mumguide-bot)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![aiohttp](https://img.shields.io/badge/aiohttp-3.9%2B-2C5BB4?logo=aiohttp&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL-003B57?logo=sqlite&logoColor=white)
![WeChat](https://img.shields.io/badge/WeChat-%E5%85%AC%E4%BC%97%E5%8F%B7%20%2B%20iLink-07C160?logo=wechat&logoColor=white)
![LLM: optional, quote-only](https://img.shields.io/badge/LLM-optional%2C%20quote--only-lightgrey)
[![Docs](https://img.shields.io/badge/docs-docs.secureview.tech-1e5eff)](https://docs.secureview.tech/wechat-bot/)

[中文](README.zh-CN.md) · English

A WeChat question-answering bot for the **马莫百科** (MUMGuide) official account, which serves students of
Monash University Malaysia. A student follows the account and asks a question; the bot answers in Chinese
from three sources by rules, **with no language model and no token cost**, and always attaches the official link so
the student can check the English original. An optional RAG mode (off by default in the code, on in production since 2026-10-24) lets a free chat model pick sentences
from the same sources, checked word for word in code, when the rules find nothing. Anything it cannot answer is forwarded to the owner, whose reply
is sent back and remembered.

> Independent student project. Not affiliated with Monash University. Answers about enrolment, graduation or
> visas must be confirmed against the university's official pages.

## Try it

1. In WeChat, search for the official account **马莫百科** and follow it.
2. Send a question in Chinese as a normal message, for example `FIT2004 的先修课是什么` or `怎么申请 special consideration`. Short, specific questions work best, and a unit code helps.
3. The reply comes back within a few seconds with the official link, so you can check the English original.
4. If nothing matched, the bot says the question has been passed on. The owner's answer reaches you the next time you message the account, because a subscription account cannot message you first.

Guide for students: [docs.secureview.tech/wechat-bot](https://docs.secureview.tech/wechat-bot/).

## How it answers

Direct requests for an academic transcript return Monash Malaysia's application instructions. For other
questions the bot tries, in order:

1. **Answers the owner taught it** (`教 问题 | 答案`): fuzzy-matched, with extra phrasings (`也问`).
2. **[Monash Hub](https://monashhub.secureview.tech)** (the sister project, `POST /api/v1/ask?locale=zh`):
   Handbook facts for a unit code (assessment, prerequisites, offerings, workload, and a summary with learning
   outcomes), curated official FAQs and official pages. Rendered with the website's own Chinese vocabulary.
   Related posts from the Hub's community go under the answer, labelled as student experience.
3. **马莫百科 articles**: title + digest + body of the account's posts, answered with the post link. Common words
   students type are mapped to the articles' own (Moodle → 学习平台, Allocate → 课表系统, 学费 → 缴费).

If nothing matches, the student is told the question has been forwarded; the owner gets a "待答 #N" note in
their own WeChat chat and replies `答 N <answer>`. The answer is sent to the asker (see *Constraints*) and stored
as a new Q&A, so the same question is answered automatically next time. The reply links the Monash Hub homepage (without the question in the URL) and the list of all
马莫百科 posts by topic on Monash Hub (`/mamo`). People often split one question into several short messages, so
the note waits until the asker has sent nothing new for `WXBOT_PENDING_QUIET_S` (90 s): every line the bot could not
answer goes in one note, with what else they asked then, and the asker is told "forwarded" once. A line added
later, while the question is still open, joins it and is sent as a supplement. An answer to several lines is not
stored as a Q&A.

```
Student ──► 马莫百科 公众号 ──► https://wxbot.secureview.tech/mp (nginx) ──► wxbot (aiohttp, 127.0.0.1:8102)
                                                                               │
                                           ┌──────────────┬───────────────┬────┴─────────────┐
                                           ▼              ▼               ▼                  ▼
                                   taught Q&A       Monash Hub API   马莫百科 articles   outbox / pending
                                   (SQLite)       (127.0.0.1:8100)     (SQLite)          (SQLite)
Owner ◄──► "WeChat ClawBot" chat (Tencent iLink long-poll, admin console + alerts) ◄─────────────┘
```

Two WeChat channels, because each can do only part of the job:

| Channel | Who uses it | Why |
|---|---|---|
| 公众号 (official account) message callback | everyone | public front door; an unverified personal 订阅号 can only reply passively (≤ 5 s, ≤ 2048 bytes, one reply per message) |
| iLink "ClawBot" (Tencent's official personal-bot API) | the owner only | private to the account that scanned the QR code; cannot be shared or join groups, so it is the admin console and the alert channel |
| MonashGuide personal account via jwping/wxbot (`wxbot/pcwx.py`) | group chats, private chats | answers when @-ed in a group; unofficial, so it is a separate small account (ban risk accepted by the owner). With `WXBOT_OWNER_WXID` set, 待答 notes go to the owner's WeChat through it, and alerts fall back to it when ClawBot is down |

**What is not forwarded.** Before a miss becomes a 待答 note, `wxbot/triage.py` checks that the message reads like
a question someone could answer. Small talk ("哈哈哈你好可爱"), noise ("asdfgh"), swearing, adverts, "有人吗", requests
to do graded work, general chatbot requests ("帮我翻译一下") and messages with nothing to act on ("怎么办") get a short
reply that says what the bot is for, and the owner hears nothing. Anything that names a unit, or mentions study or life
at Monash, still goes through. The owner sees what was held back at the end of `未命中`, so a real question caught by
mistake does not go unnoticed.

**Checking coverage.** `python -m wxbot coverage` asks the bot the questions in `eval/common-questions.txt`
(what students and parents send) and lists which it answers, which it only guesses at and which would be forwarded
to the owner. The forwarded ones are what is most worth teaching next. The list is plain text, one question per line;
add the new questions that keep coming in.

Answers without a specific Hub page also link the Hub homepage, including taught Q&A, articles, RAG sources and owner replies. Chinese questions are never appended as encoded search queries.

## Why quote-only, and not a usual RAG bot

Most chat bots on WeChat let a model write the reply. [CowAgent](https://github.com/zhayujie/CowAgent) (formerly chatgpt-on-wechat), the best-known open-source one, describes its pipeline as an agent that reasons over memory, knowledge and tools, after which "Models generate the response". Attaching sources to a generated reply does not stop a sentence that no source says: an audit of four generative search engines ([Liu, Zhang and Liang, Findings of EMNLP 2023](https://aclanthology.org/2023.findings-emnlp.467/)) found only 51.5% of generated sentences fully supported by their citations.

For students and parents asking about visas, enrolment or graduation, a confident extra step is worse than no answer. So this bot answers from rules first, and when it does call a model, the model may only point at sentences. Code checks each one against its passage before anything is sent.

| | A model writes the reply | This bot |
| --- | --- | --- |
| Where a reply comes from | Model output, with sources attached | A taught Q&A, a Handbook field, an article, or sentences copied from a passage |
| A sentence no source says | Can get through | Dropped by the word-for-word check |
| Nothing fits | Depends on the prompt | The question goes to a person |
| Cost per message | A model call | Rules cost nothing; the optional model runs on a free tier |

What the check does, from the latest runs in [docs/EVAL.md](docs/EVAL.md) (50 questions, 2026-10-25, `rule-r8` and `rag-qwen3.8-27b-r8`):

| | Rules only | Rules + quote-only model |
| --- | --- | --- |
| Questions with no answer in any source left unanswered (sent to a person) | 1 of 7 | 6 of 7 |
| Model calls where the code removed at least one quote | - | 8 of 29 |
| Model calls where no quote could be sent, so the question went to a person | - | 2 of 29 |
| Replies over the 4 s WeChat budget | 0 of 50 | 0 of 50 |

The correctness column in EVAL.md is marked by a judge model and does not catch an added step, so it is not quoted here.

## Rules first, a model only as an option

Monash Hub is deliberately generative-AI-free, and so is this bot's main path: matching is jieba words + CJK character
bigrams with IDF-weighted overlap (`wxbot/kb.py`), and every answer can be traced to a Q&A row, a Handbook
field, or an article link.

The **RAG mode** (`WXBOT_RAG=1`; off by default, on in production with Groq's free `qwen/qwen3.8-27b`) is asked only when those rules found nothing or only a weak match, and
never for a unit or degree code:

1. Hybrid search over the chunk index: word overlap plus local bge-small-zh vectors, fused with RRF, top 5 passages.
2. A free OpenAI-compatible model (default Zhipu `glm-4-flash`) gets the question and the numbered passages. It does not
   write an answer: it may only pick up to 4 sentences from them, word for word, as `[n] sentence`, or say "这个我不确定".
   With `WXBOT_RAG_PICK=ids` the passages are cut into numbered sentences (`[2.3] …`) and the model gives only the
   numbers; the code copies the sentences, so a quote can no longer be misspelt or made up.
3. The code checks that each quote is in the passage it names (spaces ignored) and drops the ones that are not. A
   quote is sent as the whole sentence it is in, and not at all when it cannot be read right alone: a list item under
   a condition ("如果你没有满足上述任何一项要求："), or a line ending in "；并且" or "：". One starting with "此流程",
   "是的，" or "不，" goes out together with the whole sentence before it ("我需要申请毕业吗？是的，你确实需要申请毕业。"),
   and not at all when that is a heading or a list item. When a taught Q&A answers, nothing else is mixed in; next to the Hub's
   FAQ only Malaysia pages are. What is about Australia (an Australian campus page, or a sentence with "在澳", CoE,
   OSHC and the like) goes last under its own heading, since the visa and insurance rules differ by country.
   The sentences are sent with their pages and links under them and a line saying they are excerpts. When the model
   says the passages do not answer the question, or none of its quotes can be sent, a weak rule match is not sent either:
   the question goes to the owner. The owner's rule (2026-10-24) is better "不知道" than a wrong procedure, and free
   models asked to answer in their own words added steps no passage has.
4. On the 公众号 a question the rules did answer waits only for what is left of the 4 s budget. On a timeout or an
   error (Groq's free tier answers 429 when several questions come at once), an article or the Hub's FAQ is still sent,
   but a weak Q&A match or a list of loosely related pages is not, since nothing checked it: the question goes to the
   owner. A call that ran late still finishes and is cached (7 days), so asking again is instant.

Turning it on sends the question text (no user id) to the model's provider. How well it does against the rules is
measured in [docs/EVAL.md](docs/EVAL.md): `python -m wxbot eval --mode rule|rag [--judge] [--variants] [--baseline]` runs the 50 questions in
`eval/questions.jsonl` and reports retrieval hit@5, replies with the right link, correctness marked by a fixed judge
model, unanswerable questions left alone, quotes not found in their passages, timeouts and P50/P95 time, one row per
run. The judge only compares a reply with the expected points, so it does not catch an added step; replies are also
read by hand against their passages. The current numbers are in [docs/EVAL.md](docs/EVAL.md).

50 questions are too few to tell two models apart, so `eval-generate` writes about 1000 more from the taught pairs,
articles and Hub pages (each reference point copied word for word from its source). A model run on the free tier
gets about 80 questions a day, so use `--sample N`; eval keeps part of the live bot's quota free while it runs.
`label-export`/`label-import` mark a run by hand, `misses-export` lists the questions that failed in real use, and
`eval-diff` compares two runs. Details and the `WXBOT_EVAL_*` / `WXBOT_JUDGE_*` settings are in
[docs/OPERATIONS.md](docs/OPERATIONS.md) §10 and §11.

## Features

- Chinese answers using Monash Hub's own translations; text with no reviewed Chinese is never pasted in English;
  the Handbook link is given instead, and machine translations are labelled as such.
- "FIT2102学什么" → summary, learning outcomes, assessment, offerings, prerequisites, links (≤ 1500 bytes).
- Falls back to the latest Handbook year that lists a unit when the default year dropped it (FIT2004 is not in 2027).
- "FIT2102 2026" (or 2026版, 今年, 明年) asks for that Handbook year; every unit answer says which other years exist
  and how to ask for one. `WXBOT_HUB_YEAR` pins the default year while students still sit this year's units.
- Solved community posts from Monash Hub are offered under an answer (at most two, marked as student experience,
  not official); when nothing official matches but posts do, they are the reply instead of a forward to the owner.
- First message from a new follower gets the **关注语** (welcome) followed by the answer, in one reply.
- Owner console in WeChat: teach, edit, answer, rank, inspect (see below).
- Matching is keyword-based, so the owner can see what it missed: `未命中` lists the week's unanswered and near-miss
  questions with the phrasing to add, a digest of them arrives every Monday morning, and `同义词` makes words students
  use interchangeably (签证 / visa / EMGS) count as one. `tests/test_qa_files.py` is the labelled set the thresholds are
  tuned against.
- Problems are reported to the owner's ClawBot chat (rate-limited per kind), or through MonashGuide when ClawBot is
  down, so nobody has to watch logs. Questions waiting over a day are brought up once a day, and `GET /health`
  (503 when the owner cannot be reached) is there for an outside uptime check.
- A chunk index for the optional RAG mode: taught Q&A, 马莫百科
  articles and Monash Hub's Chinese guides and FAQ cut into short passages, searched by word overlap plus a local
  vector model (bge-small-zh on onnxruntime, CPU only), merged with reciprocal rank fusion. `python -m wxbot index`
  builds it, `python -m wxbot search 问题` shows the top 5. See [docs/OPERATIONS.md](docs/OPERATIONS.md) §10.
- Nightly backup of the knowledge base, and an export of the taught answers that leaves out user data.
- Students' questions are kept for `WXBOT_LOG_DAYS` (90) and then deleted, and anyone can send `删除我的数据` to delete
  everything stored about them.

### Owner commands (sent to the ClawBot chat, or to MonashGuide from the owner's WeChat)

| Command | Meaning |
|---|---|
| `教 问题 \| 答案 [\| 链接]` | add a Q&A (blocks exact duplicate answers, warns on near duplicates) |
| `也问 编号 另一种问法` | add a phrasing to a Q&A |
| `不问 编号 问法` | remove a phrasing (not the first) |
| `改 编号 新答案 [\| 链接]` · `删 编号` · `看 编号` | edit / delete / show |
| `历史 编号` · `回滚 编号 [序号]` | old versions of a pair (the newest 20) / put one back, a deleted pair too |
| `复查 编号 日期或多久` · `复查` | remind me in the 22:00 digest from that day (`2027-02-01`, `3个月`, `不用` to drop) / list reminders |
| `删数据 编号` | delete everything stored about the person who asked 待答 #编号 (when they ask for it) |
| `不转 编号` · `拉黑 编号` · `黑名单` · `解除 序号` | stop forwarding a user to the owner (bot still answers what it knows, without mentioning human handoff) / mute a user completely (bot stays silent) / list or lift restrictions (MonashGuide `wxid` applies across private chats and all groups) |
| `列表 [页码]` | every Q&A, 20 per page, with its hit count |
| `查 关键词` · `试 问题` | what would match / simulate the full answer with its source |
| `待答` · `答 编号 答案` · `忽略 编号 [编号 …]` | pending questions with how long they waited; answer (also `编号 答案`, or quote the note; again to correct it) / skip one or many (`忽略 12 13 14`, `忽略 12-20`, `忽略 全部`, or quote a note and say `跳过`) |
| a plain message, no command | `问题？答案`, a first line and the rest, `标题：内容` or one full statement is stored as a pair (`wxbot/teach.py`). When a pair about the same thing exists, one digit chooses replace / add / keep both. A line that repeats a waiting question and says more answers it; a short line ("可以") asks which waiting question it answers before anything is sent. `撤销` takes back the last pair stored or changed, also after a restart; `记 一句话` forces a line that reads like a question |
| `收录 <mp.weixin.qq.com 链接>` · `删文 编号` | add / remove a 马莫百科 article (a bare link also works) |
| `关注语 [新内容]` | show / set the welcome message |
| `未命中 [天数]` | questions nobody could answer in the last days (default 7), with the Q&A each almost hit and the `也问` to send; and questions answered with "你问的是不是…" |
| `同义词 [词=词=词]` | show / add words that count as one for matching (`同义词 签证=visa=EMGS`); `同义词 删 visa` removes a word |
| `管理员` · `管理员 配对` · `管理员 删 序号` | list admins / give a new admin a one-time code / remove one added that way |
| `统计` · `管理` | usage summary / this list |

## Constraints worth knowing

- A personal 订阅号 cannot push: the owner's answer to a forwarded question is shown the next time that person
  messages the account. Verifying the account would lift this ([#11](https://github.com/Waldo0926/wechat-bot/issues/11)).
- The ClawBot channel is private to whoever scanned its QR code and cannot join groups
  ([#15](https://github.com/Waldo0926/wechat-bot/issues/15)). Group chats go through MonashGuide, which is unofficial
  and can be banned.
- A queued reply is dropped after `WXBOT_OUTBOX_DAYS` (30) if the person never writes again; after 3 days it shows the
  day it was written.
- iLink sessions expire; re-scan with `python -m wxbot login` (see [docs/OPERATIONS.md](docs/OPERATIONS.md)).

## Quick start (development)

Requires Python 3.12.

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q                          # 900+ tests, no network needed
WXBOT_HOME=.scratch WXBOT_HUB_API=https://monashhub.secureview.tech/api/v1 \
  .venv/bin/python -m wxbot ask "FIT2102学什么"          # answer a question from the terminal
```

CLI: `python -m wxbot {login,run,ask,teach,mamo-add,mamo-sync,mamo-sync-api,status,backup,purge,export-qa,import-qa,qa-diff,index,search,eval,eval-generate,label-export,label-import,misses-export,misses-summary,eval-diff,coverage}`.

For fuller Chinese rendering of Handbook answers, put copies of the Monash Hub files
`frontend/i18n/index.ts` and `frontend/i18n/handbook-terms.ts` in `$WXBOT_HOME/data/hub-i18n/`
(without them answers stay in English; the deployment keeps them in sync automatically).

## Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `WXBOT_HOME` | repo root | where `data/` lives |
| `WXBOT_HUB_API` | `http://127.0.0.1:8100/api/v1` | Monash Hub API base |
| `WXBOT_HUB_YEAR` | none (the Hub's default) | Handbook year to answer from; a year typed in the question wins |
| `WXBOT_HUB_CAMPUS` | `malaysia` | campus whose official pages the Hub ranks first; empty sends none |
| `WXBOT_MP_TOKEN` | none | token typed into the 公众号 backend; the `/mp` server is off without it |
| `WXBOT_MP_PORT` | `8102` | local port of the `/mp` server |
| `WXBOT_OWNER_NAME` | `Waldo` | name used in "转给 …" replies |
| `WXBOT_MAMO_TS`, `WXBOT_HUB_I18N_DIR` | under `data/` | copies of Monash Hub files, refreshed by the sync timer |
| `WXBOT_HUB_FILES_URL` | none | raw-file root of the Hub's repository; set it when the Hub is not on this machine and `mamo-sync` downloads those files |
| `WXBOT_QA_STRONG` / `WXBOT_QA_WEAK` | `0.6` / `0.42` | taught-answer thresholds (direct / "你问的是不是…") |
| `WXBOT_QA_NEAR` | `0.3` | from this score a miss counts as "almost hit" in `未命中` |
| `WXBOT_QA_MARGIN` | `0.03` | a strong match answers directly only when the next taught answer scores at least this much lower |
| `WXBOT_ARTICLE_MIN` / `WXBOT_ARTICLE_LEAD` | `0.5` / `0.7` | article match thresholds |
| `WXBOT_OUTBOX_DAYS` | `30` | queued 公众号 replies older than this are not shown; delivered ones are deleted after it |
| `WXBOT_LOG_DAYS` | `90` | students' questions, closed 待答 questions and undelivered replies are deleted after this |
| `WXBOT_PENDING_QUIET_S` / `WXBOT_PENDING_MERGE_S` | `90` / `1800` | a 待答 note waits until the asker has been quiet this long; a miss this soon after their last one joins the same open question |
| `WXBOT_SCREEN` | `1` | messages that are not a question for anyone (small talk, noise, swearing, adverts, "怎么办" on its own) get a short reply and no 待答 note; `0` forwards everything as before |
| `WXBOT_PENDING_DAILY` | `5` | how many questions one person can have forwarded to the owner in 24 hours; `0` = no limit |
| `WXBOT_PCWX_API`, `WXBOT_PCWX_SECRET` | none | MonashGuide (jwping/wxbot) API and callback secret; both empty = off |
| `WXBOT_PCWX_LISTEN` | `172.17.0.1:8112` | where the MonashGuide callback listens (the docker bridge) |
| `WXBOT_PCWX_NAMES` | `马莫百科,MonashGuide` | names that count as a typed @-mention |
| `WXBOT_OWNER_WXID` | none | the owner's wxid: 待答 notes and backup alerts go there through MonashGuide |
| `WXBOT_MP_APPID`, `WXBOT_MP_SECRET` | none | only for the unused `mamo-sync-api` |
| `WXBOT_EMBED_MODEL` | `BAAI/bge-small-zh-v1.5` | local vector model for the chunk index; `BAAI/bge-m3` finds more (operations §10); `off` (or no onnxruntime) = word overlap only |
| `WXBOT_RERANK_MODEL` | `off` | optional cross-encoder that reorders the first `WXBOT_RERANK_POOL` (10) passages, reading `WXBOT_RERANK_TOKENS` (256) of each |
| `WXBOT_RERANK_URL` | none | a reranker on another machine (`{query, documents, top_n, model}` in, one score per document out), e.g. `http://127.0.0.1:11436/v1/rerank`; tried before `WXBOT_RERANK_MODEL` |
| `WXBOT_RERANK_URL_MODEL` / `WXBOT_RERANK_TIMEOUT` | `BAAI/bge-reranker-v2-m3` / `1.5` | model name sent to it, and seconds to wait before falling back (then it is skipped for 60 s) |
| `WXBOT_RERANK_REMOTE_POOL` / `WXBOT_RAG_CANDIDATES` | `50` / `80` | diversified remote rerank pool size and per-list RRF candidate count (local CPU reranker stays capped at `WXBOT_RERANK_POOL`, default `10`) |
| `WXBOT_RERANK_MIN` / `WXBOT_RERANK_CHUNK_MIN` | `0.02` / `0.002` | sigmoid relevance floor for remote rerankers: drop the whole result when top-1 is below `RERANK_MIN`, and drop tail noise chunks below `RERANK_CHUNK_MIN` |
| `WXBOT_RAG_LIMIT` | `6` | number of top chunks passed into the RAG prompt |
| `WXBOT_RAG_PROMPT_BUDGET` | `0` | optional RAG prompt character budget (`0` = off); reserves a 10% safety margin, deduplicates passages, and omits trailing chunks atomically while keeping citation indices aligned |
| `WXBOT_MODELS_DIR` | `data/models` | where the vector model is downloaded to |
| `WXBOT_RAG_LEX_MIN` / `WXBOT_RAG_VEC_MIN` | `0.3` / `0.45` | below these a chunk is not a search result (word coverage / cosine) |
| `WXBOT_RAG` | `0` | `1` turns on the RAG answer (needs the index and a key) |
| `WXBOT_RAG_PICK` | `quote` | how the model picks sentences: `quote` copies them out, `ids` gives their numbers (`[2.3]`) and the code copies them (operations §10) |
| `WXBOT_LLM_BASE` / `WXBOT_LLM_MODEL` | Zhipu's `https://open.bigmodel.cn/api/paas/v4` / `glm-4-flash` | any OpenAI-compatible endpoint and model |
| `WXBOT_LLM_KEY` | none | the provider's API key (secret, only in `.env`) |
| `WXBOT_LLM_EXTRA` | none | extra JSON for the request body, e.g. `'{"reasoning_effort": "low"}'` for Groq's gpt-oss (in single quotes) |
| `WXBOT_LLM_TIMEOUT` | `8` | seconds a question with no rule answer may wait for the model |
| `WXBOT_RAG_CACHE_DAYS` | `7` | how long an answer is reused for the same question |
| `WXBOT_RAG_RETRY` | `1` | when none of the model's quotes could be sent, tell it why and ask once more in the background; a reply that passes the same checks is cached for the next person who asks |
| `WXBOT_RAG_SYNC_RETRY` | `0` | `1`: when none of the quotes could be sent and at least `WXBOT_RAG_SYNC_RETRY_MIN_S` (1.5 s) of the reply budget is left, ask once more right away instead of only in the background |
| `WXBOT_ADMIN_NLP` | `1` | admin-only natural-language command help and edit/delete parser (`0` disables the LLM fallback) |
| `WXBOT_ADMIN_LLM_BASE` / `_KEY` / `_MODEL` / `_EXTRA` | falls back to `WXBOT_LLM_*` | optional separate OpenAI-compatible model for the admin assistant only |
| `WXBOT_TAVILY_KEY` | none | Tavily API key: turns on LLM query rewriting + official-site search (`WXBOT_TAVILY_DOMAINS`, default `monash.edu.my,monash.edu`) through the same verbatim quote check when local KB/RAG misses |
| `WXBOT_QUERY_REWRITE` | `0` | `1` enables LLM query rewriting to re-search local RAG even without a Tavily key |
| `WXBOT_AI_LIFE` | `0` | `1` enables low-risk everyday life/general AI fallback with disclaimer (no auto-forward). Only questions that read as everyday life, or are about nothing the bot covers, get it; anything about study, visas or fees goes to the owner, judged together with what the same person sent in the last 90 s. `tests/test_metamorphic.py` checks this against reworded questions |
| `WXBOT_AUTO_KB` / `WXBOT_AUTO_DIGEST_HOUR` | `1` / `22` | auto-save verified Layer 2/3 answers into KB + RAG chunks, queue optimisation/merge proposals for owner approval, and send a nightly summary at 22:00. The summary also drops suggested phrasings that would take questions other pairs answer now, and lists taught answers whose amounts, times or years differ from the official page on the same thing (about 30 a night, in turn) |

See [.env.example](.env.example). Secrets (the token, `data/account.json`) never go in git.

## Project layout

```
wxbot/
  bot.py        runtime: QR login, iLink long-poll loop, wiring of everything
  mp.py         公众号 message server (signature check, retries, welcome, outbox)
  brain.py      the answering logic and the owner's commands (pure, no I/O to WeChat)
  kb.py         SQLite store + the matching index (taught Q&A, articles, pending, outbox, log)
  hub.py        Monash Hub client and message formatting (unit summary, year fallback)
  hub_i18n.py   reads the website's Chinese strings and Handbook vocabulary from its TypeScript
  ilink.py      Tencent iLink Bot API client
  pcwx.py       MonashGuide personal account (group chats) through jwping/wxbot
  mamo.py       马莫百科 article fetching and the post-list sync
  chunks.py     the chunk index for the RAG mode: cutting, incremental updates, Monash Hub guides and FAQ
  embed.py      local sentence vectors (onnxruntime, optional)
  retrieve.py   hybrid search over the chunks (word overlap + vectors, RRF)
  llm.py        OpenAI-compatible chat client (plain aiohttp)
  rag.py        the RAG answer: prompt, citation check, cache, timeout
  teach.py      what a plain message from the owner means: new knowledge, a correction, or an answer
  triage.py     which misses are worth forwarding to the owner
  coverage.py   `coverage`: which common questions the bot answers, guesses at or forwards
  evaluate.py   `eval`: rules against the RAG answer on eval/questions.jsonl, writes the report
eval/           the evaluation questions (and optional human labels)
  alerts.py     logging handler that reports problems to the owner's ClawBot chat (MonashGuide as backup)
  tasks.py      spawn(): background tasks that are kept alive until they finish
deploy/         systemd units, nginx site, install/push scripts
qa/             Q&A written from the 马莫百科 posts, for `import-qa` (reviewed by the owner first)
tests/          pytest (fake Monash Hub, fake iLink server, fake 公众号 requests)
docs/           operations runbook (EN / 中文)
```

## Deployment

Runs on the same VPS as Monash Hub under `/opt/wechat-bot` as user `wxbot`; deploy with `./deploy/push.sh`.
Everything else (first install, nginx, certificate, 公众号 setup, QR login, troubleshooting) is in
[docs/OPERATIONS.md](docs/OPERATIONS.md) ([中文](docs/OPERATIONS.zh-CN.md)).

## Project status

See [CHANGELOG.md](CHANGELOG.md), [TODO.md](TODO.md) and the [open issues](https://github.com/Waldo0926/wechat-bot/issues).
Maintainers and AI agents: read [AGENTS.md](AGENTS.md) first.

The standalone quote-verification core was extracted into [quotegate](https://github.com/Waldo0926/quotegate) (`0.2.0` syncs the latest URL, semicolon, and year fixes from `wxbot/rag.py`). Once `quotegate 0.2.0` is published on PyPI, the general quote-checking rules can share that package directly while keeping Monash-specific rules here.

Alert cooldowns begin only after successful delivery. Failed sends use a 60-second backoff on the next matching log event; duplicate in-flight alerts are suppressed. Messages contain fixed summaries, not raw logs. If there are no reachable ClawBot admins, alerts use the existing MonashGuide fallback or report delivery failure.

## License

Copyright (c) 2026 Waldo (github.com/Waldo0926). All rights reserved. The source is public for portfolio review and code
inspection only; see [LICENSE](LICENSE).
