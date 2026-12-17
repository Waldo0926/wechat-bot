"""Risk-tiered fallback (query rewrite, Tavily official search, AI life fallback), auto-KB learning,
merge/optimisation proposals, and nightly 22:00 digest."""
import asyncio
import json
import time

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from wxbot import bot, config, hub, llm, rag, websearch
from wxbot.brain import Brain
from wxbot.chunks import Chunks, Doc
from wxbot.kb import KB
from wxbot.retrieve import Retriever

ADMIN, USER = "admin@im.wechat", "mp:student_x"


def test_risk_classification():
    for high in ("学生签证怎么续签", "FIT2102 有期末考试吗", "怎么申请休学", "学费怎么退",
                 "special consideration 怎么申请", "挂科了会劝退吗", "图书馆怎么预约"):
        assert websearch.is_high_risk(high), high
    for low in ("马来西亚用什么转换插头", "吉隆坡天气怎么样要带什么衣服", "大马办什么手机卡划算",
                "Sunway Pyramid 附近有什么好吃的", "在马来西亚打车用 Grab 方便吗"):
        assert not websearch.is_high_risk(low), low


def test_existing_kb_always_runs_before_web_search(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "TAVILY_KEY", "tvly-fake")
    monkeypatch.setattr(config, "LLM_KEY", "llm-fake")
    monkeypatch.setattr(config, "AI_LIFE", True)

    async def fail_if_called(*a, **kw):
        raise AssertionError("External search / LLM must not run when existing KB matches")
    monkeypatch.setattr(websearch, "official_fallback", fail_if_called)
    monkeypatch.setattr(websearch, "life_fallback", fail_if_called)

    kb = KB(tmp_path / "kb.sqlite")
    kb.add_qa("马来西亚用什么转换插头", "英标三脚插头（我手写的答案）")
    b = Brain(kb, http=object(), admins={ADMIN})
    out = asyncio.run(b.handle(USER, "马来西亚用什么转换插头"))
    assert "我手写的答案" in out[0].text
    assert kb.count("qa") == 1


def test_query_rewrite_hits_local_rag_and_queues_phrase_proposal(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "LLM_KEY", "llm-fake")
    monkeypatch.setattr(config, "QUERY_REWRITE", True)
    monkeypatch.setattr(config, "AUTO_KB", True)

    kb = KB(tmp_path / "kb.sqlite")
    qa_id = kb.add_qa("怎么申请 intermission 休学", "申请 intermission 需要登录 WES 提交休学申请表并等待学院审批。")
    Chunks(kb).sync("qa", [Doc("qa", str(qa_id), 0, "https://www.monash.edu.my/intermission",
                               "怎么申请 intermission 休学",
                               "问：怎么申请 intermission 休学\n答：申请 intermission 需要登录 WES 提交休学申请表并等待学院审批。")])
    r = rag.Rag(kb, http=object(), retriever=Retriever(kb, None), cache=False)

    # First call: rewrite query -> returns ["intermission 休学"]; second call: verbatim quote from chunk [1].
    calls = [
        json.dumps(["intermission 休学"]),
        "[1] 申请 intermission 需要登录 WES 提交休学申请表并等待学院审批。",
    ]

    async def fake_chat(http, messages, **kw):
        return llm.Reply(calls.pop(0), 10, 10, 0.1)
    monkeypatch.setattr(llm, "chat", fake_chat)

    b = Brain(kb, http=object(), admins={ADMIN}, rag=r)
    outs = asyncio.run(b.handle(USER, "我下学期不想读了先停半年怎么弄"))
    assert "登录 WES 提交休学申请表" in outs[0].text
    assert not kb.open_pending()

    # An add_phrase proposal was queued without silently altering the owner's Q&A.
    props = kb.open_proposals()
    assert len(props) == 1 and props[0]["kind"] == "add_phrase" and props[0]["qa_id"] == qa_id
    assert len(kb.phrases(qa_id)) == 1

    # Admin approves P1 -> phrase is added and synced to chunk index.
    res = asyncio.run(b.handle(ADMIN, f"采纳 P{props[0]['id']}"))[0].text
    assert "已给" in res
    assert "我下学期不想读了先停半年怎么弄" in kb.phrases(qa_id)
    assert not kb.open_proposals()


