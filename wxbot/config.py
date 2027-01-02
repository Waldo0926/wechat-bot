from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("WXBOT_HOME", Path(__file__).resolve().parent.parent))
DATA = ROOT / "data"
ACCOUNT_FILE = DATA / "account.json"
DB_FILE = DATA / "kb.sqlite"

HUB_API = os.environ.get("WXBOT_HUB_API", "http://127.0.0.1:8100/api/v1")
HUB_SITE = "https://monashhub.secureview.tech"
# One WeChat text reply: the API takes 2048 bytes; the rest is room for the XML around it.
REPLY_BYTES = 2000
# Handbook year to ask Monash Hub for. Empty: the Hub's own default (CURRENT_ACADEMIC_YEAR, which moves to
# next year in October). Set it to this year while students still sit this year's units (issue #6); a year
# typed in the question ("FIT2102 2026") always wins.
HUB_YEAR = int(os.environ.get("WXBOT_HUB_YEAR", "0") or 0) or None
# The campus whose pages the Hub ranks first (/ask "campus"); the bot is for Monash Malaysia students. Empty: none.
HUB_CAMPUS = os.environ.get("WXBOT_HUB_CAMPUS", "malaysia").strip()

OWNER_NAME = os.environ.get("WXBOT_OWNER_NAME", "Waldo")
# The owner's personal WeChat wxid (as MonashGuide sees it). Set: 待答 notes go to him through MonashGuide,
# and in a group he is @-ed instead. Empty: notes go to the ClawBot admins.
OWNER_WXID = os.environ.get("WXBOT_OWNER_WXID", "")
# Mail for alerts MonashGuide cannot deliver, its own logout first of all. Sent through Resend, the provider
# Monash Hub uses. All three must be set; otherwise there is no mail. ALERT_FROM: "Name <address>" on a verified domain.
ALERT_EMAIL = os.environ.get("WXBOT_ALERT_EMAIL", "").strip()
ALERT_FROM = os.environ.get("WXBOT_ALERT_FROM", "").strip()
RESEND_API_KEY = os.environ.get("WXBOT_RESEND_API_KEY", "").strip()
RESEND_API_URL = os.environ.get("WXBOT_RESEND_API_URL", "https://api.resend.com/emails")

# Monash Hub's list of 马莫百科 posts (copied here by wechat-bot-mamo.service before each sync).
MAMO_TS = os.environ.get("WXBOT_MAMO_TS", str(DATA / "mamo.ts"))
# Where mamo-sync downloads that file and the i18n files from when Monash Hub is not on this machine
# (issue #2): the raw-file root of the Hub's public repository, e.g.
# https://raw.githubusercontent.com/Waldo0926/monash-hub/main . Empty: use the copies already in data/.
HUB_FILES_URL = os.environ.get("WXBOT_HUB_FILES_URL", "").rstrip("/")

# Copies of Monash Hub's frontend/i18n/{index.ts,handbook-terms.ts}, refreshed with mamo.ts, so
# Handbook answers read in the same Chinese as the website.
HUB_I18N_DIR = Path(os.environ.get("WXBOT_HUB_I18N_DIR", str(DATA / "hub-i18n")))

# Local copy of monash-tools-docs Chinese Markdown/MDX pages (docs.sxwen.com/zh-cn/), refreshed with mamo.ts.
TOOLS_DOCS_DIR = Path(os.environ.get("WXBOT_TOOLS_DOCS_DIR", str(DATA / "tools-docs")))
TOOLS_DOCS_URL = os.environ.get("WXBOT_TOOLS_URL", os.environ.get("WXBOT_TOOLS_DOCS_URL", "https://docs.sxwen.com/zh-cn")).rstrip("/")

