# wechat-bot Reference (Owner Commands, CLI, and Environment Variables)

[中文](REFERENCE.zh-CN.md) · English

Complete reference tables moved out of the main [README.md](../README.md).

## Owner commands

Sent to the ClawBot chat, or to MonashGuide from the owner's WeChat.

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
| `建议 [P编号]` · `采纳 P编号` · `驳回 P编号` | list pending proposals, inspect full proposal text (`建议 P1`), apply (`采纳 全部` too), or skip |
| `统计` · `管理` | usage summary / this list |

## CLI subcommands

```bash
python -m wxbot {login,run,ask,teach,propose-update,mamo-add,mamo-sync,mamo-sync-api,status,backup,purge,export-qa,import-qa,qa-diff,index,search,eval,eval-generate,eval-judge,eval-ablate,label-export,label-import,blind-export,blind-import,judge-audit,misses-export,misses-summary,real-export,real-import,eval-diff,coverage}
```

## Configuration (environment variables)

See [.env.example](../.env.example). Secrets (the token, `data/account.json`) never go in git.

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
| `WXBOT_TOOLS_DOCS_DIR`, `WXBOT_TOOLS_DOCS_URL` | `data/tools-docs` / `https://docs.sxwen.com/zh-cn` | local Chinese docs from `monash-tools-docs` (synced with `mamo-sync`) and their canonical URL prefix |
| `WXBOT_HUB_FILES_URL` | none | raw-file root of the Hub's repository; set it when the Hub is not on this machine and `mamo-sync` downloads those files |
| `WXBOT_QA_STRONG` / `WXBOT_QA_WEAK` | `0.6` / `0.42` | taught-answer thresholds (direct / "你问的是不是…") |
| `WXBOT_QA_NEAR` | `0.3` | from this score a miss counts as "almost hit" in `未命中` |
| `WXBOT_QA_MARGIN` | `0.03` | a strong match answers directly only when the next taught answer scores at least this much lower |
| `WXBOT_ARTICLE_MIN` / `WXBOT_ARTICLE_LEAD` | `0.5` / `0.7` | article match thresholds |
| `WXBOT_OUTBOX_DAYS` | `30` | queued 公众号 replies older than this are not shown; delivered ones are deleted after it |
| `WXBOT_LOG_DAYS` | `90` | students' questions, closed 待答 questions and undelivered replies are deleted after this |
| `WXBOT_RESEARCH_SALT` | empty | set it (a long random string, kept only in `.env`) to also keep each logged question in `research_log` with the user id replaced by an HMAC of it; empty = no archive |
| `WXBOT_RESEARCH_DAYS` | `730` | `research_log` rows are deleted after this |
| `WXBOT_PENDING_QUIET_S` / `WXBOT_PENDING_MERGE_S` | `90` / `1800` | a 待答 note waits until the asker has been quiet this long; a miss this soon after their last one joins the same open question |
| `WXBOT_SCREEN` | `1` | messages that are not a question for anyone (small talk, noise, swearing, adverts, "怎么办" on its own) get a short reply and no 待答 note; `0` forwards everything as before |
| `WXBOT_PENDING_DAILY` | `5` | how many questions one person can have forwarded to the owner in 24 hours; `0` = no limit |
| `WXBOT_PCWX_API`, `WXBOT_PCWX_SECRET` | none | MonashGuide (jwping/wxbot) API and callback secret; both empty = off |
| `WXBOT_PCWX_LISTEN` | `172.17.0.1:8112` | where the MonashGuide callback listens (the docker bridge) |
| `WXBOT_PCWX_NAMES` | `马莫百科,MonashGuide` | names that count as a typed @-mention |
| `WXBOT_OWNER_WXID` | none | the owner's wxid: 待答 notes and alerts go there through MonashGuide |
| `WXBOT_ALERT_EMAIL`, `WXBOT_ALERT_FROM`, `WXBOT_RESEND_API_KEY` | none | mail for alerts MonashGuide cannot deliver: recipient, sender (`Name <address>`) and Resend API key; off unless all three are set |
| `WXBOT_MP_APPID`, `WXBOT_MP_SECRET` | none | only for the unused `mamo-sync-api` |
| `WXBOT_EMBED_MODEL` | `BAAI/bge-small-zh-v1.5` | local vector model for the chunk index; `BAAI/bge-m3` finds more ([OPERATIONS.md](OPERATIONS.md) §10); `off` (or no onnxruntime) = word overlap only |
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
| `WXBOT_RAG_PICK` | `quote` | how the model picks sentences: `quote` copies them out, `ids` gives their numbers (`[2.3]`) and the code copies them ([OPERATIONS.md](OPERATIONS.md) §10) |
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