def test_tavily_official_search_verifies_quotes_and_auto_saves_to_kb_and_rag(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "LLM_KEY", "llm-fake")
    monkeypatch.setattr(config, "TAVILY_KEY", "tvly-fake")
    monkeypatch.setattr(config, "AUTO_KB", True)

    seen_payloads = []

    async def fake_tavily(request):
        seen_payloads.append(await request.json())
        return web.json_response({"results": [
            {"url": "https://www.monash.edu/students/admin/enrolments/intermit",
             "title": "Intermission AU",
             "content": "Australian students must check CoE changes before intermission.", "score": 0.9},
            {"url": "https://www.monash.edu.my/student-services/intermission",
             "title": "Monash Malaysia Intermission",
             "content": "马来西亚校区学生可以在截止日期前通过在线表格申请最多两个学期的休学。", "score": 0.8},
        ]})

    app = web.Application()
    app.router.add_post("/search", fake_tavily)

    async def go():
        async with TestServer(app) as srv, aiohttp.ClientSession() as http:
            monkeypatch.setattr(websearch, "TAVILY_URL", f"http://127.0.0.1:{srv.port}/search")
            kb = KB(tmp_path / "kb.sqlite")
            # Build an initial chunk index so incremental sync_qa_row runs.
            Chunks(kb).sync("article", [Doc("article", "1", 0, "https://mp.weixin.qq.com/s/1", "测试文章", "无关内容")])

            # 1) Verified verbatim quote succeeds and monash.edu.my is ranked #1 ahead of monash.edu!
            replies = [
                json.dumps(["Monash Malaysia intermission"]),
                "[1] 马来西亚校区学生可以在截止日期前通过在线表格申请最多两个学期的休学。",
            ]

            async def fake_chat(h, messages, **kw):
                return llm.Reply(replies.pop(0), 10, 10, 0.1)
            monkeypatch.setattr(llm, "chat", fake_chat)

            b = Brain(kb, http=http, admins={ADMIN})
            outs = await b.handle(USER, "怎么申请休学停读两个学期")
            assert "在线表格申请最多两个学期的休学" in outs[0].text
            assert "monash.edu.my/student-services/intermission" in outs[0].text
            assert seen_payloads[0]["include_domains"] == ["monash.edu.my", "monash.edu"]
            assert not kb.open_pending()

            # Auto-saved into KB (source=auto_web) AND incrementally synced into chunk table!
            auto_rows = kb.auto_qa_since(time.time() - 60)
            assert len(auto_rows) == 1 and auto_rows[0]["source"] == "auto_web"
            assert Chunks(kb).count("qa") == 1

            # 2) Hallucinated quote on a high-risk question is REJECTED -> falls back to forwarding to owner!
            replies2 = [
                json.dumps(["Monash Malaysia refund policy"]),
                "[1] 这个句子根本不在官网原文里，是模型自己编的。",
            ]

            async def fake_chat2(h, messages, **kw):
                return llm.Reply(replies2.pop(0), 10, 10, 0.1)
            monkeypatch.setattr(llm, "chat", fake_chat2)

            outs2 = await b.handle(USER, "学费交错了能不能全额退款")
            assert config.OWNER_NAME in outs2[0].text
            assert len(kb.open_pending()) == 1

    asyncio.run(go())


def test_low_risk_life_ai_fallback_and_high_risk_never_uses_life_ai(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "LLM_KEY", "llm-fake")
    monkeypatch.setattr(config, "AI_LIFE", True)
    monkeypatch.setattr(config, "AUTO_KB", True)

    calls = []

    async def fake_chat(http, messages, **kw):
        calls.append(messages[-1]["content"])
        return llm.Reply("马来西亚使用英标三脚扁插头（Type G），电压 240V，带国内电器需要准备英标转换插头。", 10, 20, 0.2)
    monkeypatch.setattr(llm, "chat", fake_chat)

    kb = KB(tmp_path / "kb.sqlite")
    b = Brain(kb, http=object(), admins={ADMIN})

    # Low-risk life question -> answered by AI with disclaimer, NOT auto-forwarded to owner.
    out = asyncio.run(b.handle(USER, "马来西亚用什么转换插头"))[0].text
    assert "英标三脚扁插头" in out and websearch.AI_LIFE_NOTE in out and "回复「人工」" in out
    assert not kb.open_pending()
    assert len(calls) == 1

    # Second student asking the same question hits the auto_ai KB row directly (no second LLM call)
    # and still sees the AI disclaimer!
    out2 = asyncio.run(b.handle("mp:student_2", "马来西亚用什么转换插头"))[0].text
    assert "英标三脚扁插头" in out2 and websearch.AI_LIFE_NOTE in out2 and "回复「人工」" in out2
    assert len(calls) == 1

    # High-risk question NEVER uses life_fallback -> forwards to owner!
    out3 = asyncio.run(b.handle(USER, "签证快过期了来不及续签怎么办"))[0].text
    assert config.OWNER_NAME in out3 and websearch.AI_LIFE_NOTE not in out3
    assert len(kb.open_pending()) == 1
    assert len(calls) == 1