# 公众号 message server (developer mode, plaintext). The token is the one entered in the
# 公众号 backend under 设置与开发 → 基本配置 → 服务器配置.
MP_TOKEN = os.environ.get("WXBOT_MP_TOKEN", "")
MP_PORT = int(os.environ.get("WXBOT_MP_PORT", "8102"))
# Monash Hub's "Ask" panel asks through POST /web/ask (wxbot/web.py) with this as a bearer token. Empty turns the
# route off. WEB_TIMEOUT caps one answer, RAG included, so the panel never waits longer than this.
WEB_SECRET = os.environ.get("WXBOT_WEB_SECRET", "")
WEB_TIMEOUT = float(os.environ.get("WXBOT_WEB_TIMEOUT", "12"))

# 公众号 API (optional). Only used by `python -m wxbot mamo-sync-api`.
MP_APPID = os.environ.get("WXBOT_MP_APPID", "")
MP_SECRET = os.environ.get("WXBOT_MP_SECRET", "")

# 收录 <article link> also puts the post on Monash Hub (wxbot/hubpost.py): a fine-grained GitHub token for the
# monash-hub repository with Contents and Pull requests read/write. Unset: the article only goes into the
# bot's own knowledge base, as before. WXBOT_HUB_AUTOMERGE=0 leaves the pull request for the owner to merge.
GITHUB_TOKEN = os.environ.get("WXBOT_GITHUB_TOKEN", "")
HUB_REPO = os.environ.get("WXBOT_HUB_REPO", "Waldo0926/monash-hub")
HUB_AUTOMERGE = os.environ.get("WXBOT_HUB_AUTOMERGE", "1") != "0"
GIT_AUTHOR_NAME = os.environ.get("WXBOT_GIT_AUTHOR_NAME", "")
GIT_AUTHOR_EMAIL = os.environ.get("WXBOT_GIT_AUTHOR_EMAIL", "")

# Match thresholds (0..1): overlap scores from kb._Index.search.
QA_STRONG = float(os.environ.get("WXBOT_QA_STRONG", "0.6"))
QA_WEAK = float(os.environ.get("WXBOT_QA_WEAK", "0.42"))
QA_NEAR = float(os.environ.get("WXBOT_QA_NEAR", "0.3"))       # 未命中 report: "almost hit" starts here
# A strong match only counts when the next pair is at least this far behind; otherwise "你问的是不是…".
QA_MARGIN = float(os.environ.get("WXBOT_QA_MARGIN", "0.03"))
ARTICLE_MIN = float(os.environ.get("WXBOT_ARTICLE_MIN", "0.5"))
ARTICLE_LEAD = float(os.environ.get("WXBOT_ARTICLE_LEAD", "0.7"))   # above this, articles go before a hub FAQ

# A 公众号 user sees a queued reply with their next message. After this many days it is dropped
# (still in the table, counted in 统计); after OUTBOX_DATED_DAYS it says which day it was written.
OUTBOX_DAYS = float(os.environ.get("WXBOT_OUTBOX_DAYS", "30"))
OUTBOX_DATED_DAYS = 3
# Students' questions are kept this long (issue #10): enough for 未命中 and the weekly digest, which look back
# a week, and for spotting what keeps coming up over a semester. Delivered replies go after OUTBOX_DAYS.
LOG_DAYS = float(os.environ.get("WXBOT_LOG_DAYS", "90"))
# Research archive (off unless a salt is set). The log above is gone after LOG_DAYS, too soon to see how the
# knowledge base changes over a year, so each logged question is also kept in research_log with the user id
# replaced by an HMAC of it. The salt stays in the environment, never in kb.sqlite, so a copy of the database
# alone cannot link a row back to a person. 「删除我的数据」 removes these rows too.
RESEARCH_SALT = os.environ.get("WXBOT_RESEARCH_SALT", "")
RESEARCH_DAYS = float(os.environ.get("WXBOT_RESEARCH_DAYS", "730"))
# People often send one question as several short messages. Questions the bot cannot answer are sent to
# Waldo once nothing has been added for PENDING_QUIET_S seconds, all in one note; a miss within
# PENDING_MERGE_S of the last one, while it is still open, is added to the same question.
PENDING_QUIET_S = float(os.environ.get("WXBOT_PENDING_QUIET_S", "90"))
PENDING_MERGE_S = float(os.environ.get("WXBOT_PENDING_MERGE_S", "1800"))
# Messages that are not a question for anyone (small talk, noise, swearing, adverts, "怎么办" with nothing
# else) get a short reply and are not forwarded (wxbot/triage.py). 0 turns the screen off.
SCREEN = os.environ.get("WXBOT_SCREEN", "1") != "0"
# How many questions one person can have forwarded to the owner in 24 hours. 0: no limit.
PENDING_DAILY = int(os.environ.get("WXBOT_PENDING_DAILY", "5") or 0)
# Notes about website and App questions reach the owner at most once in this many seconds; the ones that
# arrive in between go out together as one list, so a busy day does not fill the chat.
WEB_NOTE_GAP_S = float(os.environ.get("WXBOT_WEB_NOTE_GAP_S", "600"))

