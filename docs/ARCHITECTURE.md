# Architecture / 架构说明

`wechat-bot` is a single-process Python (`asyncio` + `aiohttp`) Q&A service that answers Monash University student questions across WeChat channels and the Monash Hub Ask widget, using curated Q&As and live Monash Hub data as its sources of truth.

## High-level topology

```text
  WeChat Official Account (XML webhook, 5s hard timeout -> 4s budget) ──▶ wxbot/mp.py ──┐
  WeChat iLink / ClawBot (long-poll)                                   ──▶ wxbot/ilink.py ─┼─▶ wxbot/bot.py ─▶ wxbot/brain.py
  PCWeChat / MonashGuide relay (HTTP + quote replies)                  ──▶ wxbot/pcwx.py ──┤
  Monash Hub Ask panel (/web/ask)                                      ──▶ wxbot/web.py ───┘
                                                                                                  │
         ┌──────────────────────┬──────────────────────────┬─────────────────────────┬────────────┘
         ▼                      ▼                          ▼                         ▼
   wxbot/triage.py        wxbot/kb.py                wxbot/hub.py              Optional fallbacks
  (screen_early /      (SQLite kb.sqlite:        (Monash Hub API:         wxbot/rag.py + chunks.py
   screen_miss)         Q&A, aliases, outbox,     units, degrees, guides,  wxbot/websearch.py (Tavily)
                        questions, retention)     community, FAQ)          wxbot/llm.py (quote-only)
```

## Core modules (`wxbot/`)

| Layer | Modules | Responsibility |
| --- | --- | --- |
| Entry & loop | `__main__.py`, `bot.py`, `config.py`, `tasks.py` | CLI commands (`run`, `login`, `eval`, `export-qa`), background polling, health checks (`/health`), periodic maintenance |
| Channels | `mp.py`, `ilink.py`, `pcwx.py`, `web.py` | WeChat Official Account XML verification & 4s budget, iLink long-poll, PCWeChat quote-reply relay, `/web/ask` endpoint |
| Routing & safety | `brain.py`, `triage.py`, `alerts.py` | Multi-stage answer pipeline, early/miss noise screening, Hub-link appending, owner forwarding & fallback alerts |
| Knowledge & admin | `kb.py`, `teach.py`, `admin_nlp.py`, `mamo.py` | SQLite persistence (`kb.sqlite`), natural-language owner teaching & Q&A merge/edit/undo, legacy data sync |
| Monash Hub & retrieval | `hub.py`, `hub_i18n.py`, `chunks.py`, `embed.py`, `rerank.py`, `retrieve.py`, `rag.py`, `websearch.py`, `llm.py` | Live Monash Hub lookups, guide links, optional chunk/RAG retrieval with an optional reranker (local ONNX, or a remote service with the local one as fallback), official-domain web search filtering, strict quote-only LLM synthesis (the model quotes sentences or, with `WXBOT_RAG_PICK=ids`, names them by number) |
| Evaluation | `evaluate.py`, `coverage.py` | Offline regression and quality evaluation against `eval/questions.jsonl` |

## Answer resolution order (`Brain.handle`)

1. **Admin & privacy commands**: owner commands / natural-language Q&A intake (`teach.py`, `admin_nlp.py`) and user self-service data deletion (`删除我的数据`).
2. **Early screening (`triage.screen_early`)**: filters spam, small talk, adverts, and graded-work requests before lookup.
3. **Official transcript instructions and curated knowledge base (`brain.py`, `kb.py`)**. Direct transcript requests
   use Monash Malaysia's official guide. Questions on an owner-only topic (`brain.FORWARD_TOPICS`: GWP, MPU3999,
   Level 1 / Level 3 unit limits) get only an answer the owner taught; otherwise they skip steps 4 and 5 and the miss
   screen and go to him. Other queries proceed through taught Q&A and aliases, with application matches requiring a
   shared topic.
4. **Live Monash Hub (`hub.py`)**: unit codes/names, year-specific Handbook rules, degrees, curated FAQs, guides, and relevant community posts.
5. **Optional retrieval & quote-only fallback (`rag.py`, `websearch.py`, `llm.py`)**: only grounded official snippets (filtering non-Malaysia noise when answering Malaysia questions) within the reply latency budget.
6. **Miss screening & human escalation (`triage.screen_miss`, `alerts.py`)**: vague remarks are held quietly; genuine unanswered questions are queued for owner review (suppressed during transient Monash Hub outages).

## Operational boundaries

- **Single source of truth**: Monash Hub owns structured Handbook/official data; `kb.sqlite` owns curated Q&A phrasings, outbox replies, and short-lived question logs.
- **Old versions of Q&A**: every edit, phrasing change, merge, delete or `import-qa --replace` first copies the pair into
  `qa_revision` (newest 20 per pair). Matching never reads it; `历史`, `回滚` and `撤销` (kept in `kv`, so it outlives a
  restart) do. `qa/*.json` and the live bot are both taught, so `import-qa --replace` keeps a pair changed in chat since
  an import last matched it (`qa.synced_at`) unless `--force`, and `qa-diff` shows both sides.
- **Deployment & rollback**: pushes to `main` deploy via `.github/workflows/deploy.yml` → `deploy/receive.sh` with automatic rollback if the service fails to come up. See [`docs/OPERATIONS.md`](OPERATIONS.md).
- **Backups & privacy**: `kb.sqlite` is backed up nightly on-host (`wechat-bot-backup.timer`) and pulled off-site daily; stored user identifiers and question logs follow the retention and `删除我的数据` deletion policy. The optional research archive (`research_log`, on only with `WXBOT_RESEARCH_SALT`) keeps questions under an HMAC of the user id for longer; `kb_event` and `kb_proposal.decided_*` record the owner's knowledge base decisions and what became of each forwarded question (no question text, no user id).
