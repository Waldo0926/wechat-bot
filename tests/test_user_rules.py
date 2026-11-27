"""Per-user no_forward (不转) and muted (拉黑) rules across Brain, 公众号, PCWeChat and iLink."""
import asyncio
import time
import xml.etree.ElementTree as ET

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from wxbot import bot, brain as brain_mod, config, hub, mp, pcwx
from wxbot.brain import Brain
from wxbot.kb import KB, person_key

ADMIN = "admin@im.wechat"
RUDE = "mp:rude_openid_123"
NORMAL = "mp:polite_openid_456"
TOKEN = "t0ken"


@pytest.fixture
def b(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "OWNER_WXID", "wxid_owner")
    return Brain(KB(tmp_path / "kb.sqlite"), http=None, admins={ADMIN})


def say(b, who, text, quoted=""):
    return asyncio.run(b.handle(who, text, quoted=quoted))


def notes(b):
    return b.due_notes(time.time() + 3600)


def test_no_forward_answers_kb_but_never_forwards_or_mentions_owner(b):
    b.kb.add_qa("图书馆几点关门", "晚上十点")
    b.kb.upsert_article("https://mp.weixin.qq.com/s/visa", "马莫百科｜学生签证续签指南",
                        "续签流程和材料", "续签 签证 EMGS", None)

    # First, the rude user asks an unanswered question -> creates pending #1.
    say(b, RUDE, "你们这里到底有没有人管事的")
    pid = b.kb.open_pending()[0]["id"]

    # Owner marks them as no_forward.
    confirm = say(b, ADMIN, f"不转 {pid}")[0].text
    assert "不转人工" in confirm and "关闭了 1 条" in confirm
    assert not b.kb.open_pending()
    assert notes(b) == []

    # Known Q&A is still answered normally.
    qa_reply = say(b, RUDE, "图书馆几点关门")[0].text
    assert "晚上十点" in qa_reply

    # Article reply works, but strips the "回复「人工」转给 Waldo" tail.
    art_reply = say(b, RUDE, "签证续签指南")[0].text
    assert "mp.weixin.qq.com/s/visa" in art_reply
    assert config.OWNER_NAME not in art_reply and "回复「人工」" not in art_reply

    # Miss gives self-service links only, never mentions owner, never creates pending or shows up in 未命中.
    miss_out = say(b, RUDE, "食堂哪家好吃")
    assert len(miss_out) == 1 and miss_out[0].to == RUDE
    assert config.OWNER_NAME not in miss_out[0].text and "人工" not in miss_out[0].text
    assert config.HUB_SITE in miss_out[0].text
    assert not b.kb.open_pending()
    assert notes(b) == []
    assert "食堂哪家好吃" not in (b.near_misses(7) or "")

    # Explicit "人工" also stays self-service without forwarding.
    human_reply = say(b, RUDE, "人工")[0].text
    assert config.OWNER_NAME not in human_reply and not b.kb.open_pending()

    # Greeting and screened messages omit mentions of the owner.
    assert config.OWNER_NAME not in say(b, RUDE, "你好")[0].text
    assert config.OWNER_NAME not in say(b, RUDE, "垃圾机器人")[0].text
    assert config.OWNER_NAME not in say(b, RUDE, "今天天气不错呀随便说说")[0].text

    # Normal users are completely unaffected and still forward to the owner.
    normal_reply = say(b, NORMAL, "食堂哪家好吃")[0].text
    assert config.OWNER_NAME in normal_reply
    assert len(b.kb.open_pending()) == 1
    assert len(notes(b)) == 1


def test_muted_user_is_completely_silent_and_can_be_unblocked(b):
    b.kb.add_qa("图书馆几点关门", "晚上十点")
    say(b, RUDE, "食堂哪家好吃")
    pid = b.kb.open_pending()[0]["id"]

    # First no_forward, then upgrade to muted; sample is preserved.
    say(b, ADMIN, f"不转 {pid}")
    assert "已拉黑" in say(b, ADMIN, f"拉黑 {pid}")[0].text
    bl = say(b, ADMIN, "黑名单")[0].text
    assert "彻底拉黑" in bl and "食堂哪家好吃" in bl

    # Every message from the muted user produces complete silence.
    for text in ("图书馆几点关门", "食堂哪家好吃", "你好", "谢谢", "人工", "删除我的数据"):
        assert say(b, RUDE, text) == []
    assert not b.kb.open_pending()

    # Removing from blacklist restores normal behaviour (both answers and forwarding).
    assert "已解除" in say(b, ADMIN, "解除 1")[0].text
    assert "没有人" in say(b, ADMIN, "黑名单")[0].text
    assert "晚上十点" in say(b, RUDE, "图书馆几点关门")[0].text
    assert config.OWNER_NAME in say(b, RUDE, "健身房几点开")[0].text
    assert len(b.kb.open_pending()) == 1