# The MonashGuide personal account through jwping/wxbot (container wxbot-wechat). Empty API = off.
# The callback listens on the docker bridge so only the container (and the host) can reach it; the
# secret is the last path segment of the URL registered with wxbot.
PCWX_API = os.environ.get("WXBOT_PCWX_API", "")
PCWX_LISTEN = os.environ.get("WXBOT_PCWX_LISTEN", "172.17.0.1:8112")
PCWX_SECRET = os.environ.get("WXBOT_PCWX_SECRET", "")
# The account's display names; "@<name>" typed by hand (no real mention) also addresses the bot.
PCWX_NAMES = [n.strip() for n in os.environ.get("WXBOT_PCWX_NAMES", "马莫百科,MonashGuide").split(",") if n.strip()]

# Chunk index for the optional RAG mode (wxbot/chunks.py, docs/OPERATIONS.md §10). The vector model runs
# locally on the CPU with onnxruntime (requirements-rag.txt) and downloads once into MODELS_DIR. "off", or
# onnxruntime not installed, leaves the index lexical only: the same jieba + bigram matching as the Q&A.
EMBED_MODEL = os.environ.get("WXBOT_EMBED_MODEL", "BAAI/bge-small-zh-v1.5")
MODELS_DIR = Path(os.environ.get("WXBOT_MODELS_DIR", str(DATA / "models")))
# Optional cross-encoder that reorders the first RERANK_POOL chunks the search finds (wxbot/rerank.py), written
# as "repo:file" on Hugging Face, e.g. Xenova/bge-reranker-base:onnx/model_quantized.onnx. Off by default.
# It reads at most RERANK_TOKENS of question and chunk together. Time grows with both numbers: on the VPS
# 20 chunks of 512 took 1.5 s a question and 10 of 256 took 0.7 s, out of a 4 s reply budget.
RERANK_MODEL = os.environ.get("WXBOT_RERANK_MODEL", "off")
RERANK_POOL = int(os.environ.get("WXBOT_RERANK_POOL", "10"))
# Remote GPU rerankers (e.g. bge-reranker-v2-m3 on :11436) score 30 chunks in ~150 ms, whereas the local
# CPU fallback stays capped at RERANK_POOL (10) so it never exceeds the 4 s WeChat reply budget.
RERANK_REMOTE_POOL = int(os.environ.get("WXBOT_RERANK_REMOTE_POOL", "50"))
# Remote sigmoid rerankers (0..1, e.g. bge-reranker-v2-m3) score off-topic passages near 0: drop the whole
# result when even the top chunk is below RERANK_MIN (rejects unanswerable questions without spending tokens),
# and drop tail noise chunks below RERANK_CHUNK_MIN so they do not distract the model.
RERANK_MIN = float(os.environ.get("WXBOT_RERANK_MIN", "0.02"))
RERANK_CHUNK_MIN = float(os.environ.get("WXBOT_RERANK_CHUNK_MIN", "0.002"))
RERANK_TOKENS = int(os.environ.get("WXBOT_RERANK_TOKENS", "256"))
RAG_LIMIT = int(os.environ.get("WXBOT_RAG_LIMIT", "6"))
# Optional character budget for the RAG prompt (system + question + passages), reserving a 10% safety
# margin and omitting trailing passages atomically without cutting mid-sentence. 0 disables capping (issue #114).
RAG_PROMPT_BUDGET = int(os.environ.get("WXBOT_RAG_PROMPT_BUDGET", "0") or 0)
# Or a reranker on another machine that takes {query, documents, top_n, model}, e.g. our GPU box's
# http://127.0.0.1:11436/v1/rerank through the tunnel. Tried first; when it fails or takes longer than
# RERANK_TIMEOUT the local RERANK_MODEL above is used (if set), else the search order stays as it is.
RERANK_URL = os.environ.get("WXBOT_RERANK_URL", "").strip()
RERANK_URL_MODEL = os.environ.get("WXBOT_RERANK_URL_MODEL", "BAAI/bge-reranker-v2-m3")
RERANK_TIMEOUT = float(os.environ.get("WXBOT_RERANK_TIMEOUT", "1.5"))

