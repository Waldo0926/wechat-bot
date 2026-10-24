"""The optional RAG answer (wxbot/rag.py, llm.py, Brain.answer) against a fake chat-model server: the model
is never called for real, and the three ways it can go wrong are covered (slow, failing, answering with
nothing cited)."""
import asyncio

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from wxbot import config, hub, llm, rag
from wxbot.brain import Brain
from wxbot.chunks import Chunks, Doc
from wxbot.kb import KB
from wxbot.rag import NOTE, Rag, ground
from wxbot.retrieve import Hit, Retriever

ADMIN, USER, MP_USER = "admin@im.wechat", "stranger@im.wechat", "mp:openid123"
VISA_URL = "https://www.monash.edu.my/visa-renewal"


def hit(i, source="hub_faq", url=None, title="t"):
    return Hit(i, source, str(i), url, title, f"text {i}", 0.0)


def test_ground_lists_the_cited_passages_renumbered():
    hits = [hit(1, url="https://a"), hit(2, "qa", None, "宿舍怎么申请"), hit(3, "article", "https://mp.weixin.qq.com/s/x")]
    text, why = ground("先在 EMGS 交申请[3]，再等邮件[1][3]。还有[9]。", hits)
    assert why == "ok"
    body, sources = text.split("\n\n参考：\n")
    assert body == "先在 EMGS 交申请[1]，再等邮件[2][1]。"        # "还有[9]。" names no passage given
    assert sources.splitlines()[:4] == ["[1] 马莫百科：t", "https://mp.weixin.qq.com/s/x", "[2] 官方 FAQ：t", "https://a"]
    assert sources.endswith(NOTE)
    assert ground("学生问答里写了[2]", hits)[0].startswith("学生问答里写了[1]\n\n参考：\n[1] 问答 #2：宿舍怎么申请")


def test_ground_lists_two_chunks_of_one_page_once_and_puts_citations_before_the_full_stop():
    url = "https://mp.weixin.qq.com/s/visa"
    hits = [hit(1, "article", url, "续签指南"), hit(2, "article", url, "续签指南"), hit(3, url="https://b")]
    text, why = ground("最早提前约3个月提交[1][2]。一学期 18-24 学分。 [3]", hits)
    body, sources = text.split("\n\n参考：\n")
    assert why == "ok" and body == "最早提前约3个月提交[1]。一学期 18-24 学分[2]。"
    assert sources.splitlines()[:4] == ["[1] 马莫百科：续签指南", url, "[2] 官方 FAQ：t", "https://b"]


def test_ground_sends_only_the_sentences_that_name_a_passage():
    hits = [hit(1, url="https://a"), hit(2, url="https://b")]
    text, why = ground("先在 Moodle 上传作业[1]。再交医生证明[2]。老师收到证明后会替你申请特殊考虑。\n"
                       "这样就有记录了。这个我不确定。", hits)
    assert why == "ok" and text.split("\n\n参考：")[0] == "先在 Moodle 上传作业[1]。再交医生证明[2]。"
    assert ground("签证可以网上续签。记得早点办。", hits) == (None, "uncited")
    assert ground("1. 登录 SORS[1]\n2. 交材料\n3. 等 EMGS 批准[2]", hits)[0].startswith("1. 登录 SORS[1]\n3. 等 EMGS 批准[2]\n")


def test_ground_drops_a_reply_with_nothing_cited_or_no_answer():
    hits = [hit(1)]
    assert ground("签证可以在网上续签。", hits) == (None, "uncited")
    assert ground("这个我不确定。", hits) == (None, "unsure")
    assert ground("这个我不确定[1]。", hits) == (None, "unsure")
    assert ground("见【1】", hits)[1] == "ok"
    assert ground("满分是 4.0【1†L9-L12】", hits)[0].startswith("满分是 4.0[1]\n")
    assert ground("", hits) == (None, "unsure")


