import asyncio

import pytest
from aiohttp import web as aioweb
from aiohttp.test_utils import TestClient, TestServer

from wxbot import config, hub, web
from wxbot.brain import Brain, ask_owner_tail
from wxbot.kb import KB

SECRET = "s3cret"
AUTH = {"Authorization": f"Bearer {SECRET}"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    async def no_hub(http, q, timeout=3.0):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    kb = KB(tmp_path / "kb.sqlite")
    brain = Brain(kb, http=None, admins=set())
    return kb, brain, web.WebAPI(brain, kb, secret=SECRET)


def run(api, coro_fn):
    async def go():
        app = aioweb.Application()
        api.install(app)
        async with TestClient(TestServer(app)) as c:
            return await coro_fn(c)
    return asyncio.run(go())


def ask(question, visitor="v1", headers=AUTH):
    async def go(c):
        r = await c.post("/web/ask", json={"question": question, "visitor": visitor}, headers=headers)
        return r.status, (await r.json() if r.content_type == "application/json" else None)
    return go


def test_a_taught_answer_comes_back_without_the_wechat_lines(env):
    kb, _, api = env
    kb.add_qa("怎么进群", "加微信 MonashGuide，备注马莫进群")
    status, body = run(api, ask("怎么进群"))
    assert status == 200 and body["route"] == "qa"
    assert "MonashGuide" in body["reply"]
    assert web.MORE_ON_HUB not in body["reply"] and "「人工」" not in body["reply"]


def test_a_miss_is_not_forwarded_to_the_owner(env):
    kb, _, api = env
    status, body = run(api, ask("食堂哪家好吃"))
    assert (status, body) == (200, {"route": "miss", "reply": None})
    assert kb.open_pending() == []


def test_who_are_you_is_left_to_the_panel(env):
    _, _, api = env
    assert run(api, ask("你好"))[1] == {"route": "intro", "reply": None}
    assert run(api, ask("你是谁"))[1] == {"route": "intro", "reply": None}


def test_thanks_gets_a_short_line(env):
    _, _, api = env
    status, body = run(api, ask("好的谢谢学长"))
    assert status == 200 and body["route"] == "chat" and "不客气" in body["reply"]


def test_wrong_or_missing_token_is_refused(env):
    _, _, api = env
    assert run(api, ask("怎么进群", headers={"Authorization": "Bearer nope"}))[0] == 401
    assert run(api, ask("怎么进群", headers={}))[0] == 401


def test_empty_question_or_visitor_is_a_bad_request(env):
    _, _, api = env
    assert run(api, ask("  "))[0] == 400
    assert run(api, ask("怎么进群", visitor=""))[0] == 400


def test_the_route_is_off_without_a_secret(env):
    kb, brain, _ = env
    assert run(web.WebAPI(brain, kb, secret=""), ask("怎么进群"))[0] == 404


def test_one_visitor_is_rate_limited(env):
    _, _, api = env

    async def many(c):
        codes = []
        for _ in range(10):
            r = await c.post("/web/ask", json={"question": "食堂哪家好吃", "visitor": "busy"}, headers=AUTH)
            codes.append(r.status)
        return codes
    codes = run(api, many)
    assert codes[:8] == [200] * 8 and 429 in codes[8:]


def test_the_log_holds_a_hash_not_the_visitor_id(env):
    kb, _, api = env
    run(api, ask("食堂哪家好吃", visitor="browser-key-123"))
    users = [row[0] for row in kb.db.execute("SELECT user_id FROM log")]
    assert users and all(u.startswith(web.PREFIX) and "browser-key-123" not in u for u in users)


def test_a_slow_answer_times_out_as_a_miss(env, monkeypatch):
    _, brain, api = env
    monkeypatch.setattr(config, "WEB_TIMEOUT", 0.05)

    async def slow(question, budget_s=None):
        await asyncio.sleep(1)
        return "too late", "qa", ""
    monkeypatch.setattr(brain, "answer", slow)
    assert run(api, ask("怎么进群"))[1] == {"route": "timeout", "reply": None}


def test_for_web_drops_only_the_wechat_lines():
    text = "答案\n🔗 https://x\n📘 Monash Hub 上查看更多：https://h/search?q=1" + ask_owner_tail()
    assert web.for_web(text) == "答案\n🔗 https://x"


def send(**body):
    async def go(c):
        r = await c.post("/web/ask", json={"visitor": "v1", **body}, headers=AUTH)
        return r.status, await r.json()
    return go


def test_a_miss_goes_to_the_owner_when_the_caller_asks_for_it(env):
    kb, brain, api = env
    brain.admins.add("boss@im.wechat")
    status, body = run(api, send(question="马来西亚校区的健身房怎么办卡", forward=True))
    assert (status, body) == (200, {"route": "forwarded", "reply": None})
    [pending] = kb.open_pending()
    assert pending["user_id"] == web.visitor_id("v1")
    [note] = brain.due_notes(now=pending["created_at"] + config.PENDING_QUIET_S + 1)
    assert "网站/App 访客" in note.text and "健身房" in note.text


def test_the_same_question_is_forwarded_once(env):
    kb, _, api = env
    for _ in range(2):
        assert run(api, send(question="马来西亚校区的健身房怎么办卡", forward=True))[1]["route"] == "forwarded"
    assert len(kb.open_pending()) == 1


def test_remarks_are_not_forwarded_from_the_web(env):
    kb, _, api = env
    for remark in ("哈哈哈哈", "我好累"):
        assert run(api, send(question=remark, forward=True))[1]["route"] != "forwarded"
    assert kb.open_pending() == []


def test_close_together_web_questions_reach_the_owner_as_one_list(env):
    kb, brain, api = env
    brain.admins.add("boss@im.wechat")
    run(api, send(question="马来西亚校区的健身房怎么办卡", forward=True))
    first = kb.open_pending()[0]["created_at"] + config.PENDING_QUIET_S + 1
    assert len(brain.due_notes(now=first)) == 1

    run(api, send(question="宿舍的洗衣机怎么付钱", visitor="v2", forward=True))
    run(api, send(question="校医院周末开不开门诊挂号", visitor="v3", forward=True))
    assert brain.due_notes(now=first + 100) == []
    [digest] = brain.due_notes(now=first + config.WEB_NOTE_GAP_S)
    assert "有 2 个问题" in digest.text and "洗衣机" in digest.text and "挂号" in digest.text
    assert brain.due_notes(now=first + 3 * config.WEB_NOTE_GAP_S) == []


def test_the_owners_answer_waits_for_the_same_visitor(env):
    kb, brain, api = env
    brain.admins.add("boss@im.wechat")
    run(api, send(question="马来西亚校区的健身房怎么办卡", forward=True))
    [pending] = kb.open_pending()
    assert run(api, send(replies=True))[1] == {"replies": [], "waiting": True}

    outs = asyncio.run(brain.handle("boss@im.wechat", f"答 {pending['id']} 去 Sports Centre 前台办"))
    assert "下次打开提问时会看到" in outs[0].text
    for o in outs:
        if o.to.startswith(web.PREFIX):
            kb.queue_outbox(o.to, o.text)

    for _ in range(2):
        body = run(api, send(replies=True))[1]
        assert not body["waiting"] and len(body["replies"]) == 1
        assert "Sports Centre" in body["replies"][0]["text"]
    assert run(api, send(replies=True, visitor="v2"))[1]["replies"] == []


def test_asking_for_a_person_is_understood():
    from wxbot.brain import human_request
    assert human_request("转人工") == "" and human_request("我要找真人客服") == "" and human_request("转作者吧") == ""
    assert human_request("转人工 宿舍怎么申请") == "宿舍怎么申请"
    for other in ("人工智能专业怎么样", "学长", "学长好", "怎么找学长带"):
        assert human_request(other) is None


def test_a_bare_request_for_a_person_asks_for_the_question_first(env):
    kb, _, api = env
    body = run(api, send(question="转人工", forward=True))[1]
    assert body["route"] == "human" and "转人工" in body["reply"] and kb.open_pending() == []


def test_a_request_for_a_person_is_forwarded_without_looking_anything_up(env):
    kb, _, api = env
    kb.add_qa("怎么进群", "加微信 MonashGuide")
    assert run(api, send(question="转人工 怎么进群", forward=False))[1]["route"] == "forwarded"
    assert run(api, send(question="我的学分减免被拒了", human=True))[1]["route"] == "forwarded"
    assert [p["question"] for p in kb.open_pending()] == ["怎么进群", "我的学分减免被拒了"]


def test_the_question_after_a_bare_request_goes_to_the_owner_in_wechat(env):
    kb, brain, _ = env
    brain.admins.add("boss@im.wechat")
    kb.add_qa("怎么进群", "加微信 MonashGuide")
    asyncio.run(brain.handle("mp:u1", "转人工"))
    outs = asyncio.run(brain.handle("mp:u1", "怎么进群"))
    assert "已经转给" in outs[0].text and [p["question"] for p in kb.open_pending()] == ["怎么进群"]


def test_a_press_on_not_solved_is_told_apart_from_a_typed_request(env):
    """「没解决？转给作者」 under an answer sends the same question again with human: true."""
    kb, _, api = env
    kb.add_qa("怎么进群", "加微信 MonashGuide，备注马莫进群")

    async def go(c):
        for body in ({"question": "怎么进群"}, {"question": "怎么进群", "human": True}, {"question": "转人工 宿舍怎么申请"}):
            await c.post("/web/ask", json={"visitor": "v1", "forward": True, **body}, headers=AUTH)
    run(api, go)
    rows = [tuple(r) for r in kb.db.execute("SELECT question, detail FROM log WHERE route='human' ORDER BY id")]
    assert rows == [("怎么进群", "after qa"), ("宿舍怎么申请", "")]