# RAG mode (wxbot/rag.py): when the rules find nothing or only a weak match, a chat model answers from the chunks
# above and must cite them. Off unless WXBOT_RAG=1; the rules stay the main path and the fallback. Any
# OpenAI-compatible endpoint works; the default is Zhipu's free glm-4-flash.
RAG = os.environ.get("WXBOT_RAG", "0") == "1"
LLM_BASE = os.environ.get("WXBOT_LLM_BASE", "https://open.bigmodel.cn/api/paas/v4").rstrip("/")
LLM_KEY = os.environ.get("WXBOT_LLM_KEY", "")
LLM_MODEL = os.environ.get("WXBOT_LLM_MODEL", "glm-4-flash")
# Extra JSON fields for the request body, for what one provider needs and another rejects, e.g. turning off
# "thinking": {"reasoning_effort": "none"} on Groq's qwen3, {"thinking": {"type": "disabled"}} on GLM-4.7-Flash.
LLM_EXTRA = os.environ.get("WXBOT_LLM_EXTRA", "")
# Optional secondary OpenAI-compatible endpoint (e.g. a local Ollama gateway over a loopback tunnel) used only
# when the primary provider returns HTTP 429 or a transient error and enough time remains in the call budget.
LLM_FALLBACK_BASE = os.environ.get("WXBOT_LLM_FALLBACK_BASE", "").rstrip("/")
LLM_FALLBACK_KEY = os.environ.get("WXBOT_LLM_FALLBACK_KEY", "")
LLM_FALLBACK_MODEL = os.environ.get("WXBOT_LLM_FALLBACK_MODEL", "")
LLM_FALLBACK_EXTRA = os.environ.get("WXBOT_LLM_FALLBACK_EXTRA", "")
# How long a question with nothing else to answer it may wait for the model. On the 公众号 a wait over 4 s turns
# into "我还在查" and the answer comes with the next message (mp.LATE); a question the rules did answer only waits
# for what is left of the 4 s.
LLM_TIMEOUT = float(os.environ.get("WXBOT_LLM_TIMEOUT", "8"))
RAG_CACHE_DAYS = float(os.environ.get("WXBOT_RAG_CACHE_DAYS", "7"))
# When no quote of a model reply could be sent, ask once more in the background with the reasons, and cache
# what comes back for the next time the question is asked (wxbot/rag.py, Rag._retry). The student who asked
# is not kept waiting: they already got the rules' answer or the forward to the owner.
RAG_RETRY = os.environ.get("WXBOT_RAG_RETRY", "1") == "1"
# Optional in-budget synchronous retry: when the first reply drops all quotes ("uncited", "unsupported",
# "fragment") and at least RAG_SYNC_RETRY_MIN_S remains in the reply budget, ask once more immediately
# instead of waiting for the next student. Off by default unless WXBOT_RAG_SYNC_RETRY=1.
RAG_SYNC_RETRY = os.environ.get("WXBOT_RAG_SYNC_RETRY", "0") == "1"
RAG_SYNC_RETRY_MIN_S = float(os.environ.get("WXBOT_RAG_SYNC_RETRY_MIN_S", "1.5"))
# How the model points at the sentences it picks: "quote" copies them out word for word, "ids" gives only their
# numbers ([2.3]) and the program copies the sentence. Same checks after that either way (wxbot/rag.py).
RAG_PICK = os.environ.get("WXBOT_RAG_PICK", "quote")