class FakeLLM:
    def __init__(self):
        self.reply = "签证到期前三个月在 EMGS 网站提交续签[1]。"
        self.delay = 0.0
        self.status = 200
        self.verdict = "1:1"            # what the checking call answers
        self.check_status = 200
        self.requests = []              # the answering calls
        self.checks = []                # the checking calls

    def app(self):
        async def completions(request):
            body = await request.json()
            if body["messages"][0]["content"].startswith("你是核对员"):
                self.checks.append(body)
                if self.check_status != 200:
                    return web.json_response({"error": {"message": "rate limited"}}, status=self.check_status)
                return web.json_response({"choices": [{"message": {"content": self.verdict}}],
                                          "usage": {"prompt_tokens": 200, "completion_tokens": 5}})
            self.requests.append((request.headers.get("Authorization"), body))
            await asyncio.sleep(self.delay)
            if self.status != 200:
                return web.json_response({"error": {"message": "rate limited"}}, status=self.status)
            return web.json_response({"choices": [{"message": {"content": self.reply}}],
                                      "usage": {"prompt_tokens": 300, "completion_tokens": 40}})
        app = web.Application()
        app.router.add_post("/v1/chat/completions", completions)
        return app


@pytest.fixture
def kb(tmp_path, monkeypatch):
    async def no_hub(http, q, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub.guides, "refresh_soon", lambda http: None)
    monkeypatch.setattr(config, "LLM_KEY", "test-key")
    kb = KB(tmp_path / "kb.sqlite")
    kb.add_qa("宿舍怎么申请", "去 Monash Residence 官网申请住宿。")
    Chunks(kb).sync("hub_faq", [Doc("hub_faq", "visa", 0, VISA_URL, "学生签证怎么续签",
                                    "答：签证到期前三个月在 EMGS 网站提交续签申请，带护照。")])
    return kb


def run(kb, llm_server, steps, monkeypatch):
    """Run `steps(brain)` with a Brain whose RAG answer talks to the fake model."""
    async def go():
        async with TestServer(llm_server.app()) as server:
            monkeypatch.setattr(config, "LLM_BASE", f"http://127.0.0.1:{server.port}/v1")
            async with aiohttp.ClientSession() as http:
                brain = Brain(kb, http, {ADMIN}, Rag(kb, http, Retriever(kb)))
                return await steps(brain)
    return asyncio.run(go())


def test_a_question_the_rules_miss_is_answered_from_the_passages_with_sources(kb, monkeypatch):
    fake = FakeLLM()

    async def steps(b):
        return await b.handle(USER, "学生签证怎么续签"), b.kb.db.execute("SELECT route, detail FROM log").fetchone()
    outs, (route, detail) = run(kb, fake, steps, monkeypatch)
    assert [o.to for o in outs] == [USER]           # nothing forwarded to the owner
    text = outs[0].text
    assert text.startswith("签证到期前三个月在 EMGS 网站提交续签[1]。\n\n参考：\n[1] 官方 FAQ：学生签证怎么续签\n" + VISA_URL)
    assert NOTE in text and config.HUB_SITE in text
    assert route == "rag" and detail.startswith("chunks ") and " ok 545t " in detail   # answer 340 + check 205
    assert "1. 签证到期前三个月在 EMGS 网站提交续签[1]。" in fake.checks[0]["messages"][1]["content"]
    auth, body = fake.requests[0]
    assert auth == "Bearer test-key" and body["model"] == "glm-4-flash" and body["temperature"] == 0
    assert "[1] 官方 FAQ《学生签证怎么续签》" in body["messages"][1]["content"]


def test_the_same_question_again_comes_from_the_cache(kb, monkeypatch):
    fake = FakeLLM()

    async def steps(b):
        first = await b.answer("学生签证怎么续签？")
        second = await b.answer("学生签证 怎么续签")
        return first, second
    first, second = run(kb, fake, steps, monkeypatch)
    assert len(fake.requests) == 1
    # Only the Hub search link at the end differs: it is built from the question as typed.
    assert second[0].split("📘")[0] == first[0].split("📘")[0] and second[2].endswith(" cached")


