"""Risk-tiered fallback beyond local rules/RAG: query rewrite, Tavily official search, low-risk AI life
fallback, auto-KB saving, and Q&A optimisation/merge proposals.

Order of precedence is strictly preserved:
1. Existing local KB (taught Q&A, Monash Hub API, articles, local RAG) ALWAYS runs first.
2. Only when local search misses:
   - LLM rewrites colloquial Chinese into crisp bilingual search queries and re-searches local RAG first.
   - If still missed and WXBOT_TAVILY_KEY is set, searches monash.edu.my + monash.edu via Tavily and
     verifies every quote word-for-word through rag.ground() (Malaysia/Australia tagging preserved).
   - If high-risk (policy/visa/fees/enrolment/exams/graduation) still has no verified official quote,
     returns None so the question goes to the owner.
3. For low-risk everyday life/general questions (when WXBOT_AI_LIFE=1), returns a clearly labelled AI
   answer (no auto-forward; user can still reply 「人工」).
4. Verified Layer 2/3 answers are saved into KB + RAG incrementally and summarised in the nightly 22:00
   digest; improvements/merges to existing owner Q&As are ONLY queued as proposals for owner approval.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import aiohttp

from . import chunks, config, llm, rag, triage
from .kb import KB, squeeze
from .retrieve import Hit

if TYPE_CHECKING:
    from .embed import Embedder
    from .rag import Rag

log = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"
AI_LIFE_NOTE = "⚠️ 以上由 AI 整理，非学校官方信息，仅供参考。"

# High-risk Monash academic, administrative, visa and financial topics: NEVER free-form AI guess.
_HIGH_RISK = re.compile(
    r"签证|准证|护照|续签|移民|emgs|eval|student\s*pass|visa|coe|oshc|esos|subclass|"
    r"学费|缴费|交费|付款|退款|退费|押金|奖学金|fee|fees|tuition|refund|scholarship|"
    r"选课|退课|换课|加课|修课|学分|先修|前置|enrol|enroll|wes|allocate|census|overload|underload|"
    r"考试|补考|缓考|挂科|重修|成绩|成绩单|出分|查分|申诉|投诉|处分|违纪|学术不端|抄袭|wam|gpa|exam|defer|deferred|"
    r"special\s*consideration|特殊考虑|延期|extension|plagiarism|appeal|transcript|"
    r"毕业|学位|毕业证|学历认证|报到|注册|入学|录取|申请|休学|退学|复学|转学|转校|转专业|转学分|交换|"
    r"intermission|graduation|testamur|offer|ielts|pte|toefl|雅思|托福|语言班|mufy|预科|出勤|考勤|"
    r"截止|deadline|开学|放假|校历|政策|规定|要求|条件|"
    r"monash|莫纳什|蒙纳士|蒙纳什|学校|大学|学院|课程|老师|教授|导师|图书馆|宿舍|邮箱|moodle|okta",
    re.I,
)

# Everyday Malaysia life questions that stay low-risk even if "学校附近" or "马来西亚" is mentioned.
_LIFE_ONLY = re.compile(
    r"天气|气候|下雨|带什么衣服|穿什么|插头|转换插头|电压|插座|手机卡|电话卡|流量卡|sim\s*卡|"
    r"外卖|快递|打车|grab|地铁|轻轨|lrt|mrt|巴士|公交|超市|商场|sunway\s*pyramid|吃什么|好吃|美食|餐厅|咖啡|"
    r"换汇|马币|rmb|生活费|大概花多少|治安|安全吗|租房注意|日用品|买菜|理发|健身房|医院推荐|药店|防晒|蚊子|时差",
    re.I,
)
_HARD_POLICY = re.compile(
    r"签证|准证|护照|emgs|eval|visa|coe|oshc|学费|缴费|退款|奖学金|选课|退课|学分|考试|补考|缓考|挂科|重修|"
    r"成绩|wam|gpa|毕业|学位|休学|退学|转学|转专业|交换|申诉|特殊考虑|special\s*consideration|延期|截止|deadline|"
    r"录取|offer|雅思|ielts|mufy|预科|出勤|考勤|政策|规定|moodle|wes|allocate|okta",
    re.I,
)
# How students actually type the same topics. Found by metamorphic testing (tests/test_metamorphic.py):
# "我的sp快expire了", "卷子没过咋整", "fail 了一门会怎样" and "sick 没去 quiz 咋办" all passed as low risk
# before, so with WXBOT_AI_LIFE=1 they could get a free AI answer about a visa or a failed unit.
_COLLOQUIAL_POLICY = re.compile(
    # visa and immigration
    r"(?<![a-z])(?:sp|student\s*pass|i-?kad|immigration|work\s*permit|pass)(?![a-z]).{0,8}?"
    r"(?:过期|到期|快到|续|丢|补办|expire|expir|renew)|"
    r"(?<![a-z])(?:sp|student\s*pass|i-?kad|immigration|work\s*permit)(?![a-z])|"
    r"移民局|学生准证|工签|打工|兼职|part[\s-]?time\s*(?:job|work)|"
    # failing, resits, results
    r"没过|不及格|考砸|考挂|挂了|重考|补交|迟交|扣分|分数|出成绩|(?<![a-z])results?(?![a-z])|(?<![a-z])(?:fail|failed|failing|resit|supp|nn)(?![a-z])|"
    r"late\s*(?:submission|penalty)|"
    # being sick around assessed work is a special consideration case
    r"病假|(?<![a-z])mc(?![a-z])|medical\s*cert|"
    r"(?:生病|病了|发烧|(?<![a-z])(?:sick|ill)(?![a-z])).{0,12}?(?:课|考|quiz|test|作业|assignment|exam|缺|没去|请假)",
    re.I,
)


def is_high_risk(question: str) -> bool:
    """True for Monash policy/academic/visa/fee questions that must never get an unverified AI guess."""
    if triage.has_code(question) or _HARD_POLICY.search(question) or _COLLOQUIAL_POLICY.search(question):
        return True
    if _LIFE_ONLY.search(question):
        return False
    return bool(_HIGH_RISK.search(question))


def ai_life_allowed(question: str, context: str = "") -> bool:
    """Whether a free AI answer may be given. An allow list, not only a block list: a missed word in the
    block list used to mean an AI answer about a visa. Now the question must read as everyday life, or be
    about nothing the bot covers at all. Anything that mentions study or the university but is not clearly
    life goes to the owner instead, which costs one forward and never a wrong procedure.

    context is what the same person sent just before (one question split over several messages): the
    risk is judged on all of it, so "我的签证" then "快到期了附近哪里能办" is not treated as a life question.

    A remark is not a question either. All ten AI answers of the last weeks of November went to small talk
    with the owner ("很多人并不是都能尊重和珍惜无偿的帮助", "没关系 早点休息"), and each was then saved into the
    knowledge base as a question and answer. A remark now has to ask something, or be about everyday life.
    """
    text = f"{context}\n{question}" if context else question
    if is_high_risk(text):
        return False
    if _LIFE_ONLY.search(question):
        return True
    return triage.asks(question) and not triage.on_topic(question, weak=True)


def is_policy(question: str) -> bool:
    """Narrower than is_high_risk: names a rule, a fee, a visa or a unit, not only the school ("学校地图")."""
    return bool(triage.has_code(question) or _HARD_POLICY.search(question) or _COLLOQUIAL_POLICY.search(question))


@dataclass
class WebAnswer:
    text: str
    route: str                   # rag_rewrite | web_rag | ai_life
    detail: str
    url: str | None = None
    cited_qa_id: int | None = None
    auto_source: str | None = None   # auto_web | auto_ai | None


_REWRITE_SYS = (
    "你是 Monash 大学马来西亚校区问答系统的检索词助手。把用户的中文口语问题改写成 2 到 3 条简短精准的检索词"
    "（优先英文 Monash 官方术语，如 intermission / special consideration / student pass / credit transfer，"
    "加一条精炼中文词）。只输出 JSON 字符串数组，不要解释。例如：[\"Monash Malaysia intermission\", \"休学 申请\"]"
)


async def rewrite_queries(http: aiohttp.ClientSession, question: str, timeout: float = 4.0) -> list[str]:
    if not config.LLM_KEY:
        return [question]
    try:
        res = await llm.chat(
            http,
            [{"role": "system", "content": _REWRITE_SYS}, {"role": "user", "content": question}],
            timeout=timeout,
            max_tokens=120,
        )
    except Exception as exc:
        log.info("websearch rewrite failed: %s", exc)
        return [question]
    raw = res.text.strip()
    start, end = raw.find("["), raw.rfind("]")
    out: list[str] = []
    if start >= 0 and end > start:
        try:
            items = json.loads(raw[start:end + 1])
            if isinstance(items, list):
                out = [str(x).strip() for x in items if isinstance(x, str) and x.strip()]
        except ValueError:
            pass
    if not out:
        out = [line.strip(" -·•1234567890.、\"'") for line in raw.splitlines() if line.strip()]
    return [q for q in out if len(q) >= 2][:3] or [question]


def _prefer_malaysia(url: str) -> int:
    low = url.lower()
    if "monash.edu.my" in low or "/malaysia" in low:
        return 0
    if "/policy-bank" in low:
        return 1
    return 2


_ASKS_AU = re.compile(r"澳洲|澳大利亚|墨尔本|clayton|caulfield|australia|coe|oshc", re.I)
_MD_HEADING = re.compile(r"(?m)^#{1,6}\s+")
_TAVILY_MIN_SCORE = 0.45


def _is_malaysia_or_global_url(url: str | None) -> bool:
    low = (url or "").lower()
    return any(p in low for p in ("monash.edu.my", "/malaysia", "/policy-bank"))


def _url_in_domains(url: str, domains: list[str]) -> bool:
    if not domains:
        return True
    host = (urlparse(url).hostname or "").lower()
    return any(host == d.lower() or host.endswith(f".{d.lower()}") for d in domains)


async def searxng_search(http: aiohttp.ClientSession, query: str, *, domains: list[str] | None = None,
                         max_results: int = 4, timeout: float | None = None) -> list[Hit]:
    """Search official Monash websites via a self-hosted SearXNG JSON endpoint (zero API quota)."""
    if not config.SEARXNG_URL:
        return []
    use_domains = config.TAVILY_DOMAINS if domains is None else domains
    scoped_q = query
    if use_domains:
        site_filter = " OR ".join(f"site:{d}" for d in use_domains)
        scoped_q = f"({site_filter}) {query}"
    try:
        async with http.get(
            f"{config.SEARXNG_URL}/search",
            params={"q": scoped_q, "format": "json"},
            timeout=aiohttp.ClientTimeout(total=timeout or config.SEARXNG_TIMEOUT),
        ) as resp:
            if resp.status != 200:
                log.warning("searxng HTTP %s: %s", resp.status, (await resp.text())[:160])
                return []
            data = await resp.json(content_type=None)
    except Exception as exc:
        log.warning("searxng failed: %s", exc)
        return []
    results = [
        r for r in (data.get("results") or [])
        if isinstance(r, dict) and r.get("content") and r.get("url")
        and _url_in_domains(str(r["url"]), use_domains)
    ]
    results.sort(key=lambda r: _prefer_malaysia(str(r["url"])))
    hits: list[Hit] = []
    for idx, r in enumerate(results[:max_results], 1):
        url = str(r["url"]).strip()
        title = str(r.get("title") or url).strip()[:120]
        content = _MD_HEADING.sub("", str(r.get("content") or "")).strip()
        hits.append(Hit(id=-idx, source="hub_guide", ref_id=f"web-{idx}", url=url, title=title,
                        text=f"{title}\n{content}", score=float(r.get("score") or 0.0)))
    return hits


async def tavily_search(http: aiohttp.ClientSession, query: str, *, domains: list[str] | None = None,
                        max_results: int = 4, timeout: float | None = None) -> list[Hit]:
    """Search official Monash websites via Tavily and return Hit objects compatible with rag.ground()."""
    if not config.TAVILY_KEY:
        return []
    body: dict[str, object] = {
        "api_key": config.TAVILY_KEY,
        "query": query,
        "search_depth": "basic",
        "max_results": max_results,
    }
    use_domains = config.TAVILY_DOMAINS if domains is None else domains
    if use_domains:
        body["include_domains"] = use_domains
    try:
        async with http.post(TAVILY_URL, json=body,
                             timeout=aiohttp.ClientTimeout(total=timeout or config.TAVILY_TIMEOUT)) as resp:
            if resp.status != 200:
                log.warning("tavily HTTP %s: %s", resp.status, (await resp.text())[:160])
                return []
            data = await resp.json(content_type=None)
    except Exception as exc:
        log.warning("tavily failed: %s", exc)
        return []
    results = [r for r in (data.get("results") or [])
               if isinstance(r, dict) and r.get("content") and r.get("url")
               and (r.get("score") is None or float(r.get("score") or 0.0) >= _TAVILY_MIN_SCORE)]
    results.sort(key=lambda r: _prefer_malaysia(str(r["url"])))
    hits: list[Hit] = []
    for idx, r in enumerate(results[:max_results], 1):
        url = str(r["url"]).strip()
        title = str(r.get("title") or url).strip()[:120]
        content = _MD_HEADING.sub("", str(r.get("content") or "")).strip()
        hits.append(Hit(id=-idx, source="hub_guide", ref_id=f"web-{idx}", url=url, title=title,
                        text=f"{title}\n{content}", score=float(r.get("score") or 0.0)))
    return hits


async def _quote_from_hits(http: aiohttp.ClientSession, question: str, hits: list[Hit],
                           timeout: float, *, reject_au_only: bool = False) -> tuple[str | None, str, Hit | None]:
    """Run the exact same verbatim quote extraction & verification as rag.py on `hits`."""
    if not hits or not config.LLM_KEY:
        return None, "no hits", None
    try:
        reply = await llm.chat(http, rag.messages(question, hits), timeout=timeout)
    except Exception as exc:
        log.info("websearch quote failed: %s", exc)
        return None, "error", None
    found, why = rag.quotes(reply.text, hits)
    if not found:
        return None, why, None
    if reject_au_only and not _ASKS_AU.search(question):
        # Do not answer Malaysia students with Australia-only web snippets (e.g. monash.edu contact/scam pages).
        if all(rag.campus(hits[n - 1], q) == "au" for n, q in found):
            return None, "au_only", None
    first_hit = hits[found[0][0] - 1]
    return rag.render(found, hits), why, first_hit


async def official_fallback(http: aiohttp.ClientSession | None, kb: KB, rag_inst: Rag | None,
                            question: str, timeout: float = 8.0) -> WebAnswer | None:
    """Layer 2: rewrite query -> re-search local RAG -> SearXNG/Tavily official search -> verbatim quotes."""
    if not http or not config.LLM_KEY or not (config.SEARXNG_URL or config.TAVILY_KEY or config.QUERY_REWRITE):
        return None
    start = time.monotonic()
    queries = await rewrite_queries(http, question, timeout=min(3.5, timeout / 2))
    extra_qs = [q for q in queries if squeeze(q) != squeeze(question)]

    # Step 2a: re-check local RAG chunks with rewritten queries before touching external search.
    if rag_inst is not None and extra_qs:
        seen_ids: set[int] = set()
        merged: list[Hit] = []
        loop = asyncio.get_running_loop()
        for q in extra_qs[:2]:
            for h in await loop.run_in_executor(None, rag_inst.retriever.search, q):
                if h.id not in seen_ids:
                    seen_ids.add(h.id)
                    merged.append(h)
        if merged:
            left = timeout - (time.monotonic() - start)
            if left >= 1.0:
                text, why, first_hit = await _quote_from_hits(http, question, merged[:5], timeout=left)
                if text:
                    cited_qa = int(first_hit.ref_id) if first_hit and first_hit.source == "qa" and first_hit.ref_id.isdigit() else None
                    return WebAnswer(text=text, route="rag_rewrite", detail=f"rewrite {why}",
                                     url=first_hit.url if first_hit else None, cited_qa_id=cited_qa)

    # Step 2b: Official Monash search (self-hosted SearXNG first, Tavily fallback).
    if not (config.SEARXNG_URL or config.TAVILY_KEY):
        return None
    left = timeout - (time.monotonic() - start)
    if left < 1.5:
        return None
    search_q = queries[0]
    engine = "searxng"
    web_hits: list[Hit] = []
    if config.SEARXNG_URL:
        web_hits = await searxng_search(http, search_q, timeout=min(config.SEARXNG_TIMEOUT, left * 0.6))
    if not web_hits and config.TAVILY_KEY:
        left_search = timeout - (time.monotonic() - start)
        if left_search >= 1.5:
            engine = "tavily"
            web_hits = await tavily_search(http, search_q, timeout=min(config.TAVILY_TIMEOUT, left_search * 0.6))
    if not web_hits:
        return None
    left = timeout - (time.monotonic() - start)
    if left < 1.0:
        return None
    text, why, first_hit = await _quote_from_hits(http, question, web_hits, timeout=left, reject_au_only=True)
    if not text:
        return None
    url = first_hit.url if first_hit else None
    auto_src = "auto_web" if _is_malaysia_or_global_url(url) else None
    return WebAnswer(text=text, route="web_rag", detail=f"{engine} {why}", url=url, auto_source=auto_src)


_LIFE_SYS = (
    "你是服务 Monash 大学马来西亚校区（双威 Sunway / 吉隆坡）学生和家长的生活小助手。"
    "用简短、实用的中文回答日常校园生活或马来西亚常识问题，控制在 200 字以内，不要编造学校官方政策、学费金额或签证日期。"
    "如果问题涉及具体学校政策、签证、成绩或你不确定的事实，请只回复：这个我不确定。"
)


async def life_fallback(http: aiohttp.ClientSession | None, question: str,
                        timeout: float = 6.0, context: str = "") -> WebAnswer | None:
    """Layer 3: low-risk life/general AI answer with explicit disclaimer (never runs for high-risk topics)."""
    if not http or not config.AI_LIFE or not config.LLM_KEY or not ai_life_allowed(question, context):
        return None
    try:
        res = await llm.chat(
            http,
            [{"role": "system", "content": _LIFE_SYS}, {"role": "user", "content": question}],
            timeout=timeout,
            max_tokens=320,
        )
    except Exception as exc:
        log.info("life_fallback failed: %s", exc)
        return None
    body = res.text.strip()
    if not body or "这个我不确定" in body or len(body) < 8:
        return None
    return WebAnswer(text=f"{body}\n\n{AI_LIFE_NOTE}", route="ai_life",
                     detail=f"ai_life {res.seconds:.1f}s", auto_source="auto_ai")


# -- auto-KB saving & optimisation/merge proposals -------------------------------------------------

def propose_merges(kb: KB, new_qa_id: int) -> list[int]:
    """If a newly added Q&A is much fuller than an older narrow Q&A on the same topic, queue a
    merge_qa proposal for the owner's nightly 22:00 review (never modifies the older Q&A silently)."""
    row = kb.get_qa(new_qa_id)
    phrases = kb.phrases(new_qa_id) if row else []
    if not row or not phrases:
        return []
    new_ans = row["answer"]
    created: list[int] = []
    for m in kb.match_qa(phrases[0], limit=5):
        if m.id == new_qa_id or m.score < config.QA_WEAK:
            continue
        old = kb.get_qa(m.id)
        if not old:
            continue
        old_ans = old["answer"]
        if len(new_ans) >= len(old_ans) + 20 and len(new_ans) >= 1.5 * max(len(old_ans), 1):
            old_q = (kb.phrases(m.id) or [""])[0]
            reason = f"新问答 #{new_qa_id}「{phrases[0][:24]}」比旧问答 #{m.id}「{old_q[:24]}」更全面，建议把 #{m.id} 的问法合并到 #{new_qa_id} 并删掉旧条目"
            pid = kb.add_proposal("merge_qa", new_qa_id, reason, other_qa_id=m.id)
            if pid:
                created.append(pid)
    return created