def test_broader_qa_queues_merge_proposal_and_nightly_digest(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "AUTO_KB", True)

    kb = KB(tmp_path / "kb.sqlite")
    b = Brain(kb, http=None, admins={ADMIN})

    # Old narrow Q&A
    asyncio.run(b.handle(ADMIN, "教 宿舍能带电饭煲吗 | 房间不能用，去公共厨房"))
    # Later broader, fuller Q&A on the same topic
    asyncio.run(b.handle(
        ADMIN,
        "教 宿舍能带电饭煲和电器吗 | 公寓房间内禁止使用电饭煲、电磁炉等大功率烹饪电器，做饭请使用公共厨房，吹风机和台灯一般可以带，具体以入住手册为准。",
    ))

    # Merge proposal queued; old #1 is untouched until approved!
    assert kb.count("qa") == 2
    props = kb.open_proposals()
    assert len(props) == 1 and props[0]["kind"] == "merge_qa"
    assert props[0]["qa_id"] == 2 and props[0]["other_qa_id"] == 1

    # Also add one auto_ai Q&A to verify the nightly 22:00 digest combines both sections.
    kb.add_qa("马来西亚用什么转换插头", f"英标三脚插头。\n\n{websearch.AI_LIFE_NOTE}", source="auto_ai")
    digest = b.auto_digest(time.time() - 60)
    assert "今日知识库动态" in digest and "AI 生活参考" in digest and f"P{props[0]['id']}" in digest and "合并问答" in digest

    # Approve merge -> #1 phrases folded into #2, #1 deleted; 撤销 restores #1!
    res = asyncio.run(b.handle(ADMIN, f"采纳 P{props[0]['id']}"))[0].text
    assert "已把 #1 的问法合并到 #2" in res
    assert kb.get_qa(1) is None and "宿舍能带电饭煲吗" in kb.phrases(2)
    assert "已恢复" in asyncio.run(b.handle(ADMIN, "撤销"))[0].text
    assert kb.count("qa") == 3


def test_auto_digest_schedule_timing():
    # Build timestamps in local time for 21:59, 22:00, 22:30, and next day 22:05.
    base = time.mktime((2026, 11, 27, 21, 59, 0, 0, 0, -1))
    at_22 = time.mktime((2026, 11, 27, 22, 0, 0, 0, 0, -1))
    at_2230 = time.mktime((2026, 11, 27, 22, 30, 0, 0, 0, -1))
    next_22 = time.mktime((2026, 11, 28, 22, 5, 0, 0, 0, -1))
    assert not bot.auto_digest_due(base, "", hour=22)
    assert bot.auto_digest_due(at_22, "", hour=22)
    assert not bot.auto_digest_due(at_2230, str(int(at_22)), hour=22)
    assert bot.auto_digest_due(next_22, str(int(at_22)), hour=22)


def test_au_only_tavily_snippet_is_rejected_for_malaysia_question(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "LLM_KEY", "llm-fake")
    monkeypatch.setattr(config, "TAVILY_KEY", "tvly-fake")
    monkeypatch.setattr(config, "AUTO_KB", True)

    async def fake_tavily(request):
        return web.json_response({"results": [
            {"url": "https://www.monash.edu/esolutions/contact",
             "title": "Contact eSolutions",
             "content": "## Protect yourself from scams\nIf you can't reach us by phone, submit an online form.",
             "score": 0.7},
        ]})

    app = web.Application()
    app.router.add_post("/search", fake_tavily)

    async def go():
        async with TestServer(app) as srv, aiohttp.ClientSession() as http:
            monkeypatch.setattr(websearch, "TAVILY_URL", f"http://127.0.0.1:{srv.port}/search")
            replies = [
                json.dumps(["Monash ticket response time"]),
                "[1] If you can't reach us by phone, submit an online form.",
            ]

            async def fake_chat(h, messages, **kw):
                return llm.Reply(replies.pop(0), 10, 10, 0.1)
            monkeypatch.setattr(llm, "chat", fake_chat)

            kb = KB(tmp_path / "kb.sqlite")
            b = Brain(kb, http=http, admins={ADMIN})
            outs = await b.handle(USER, "这个工单等了一周还没消息正常吗")
            # AU-only contact page must NOT be sent or auto-saved; high-risk question forwards to owner.
            assert config.OWNER_NAME in outs[0].text
            assert not kb.auto_qa_since(0)
            assert not kb.open_proposals()

    asyncio.run(go())