def test_forget_me_cannot_clear_no_forward_rule(b):
    say(b, RUDE, "食堂哪家好吃")
    pid = b.kb.open_pending()[0]["id"]
    say(b, ADMIN, f"不转 {pid}")

    # User deletes their own data; moderation rule stays intact.
    say(b, RUDE, "删除我的数据")
    assert b.kb.user_mode(RUDE) == "no_forward"
    reply = say(b, RUDE, "健身房几点开")[0].text
    assert config.OWNER_NAME not in reply and not b.kb.open_pending()


def test_aliases_quote_shortcut_admin_guard_and_no_false_command_match(b):
    say(b, RUDE, "食堂哪家好吃")
    pid = b.kb.open_pending()[0]["id"]
    note = f"❓ 待答 #{pid}（来自 公众号用户 rude）\n食堂哪家好吃"

    # Quoting a 待答 note and replying 不转 / 拉黑 acts on that pending id.
    assert "不转人工" in say(b, ADMIN, "不转", quoted=note)[0].text
    assert b.kb.user_mode(RUDE) == "no_forward"
    assert "已拉黑" in say(b, ADMIN, "拉黑", quoted=note)[0].text
    assert b.kb.user_mode(RUDE) == "muted"
    assert "已解除" in say(b, ADMIN, f"解封 #{pid}")[0].text
    assert b.kb.user_mode(RUDE) is None

    # Aliases work.
    assert "不转人工" in say(b, ADMIN, f"不转发 {pid}")[0].text
    assert "彻底拉黑" in say(b, ADMIN, f"屏蔽 {pid}")[0].text or "已拉黑" in say(b, ADMIN, f"屏蔽 {pid}")[0].text
    assert "共 1 人" in say(b, ADMIN, "屏蔽列表")[0].text
    assert "已解除" in say(b, ADMIN, "取消拉黑 1")[0].text

    # Cannot block an admin or the owner (even via a group id or bare wxid).
    assert "不能对管理员" in say(b, ADMIN, f"拉黑 {ADMIN}")[0].text
    assert "不能对管理员" in say(b, ADMIN, "拉黑 wxid_owner")[0].text
    assert "不能对管理员" in say(b, ADMIN, "拉黑 pc:123@chatroom|wxid_owner")[0].text

    # Normal sentences starting with 不转 / 解除 are not hijacked as commands.
    assert not brain_mod._CMD.match("不转专业可以双学位吗")
    assert not brain_mod._CMD.match("解除选课限制去哪申请")
    assert "不转 编号" in brain_mod.ADMIN_HELP and "拉黑 编号" in brain_mod.ADMIN_HELP


def test_pcwx_person_key_links_private_chat_and_all_groups(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "OWNER_WXID", "wxid_owner")
    monkeypatch.setattr(config, "PCWX_SECRET", "s3cret")

    me, room_a, room_b, rude_wx, nice_wx = "wxid_bot", "111@chatroom", "222@chatroom", "wxid_rude_1", "wxid_nice_2"
    assert person_key(pcwx.user_id(room_a, rude_wx)) == f"pc:{rude_wx}"

    sent = []

    async def fake_wxbot():
        async def checklogin(request):
            return web.json_response({"code": 200, "data": {"status": 1, "wxid": me}})

        async def chatroom(request):
            return web.json_response({"code": 200, "data": {"Members": {
                rude_wx: {"NickName": "Rude"},
                nice_wx: {"NickName": "Nice"},
                "wxid_owner": {"NickName": "Waldo"},
            }}})

        async def send(request):
            sent.append(await request.json())
            return web.json_response({"code": 200, "msg": "success"})

        app = web.Application()
        app.router.add_get("/api/checklogin", checklogin)
        app.router.add_get("/api/dbchatroom", chatroom)
        app.router.add_post("/api/sendtxtmsg", send)
        return app

    async def go():
        async with TestServer(await fake_wxbot()) as wx, aiohttp.ClientSession() as http:
            kb = KB(tmp_path / "kb.sqlite")
            brain = Brain(kb, http, admins={ADMIN})

            async def route(outs):
                for o in outs:
                    if o.to.startswith(pcwx.PREFIX):
                        await pc.deliver(o)

            pc = pcwx.PCWeChat(http, kb, brain, route, api=f"http://127.0.0.1:{wx.port}")
            pc.me = me

            # Rude user asks in private chat -> creates pending #1.
            await brain.handle(pcwx.user_id(None, rude_wx), "食堂哪家好吃")
            pid = kb.open_pending()[0]["id"]

            # Owner sets no_forward on that pending id -> covers private chat AND groups.
            await brain.handle("pc:wxid_owner", f"不转 {pid}")

            # Private chat join request from no_forward user does NOT notify owner.
            join_outs = await brain.handle(pcwx.user_id(None, rude_wx), "拉我进群")
            assert all(o.to != "pc:wxid_owner" for o in join_outs)
            assert all(config.OWNER_NAME not in o.text for o in join_outs)

            # Group A miss from no_forward user does NOT @Waldo or create pending.
            group_outs = await brain.handle(pcwx.user_id(room_a, rude_wx), "健身房几点开")
            assert len(group_outs) == 1 and not group_outs[0].mention_owner
            assert config.OWNER_NAME not in group_outs[0].text
            assert not kb.open_pending()

            # Upgrade to muted -> PCWeChat.process stays completely silent in Group B and DM.
            await brain.handle("pc:wxid_owner", f"拉黑 {pid}")
            sent.clear()
            await pc.process({"StrTalker": room_b, "StrContent": "@马莫百科 图书馆几点关门", "Type": "1",
                              "IsSender": "0", "MsgSvrID": "m1", "Sender": rude_wx})
            await pc.process({"StrTalker": rude_wx, "StrContent": "你好", "Type": "1",
                              "IsSender": "0", "MsgSvrID": "m2"})
            assert sent == []

            # Normal user in Group B still gets @Waldo on miss.
            await pc.process({"StrTalker": room_b, "StrContent": "@马莫百科 健身房几点开", "Type": "1",
                              "IsSender": "0", "MsgSvrID": "m3", "Sender": nice_wx})
            assert len(sent) == 1 and "wxid_owner" in sent[0]["atlist"]

    asyncio.run(go())