def test_an_answer_cached_before_the_prompt_or_the_check_changed_is_not_reused(kb, monkeypatch):
    fake = FakeLLM()

    async def steps(b):
        await b.answer("学生签证怎么续签")
        monkeypatch.setattr(rag, "SYSTEM", rag.SYSTEM + "\n6. 新规则。")
        await b.answer("学生签证怎么续签")
        monkeypatch.setattr(config, "CHECK_MODEL", "another")
        return await b.answer("学生签证怎么续签")
    reply, route, detail = run(kb, fake, steps, monkeypatch)
    assert len(fake.requests) == 3 and not detail.endswith("cached")


def test_a_slow_model_falls_back_to_the_rules_and_fills_the_cache_for_next_time(kb, monkeypatch):
    fake = FakeLLM()
    fake.delay = 0.6
    monkeypatch.setattr(config, "LLM_TIMEOUT", 0.2)

    async def steps(b):
        outs = await b.handle(USER, "学生签证怎么续签")
        await asyncio.sleep(0.8)            # the call goes on in the background
        later = await b.answer("学生签证怎么续签")
        return outs, later
    outs, later = run(kb, fake, steps, monkeypatch)
    assert {o.to for o in outs} == {USER, ADMIN}      # the usual 待答 forward
    assert "答不上来" in outs[0].text
    detail = kb.db.execute("SELECT detail FROM log WHERE route='miss'").fetchone()[0]
    assert "rag chunks" in detail and "timeout" in detail
    assert later[1] == "rag" and later[2].endswith("cached") and len(fake.requests) == 1


def test_an_uncited_reply_is_not_shown(kb, monkeypatch):
    fake = FakeLLM()
    fake.reply = "签证一般可以在网上续签，记得早点办。"

    async def steps(b):
        return await b.answer("学生签证怎么续签")
    reply, route, detail = run(kb, fake, steps, monkeypatch)
    assert reply is None and route == "miss" and "uncited" in detail


def test_a_failing_model_is_not_cached(kb, monkeypatch):
    fake = FakeLLM()
    fake.status = 429

    async def steps(b):
        first = await b.answer("学生签证怎么续签")
        fake.status = 200
        second = await b.answer("学生签证怎么续签")
        return first, second
    first, second = run(kb, fake, steps, monkeypatch)
    assert first[0] is None and "error" in first[2]
    assert second[1] == "rag" and len(fake.requests) == 2


def test_a_strong_taught_answer_and_a_unit_question_never_call_the_model(kb, monkeypatch):
    fake = FakeLLM()

    async def steps(b):
        return await b.answer("宿舍怎么申请"), await b.answer("FIT2004 学生签证怎么续签")
    (qa_reply, qa_route, _), (_, unit_route, _) = run(kb, fake, steps, monkeypatch)
    assert qa_route == "qa" and "Monash Residence" in qa_reply
    assert unit_route == "miss" and fake.requests == []


def test_a_weak_rule_answer_on_the_public_account_only_waits_for_the_reply_budget(kb, monkeypatch):
    from wxbot import brain as brain_mod
    kb.add_qa("签证续签要等多久才能拿到新签证", "大约两到四周。")
    fake = FakeLLM()
    fake.delay = 1.0
    monkeypatch.setattr(brain_mod, "MP_BUDGET_S", 0.7)

    async def steps(b):
        return await b.answer("签证续签", brain_mod.MP_BUDGET_S), await b.answer("签证续签")
    (mp_reply, mp_route, mp_detail), (reply, route, _) = run(kb, fake, steps, monkeypatch)
    assert mp_route == "qa" and "你问的是不是" in mp_reply and "timeout" in mp_detail
    assert route == "rag"                   # elsewhere it may wait for the model (and the cache has it now)


def test_a_weak_rule_answer_is_withheld_when_the_model_finds_no_answer_in_the_passages(kb, monkeypatch):
    kb.add_qa("签证续签要等多久才能拿到新签证", "大约两到四周。")
    fake = FakeLLM()
    fake.reply = "这个我不确定。"

    async def steps(b):
        outs = await b.handle(USER, "签证续签")
        again = await b.answer("签证续签")          # from the cache: still withheld
        fake.status = 500
        failing = await b.answer("签证续签 要多久")    # a failing model still falls back to the rules
        return outs, again, failing
    outs, again, failing = run(kb, fake, steps, monkeypatch)
    assert {o.to for o in outs} == {USER, ADMIN} and "答不上来" in outs[0].text   # the usual 待答 forward
    route, detail = kb.db.execute("SELECT route, detail FROM log").fetchone()
    assert route == "miss" and "(weak)" in detail and "unsure" in detail
    assert again[0] is None and again[2].endswith("cached")
    assert failing[1] == "qa" and "你问的是不是" in failing[0] and "error" in failing[2]