# Admin-only natural language assistant (wxbot/admin_nlp.py). Never runs for normal users.
# Optional WXBOT_ADMIN_LLM_* overrides let the admin assistant use a separate free model/provider
# (e.g. Zhipu GLM-Flash or Alibaba Cloud Qwen) while leaving student RAG on WXBOT_LLM_*.
ADMIN_NLP = os.environ.get("WXBOT_ADMIN_NLP", "1") != "0"
ADMIN_LLM_BASE = os.environ.get("WXBOT_ADMIN_LLM_BASE", "").rstrip("/")
ADMIN_LLM_KEY = os.environ.get("WXBOT_ADMIN_LLM_KEY", "")
ADMIN_LLM_MODEL = os.environ.get("WXBOT_ADMIN_LLM_MODEL", "")
ADMIN_LLM_EXTRA = os.environ.get("WXBOT_ADMIN_LLM_EXTRA", "")
ADMIN_LLM_TIMEOUT = float(os.environ.get("WXBOT_ADMIN_LLM_TIMEOUT", "12"))

# Layer 2 official-website fallback & query rewrite (wxbot/websearch.py).
# Setting WXBOT_SEARXNG_URL (self-hosted JSON search, tried first) or WXBOT_TAVILY_KEY turns on LLM query
# rewriting (re-checking local RAG first) + official-domain search across monash.edu.my and monash.edu,
# verified through the same verbatim quote checker as rag.py.
SEARXNG_URL = os.environ.get("WXBOT_SEARXNG_URL", "").rstrip("/")
SEARXNG_TIMEOUT = float(os.environ.get("WXBOT_SEARXNG_TIMEOUT", "6"))
TAVILY_KEY = os.environ.get("WXBOT_TAVILY_KEY", "")
TAVILY_DOMAINS = [d.strip() for d in os.environ.get("WXBOT_TAVILY_DOMAINS", "monash.edu.my,monash.edu").split(",")
                  if d.strip()]
TAVILY_TIMEOUT = float(os.environ.get("WXBOT_TAVILY_TIMEOUT", "6"))
QUERY_REWRITE = os.environ.get("WXBOT_QUERY_REWRITE", "0") == "1"

# Layer 3 low-risk life/general AI fallback: answers everyday non-policy questions with an AI disclaimer
# without auto-forwarding to the owner (students can still reply 「人工」). Off unless WXBOT_AI_LIFE=1.
AI_LIFE = os.environ.get("WXBOT_AI_LIFE", "0") == "1"

# Auto-learning & nightly 22:00 review digest: verified Layer 2/3 answers are saved into KB + RAG chunks,
# and optimization/merge suggestions for existing Q&As are queued for the owner's approval at AUTO_DIGEST_HOUR.
AUTO_KB = os.environ.get("WXBOT_AUTO_KB", "1") != "0"
AUTO_DIGEST_HOUR = int(os.environ.get("WXBOT_AUTO_DIGEST_HOUR", "22") or 22)