def test_mp_server_honours_muted_and_no_forward(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MP_TOKEN", TOKEN)

    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)

    kb = KB(tmp_path / "kb.sqlite")
    brain = Brain(kb, http=None, admins={ADMIN})

    async def forward(outs):
        for o in outs:
            if o.to.startswith(mp.PREFIX):
                kb.queue_outbox(o.to, o.text)

    server = mp.MPServer(brain, kb, forward)

    import hashlib
    ts, nonce = "1700000000", "42"
    params = {"signature": hashlib.sha1("".join(sorted([TOKEN, ts, nonce])).encode()).hexdigest(),
              "timestamp": ts, "nonce": nonce}

    def xml_text(openid, content, msgid):
        return (f"<xml><ToUserName><![CDATA[gh_x]]></ToUserName><FromUserName><![CDATA[{openid}]]></FromUserName>"
                f"<CreateTime>1</CreateTime><MsgType><![CDATA[text]]></MsgType>"
                f"<Content><![CDATA[{content}]]></Content><MsgId>{msgid}</MsgId></xml>")

    def xml_image(openid, msgid):
        return (f"<xml><ToUserName><![CDATA[gh_x]]></ToUserName><FromUserName><![CDATA[{openid}]]></FromUserName>"
                f"<CreateTime>1</CreateTime><MsgType><![CDATA[image]]></MsgType><MsgId>{msgid}</MsgId></xml>")

    async def go():
        async with TestClient(TestServer(server.app())) as c:
            # no_forward user: greeting and miss do not mention owner.
            kb.set_user_rule("mp:nf1", "no_forward", "test")
            r_hi = await (await c.post("/mp", params=params, data=xml_text("nf1", "你好", "1"))).text()
            assert config.OWNER_NAME not in ET.fromstring(r_hi).find("Content").text
            r_miss = await (await c.post("/mp", params=params, data=xml_text("nf1", "食堂哪家好吃", "2"))).text()
            assert config.OWNER_NAME not in ET.fromstring(r_miss).find("Content").text
            assert not kb.open_pending()

            # muted user: text, greeting, image, and even queued outbox return silent "success".
            kb.set_user_rule("mp:m1", "muted", "test")
            kb.queue_outbox("mp:m1", "之前的回复")
            for payload in (xml_text("m1", "你好", "3"), xml_text("m1", "食堂哪家好吃", "4"), xml_image("m1", "5")):
                r = await (await c.post("/mp", params=params, data=payload)).text()
                assert r == "success"

    asyncio.run(go())


def test_ilink_bot_ignores_non_text_from_muted_user(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    brain = Brain(kb, http=None, admins={ADMIN})
    b_inst = bot.Bot(http=None, kb=kb, account={"account_id": "bot@im.bot", "base_url": "http://x", "token": "t"},
                     brain=brain)
    delivered = []

    async def fake_deliver(outs):
        delivered.extend(outs)
    b_inst.deliver = fake_deliver

    kb.set_user_rule("rude@im.wechat", "muted", "test")
    asyncio.run(b_inst.process({"from_user_id": "rude@im.wechat", "message_id": "1", "item_list": [{"type": 2}]}))
    assert delivered == []