def record_auto_learn(kb: KB, question: str, got: WebAnswer,
                      embedder: Embedder | None = None) -> int | None:
    """Save verified Layer 2/3 answers into KB + RAG incrementally, or queue an optimisation proposal
    if an existing Q&A already covers the topic (never silently overwrites owner-taught Q&As)."""
    if not config.AUTO_KB:
        return None
    # Local RAG rewrite succeeded by hitting an existing Q&A -> propose adding the student's phrasing.
    if got.route == "rag_rewrite" and got.cited_qa_id:
        existing_phrases = [squeeze(p) for p in kb.phrases(got.cited_qa_id)]
        if squeeze(question) not in existing_phrases:
            # Checked against the other pairs at 22:00 (Brain.auto_digest), not here: the check takes about a
            # second over a real knowledge base, and a student is waiting for this reply.
            main_q = (kb.phrases(got.cited_qa_id) or [""])[0]
            kb.add_proposal(
                "add_phrase", got.cited_qa_id,
                f"#{got.cited_qa_id}「{main_q[:24]}」建议新增问法「{question[:30]}」",
                phrase=question,
            )
        return None

    if got.auto_source not in ("auto_web", "auto_ai"):
        return None

    top = (kb.match_qa(question, limit=1) or [None])[0]
    if top and top.score >= config.QA_STRONG:
        return None
    if top and top.score >= config.QA_WEAK and got.auto_source == "auto_web":
        old = kb.get_qa(top.id)
        if old and old["source"] == "owner":
            main_q = (kb.phrases(top.id) or [""])[0]
            kb.add_proposal(
                "update_qa", top.id,
                f"官网检索到更完整的资料，建议优化 #{top.id}「{main_q[:24]}」",
                answer=got.text, url=got.url,
            )
            return None

    # Store clean answer text (for auto_ai, always keep AI_LIFE_NOTE inside the stored answer!).
    qa_id = kb.add_qa(question, got.text, got.url, source=got.auto_source)
    chunks.sync_qa_row(kb, qa_id, embedder)
    if got.auto_source == "auto_web":
        propose_merges(kb, qa_id)
    return qa_id