def test_llm_chat_falls_back_to_secondary_endpoint_on_429(monkeypatch):
    calls: list[tuple[str, dict]] = []

    async def primary_429(request):
        calls.append(("primary", await request.json()))
        return web.Response(status=429, text="rate limited", headers={"retry-after": "15"})

    async def fallback_ok(request):
        calls.append(("fallback", await request.json()))
        return web.json_response({
            "choices": [{"message": {"content": "fallback answer"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
        })

    app = web.Application()
    app.router.add_post("/primary/chat/completions", primary_429)
    app.router.add_post("/fallback/chat/completions", fallback_ok)

    async def go():
        async with TestServer(app) as srv, aiohttp.ClientSession() as http:
            monkeypatch.setattr(config, "LLM_BASE", f"http://127.0.0.1:{srv.port}/primary")
            monkeypatch.setattr(config, "LLM_KEY", "primary-key")
            monkeypatch.setattr(config, "LLM_MODEL", "glm-4-flash")
            monkeypatch.setattr(config, "LLM_EXTRA", "")
            monkeypatch.setattr(config, "LLM_FALLBACK_BASE", f"http://127.0.0.1:{srv.port}/fallback")
            monkeypatch.setattr(config, "LLM_FALLBACK_KEY", "ollama")
            monkeypatch.setattr(config, "LLM_FALLBACK_MODEL", "gemma4:26b")
            monkeypatch.setattr(config, "LLM_FALLBACK_EXTRA", '{"reasoning_effort": "none"}')

            reply = await llm.chat(http, [{"role": "user", "content": "hi"}], timeout=5.0)
            assert reply.text == "fallback answer"
            assert [name for name, _ in calls] == ["primary", "fallback"]
            assert calls[1][1]["model"] == "gemma4:26b"
            assert calls[1][1]["reasoning_effort"] == "none"

    asyncio.run(go())


def test_searxng_search_filters_domains_and_works_without_tavily(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "LLM_KEY", "llm-fake")
    monkeypatch.setattr(config, "TAVILY_KEY", "")
    monkeypatch.setattr(config, "AUTO_KB", True)

    async def fake_searxng(request):
        assert request.query.get("format") == "json"
        assert "site:monash.edu.my" in (request.query.get("q") or "")
        return web.json_response({"results": [
            {"url": "https://evil-spam.example.com/monash",
             "title": "Spam",
             "content": "Fake third-party content that must be filtered out."},
            {"url": "https://www.monash.edu.my/student-services/student-pass-renewal",
             "title": "Student Pass Renewal",
             "content": "You must submit your renewal application at least 3 months before expiry."},
        ]})

    app = web.Application()
    app.router.add_get("/search", fake_searxng)

    async def go():
        async with TestServer(app) as srv, aiohttp.ClientSession() as http:
            monkeypatch.setattr(config, "SEARXNG_URL", f"http://127.0.0.1:{srv.port}")
            replies = [
                json.dumps(["Monash Malaysia student pass renewal"]),
                "[1] You must submit your renewal application at least 3 months before expiry.",
            ]

            async def fake_chat(h, messages, **kw):
                return llm.Reply(replies.pop(0), 10, 10, 0.1)
            monkeypatch.setattr(llm, "chat", fake_chat)

            kb = KB(tmp_path / "kb.sqlite")
            b = Brain(kb, http=http, admins={ADMIN})
            outs = await b.handle(USER, "马校学生签提前多久续签")
            assert "at least 3 months before expiry" in outs[0].text
            assert "monash.edu.my" in outs[0].text
            assert "evil-spam.example.com" not in outs[0].text

    asyncio.run(go())


def test_layer2_and_layer3_enforce_remaining_budget(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "QUERY_REWRITE", True)
    monkeypatch.setattr(config, "AI_LIFE", True)
    monkeypatch.setattr(config, "LLM_TIMEOUT", 8.0)

    seen_timeouts: list[tuple[str, float]] = []

    async def fake_official(http, kb, rag_inst, question, timeout=8.0):
        seen_timeouts.append(("l2", timeout))
        return None

    async def fake_life(http, question, timeout=6.0, context=""):
        seen_timeouts.append(("l3", timeout))
        return None

    monkeypatch.setattr(websearch, "official_fallback", fake_official)
    monkeypatch.setattr(websearch, "life_fallback", fake_life)

    b = Brain(KB(tmp_path / "kb.sqlite"), http=object(), admins={ADMIN})
    # Insufficient budget (< 1.0 s for L2, < 0.8 s for L3) skips both without calling 8 s defaults.
    asyncio.run(b.answer("马来西亚转换插头", budget_s=0.5))
    assert seen_timeouts == []

    # With a 3.0 s budget, both layers receive timeouts bounded by <= 3.0 s instead of config.LLM_TIMEOUT (8.0 s).
    asyncio.run(b.answer("马来西亚转换插头", budget_s=3.0))
    assert [name for name, _ in seen_timeouts] == ["l2", "l3"]
    assert all(0.8 <= t <= 3.0 for _, t in seen_timeouts)