def test_the_check_cuts_sentences_the_passages_do_not_support(kb, monkeypatch):
    fake = FakeLLM()
    fake.reply = "签证到期前三个月在 EMGS 网站提交续签[1]。老师会替你申请延期[1]。"
    fake.verdict = "1:1\n2:0"
    monkeypatch.setattr(config, "CHECK_MODEL", "checker")
    monkeypatch.setattr(config, "CHECK_EXTRA", '{"reasoning_effort": "none"}')

    async def steps(b):
        return await b.answer("学生签证怎么续签")
    reply, route, detail = run(kb, fake, steps, monkeypatch)
    assert route == "rag" and "ok cut 1" in detail
    assert reply.startswith("签证到期前三个月在 EMGS 网站提交续签[1]。\n\n参考：") and "老师" not in reply
    assert fake.checks[0]["model"] == "checker" and fake.checks[0]["reasoning_effort"] == "none"


def test_a_reply_with_nothing_supported_goes_to_the_owner(kb, monkeypatch):
    kb.add_qa("签证续签要等多久才能拿到新签证", "大约两到四周。")
    fake = FakeLLM()
    fake.verdict = "1:0"

    async def steps(b):
        return await b.handle(USER, "签证续签"), await b.answer("签证续签")
    outs, again = run(kb, fake, steps, monkeypatch)
    assert {o.to for o in outs} == {USER, ADMIN}       # the weak rule answer is withheld too
    assert again[0] is None and " unsupported 545t " in again[2] and again[2].endswith("cached")


def test_an_unchecked_reply_is_never_sent_nor_cached(kb, monkeypatch):
    fake = FakeLLM()
    fake.check_status = 429
    fake.verdict = "我觉得都对"                          # and an unreadable verdict counts as a no

    async def steps(b):
        first = await b.answer("学生签证怎么续签")
        fake.check_status = 200
        return first, await b.answer("学生签证怎么续签")
    first, second = run(kb, fake, steps, monkeypatch)
    assert first[0] is None and "check error" in first[2]
    assert second[0] is None and "unsupported" in second[2] and len(fake.requests) == 2


def test_llm_chat_strips_thinking_and_sends_extra_fields(monkeypatch):
    fake = FakeLLM()
    fake.reply = "<think>let me see</think>\n答案[1]"
    monkeypatch.setattr(config, "LLM_KEY", "k")
    monkeypatch.setattr(config, "LLM_EXTRA", '{"reasoning_effort": "none"}')

    async def go():
        async with TestServer(fake.app()) as server:
            monkeypatch.setattr(config, "LLM_BASE", f"http://127.0.0.1:{server.port}/v1")
            async with aiohttp.ClientSession() as http:
                return await llm.chat(http, [{"role": "user", "content": "hi"}], timeout=2)
    reply = asyncio.run(go())
    assert reply.text == "答案[1]" and reply.prompt_tokens == 300
    assert fake.requests[0][1]["reasoning_effort"] == "none"


def test_make_needs_the_switch_a_key_and_an_index(tmp_path, monkeypatch):
    kb = KB(tmp_path / "kb.sqlite")
    monkeypatch.setattr(config, "RAG", False)
    monkeypatch.setattr(config, "LLM_KEY", "k")
    assert rag.make(kb, None) is None
    assert rag.make(kb, None, force=True) is None            # no index yet
    Chunks(kb).sync("qa", [Doc("qa", "1", 0, None, "q", "问：q\n答：a")])
    monkeypatch.setattr("wxbot.embed.load", lambda name=None: None)
    assert isinstance(rag.make(kb, None, force=True), Rag)
    monkeypatch.setattr(config, "LLM_KEY", "")
    assert rag.make(kb, None, force=True) is None
