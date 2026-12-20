"""Which messages reach the owner (wxbot/triage.py): real questions do, small talk and noise do not."""
import asyncio
import time

import pytest

from wxbot import config, hub, triage
from wxbot.brain import Brain
from wxbot.kb import KB

ADMIN, USER = "admin@im.wechat", "stranger@im.wechat"

# Questions students and parents send. None of them may be held back, however they are worded.
REAL = """FIT2102 有期末考试吗
学费怎么交
学生签证怎么续签
孩子明年想从国内高二直接申请可以吗
你们收费吗
可以帮忙申请吗
宿舍还有位置吗
请问一下机场到学校怎么走
我 offer 丢了
签证被拒了
怎么加微信群
成绩单需要翻译吗
C2001 要修多少学分
往年考试原题哪里有
这课好烂怎么退
怎么扔垃圾
没回国能线上报到吗
那边天气怎么样要带什么衣服
我想了解一下转学去澳洲的流程
is there a final exam for FIT1045
how to pay fees
雅思 6.0 能读吗
MUFY 多少分能进计算机
请问有没有二手教材群
在哪里打印
学校附近哪里可以办电话卡
银行卡怎么开
生病了没去考试怎么办
挂了一门课会被劝退吗
可以带电饭煲吗
女生一个人去安全吗
一个月生活费大概多少
考试答案什么时候公布
护照快过期了
能不能推荐一下靠谱的中介
孩子适应不了想回国
想问一下 Level 3 一学期最多几门
周末有校车吗
签证续签
申请流程
我是今年七月入读的新生哦""".split("\n")

HELD = {
    "哈哈哈你好可爱": "chat", "吃了吗": "chat", "讲个笑话": "chat", "嗯呢": "chat", "测试": "chat", "不是": "chat",
    "好烦": "chat", "你几岁": "chat", "在干嘛": "chat", "是的": "chat",
    "asdfgh": "noise", "123456": "noise", "啊啊啊啊": "noise", "急急急": "noise",
    "傻逼": "abuse", "你真笨": "abuse", "垃圾机器人": "abuse", "你是不是有病": "abuse",
    "有人吗": "nudge", "在线等": "nudge", "怎么不回我": "nudge",
    "帮我写一下这个 assignment": "cheat", "求答案": "cheat", "有人能代写吗": "cheat",
    "专业代写论文 加vx abc12345": "ad", "https://example.com/promo": "ad",
    "帮我翻译一下这句话": "general", "用 python 写个冒泡排序": "general", "推荐一部电影": "general",
    "怎么办": "vague", "然后呢": "vague", "可以吗": "vague", "这个呢": "vague", "麻烦了": "vague", "宿舍": "vague",
    "为什么": "vague", "多少钱": "vague", "刚下飞机": "vague",
    "我明白你的意思但是我觉得不太对": "statement",
}


@pytest.mark.parametrize("question", REAL)
def test_real_questions_are_forwarded(question):
    assert triage.screen_miss(question) is None


@pytest.mark.parametrize("text,kind", HELD.items())
def test_messages_that_are_not_questions_are_held(text, kind):
    assert triage.screen_miss(text) == kind


def test_english_topic_words_match_whole_words_only():
    assert not triage.on_topic("see example.com")          # "exam" inside "example"
    assert triage.on_topic("when is the exam")


@pytest.fixture
def b(tmp_path, monkeypatch):
    async def no_hub(http, q):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    return Brain(KB(tmp_path / "kb.sqlite"), http=None, admins={ADMIN})


def say(b, who, text):
    return asyncio.run(b.handle(who, text))


def notes(b):
    return b.due_notes(time.time() + 3600)


def test_small_talk_gets_a_short_reply_and_no_note(b):
    for text in ("哈哈哈你好可爱", "怎么办", "asdfgh", "傻逼", "帮我翻译一下这句话"):
        out = say(b, USER, text)
        assert [o.to for o in out] == [USER] and "转给" not in out[0].text.replace("答不上的我会转给", "")
    assert not b.kb.open_pending() and notes(b) == []
    assert b.kb.screened_count(1) == 5


def test_an_advert_gets_no_reply_at_all(b):
    assert say(b, USER, "专业代写论文 加vx abc12345") == []
    assert not b.kb.open_pending()


def test_a_real_question_still_reaches_the_owner(b):
    say(b, USER, "一个月生活费大概多少")
    assert [o.to for o in notes(b)] == [ADMIN]


def test_what_the_owner_taught_wins_over_the_screen(b):
    say(b, ADMIN, "教 测试 | 机器人在线")
    assert "机器人在线" in say(b, USER, "测试")[0].text


def test_chasing_does_not_send_a_second_note(b):
    say(b, USER, "一个月生活费大概多少")
    assert len(notes(b)) == 1
    out = say(b, USER, "有人吗")
    assert "已经转给" in out[0].text and "不用重复发" in out[0].text
    assert notes(b) == [] and b.kb.open_pending()[0]["parts"] == 1
    # With nothing waiting, the same words get the invitation to ask.
    assert "直接把问题发给我" in say(b, "other@im.wechat", "有人吗")[0].text


def test_a_short_line_right_after_a_question_joins_it(b):
    say(b, USER, "一个月生活费大概多少")
    say(b, USER, "吉隆坡的")                    # vague on its own; the note has not gone out, so it is the rest
    note = notes(b)[0].text
    assert "一个月生活费大概多少\n吉隆坡的" in note
    # After the note went out a bare "可以吗" is not worth another one ...
    assert "已经转给" in say(b, USER, "可以吗")[0].text and notes(b) == []
    # ... a remark with something in it is.
    say(b, USER, "我是今年七月入读的新生哦")
    assert "有补充" in notes(b)[0].text


def test_human_after_a_vague_line_asks_for_the_question(b):
    say(b, USER, "怎么办")
    out = say(b, USER, "人工")
    assert "再发一遍" in out[0].text and not b.kb.open_pending()


def test_one_person_cannot_fill_the_owners_chat(b, monkeypatch):
    monkeypatch.setattr(config, "PENDING_DAILY", 2)
    monkeypatch.setattr(config, "PENDING_MERGE_S", 0)       # each question on its own
    say(b, USER, "一个月生活费大概多少")
    say(b, USER, "女生一个人去安全吗")
    out = say(b, USER, "周末有校车吗")
    assert "今天已经帮你转了 2 个问题" in out[0].text and len(b.kb.open_pending()) == 2
    say(b, "other@im.wechat", "周末有校车吗")                 # someone else is not affected
    assert len(b.kb.open_pending()) == 3


def test_the_screen_can_be_turned_off(b, monkeypatch):
    monkeypatch.setattr(config, "SCREEN", False)
    say(b, USER, "怎么办")
    assert len(b.kb.open_pending()) == 1


def test_the_owner_can_see_what_was_held_back(b):
    say(b, USER, "怎么办")
    say(b, USER, "哈哈哈你好可爱")
    report = say(b, ADMIN, "未命中")[0].text
    assert "没转给你的" in report and "怎么办" in report and "你好可爱" not in report


def test_proxy_attendance_is_held_while_policy_questions_pass():
    assert triage.screen_miss("帮我代签一下明早8点的课") == "cheat"
    assert triage.screen_miss("能不能帮我代签一下Attendance") == "cheat"
    assert triage.screen_miss("Attendance code 漏填了怎么补") is None
    assert triage.screen_miss("找人代写算不算学术不端") is None


def test_followup_fragment_detection_and_handling(b, monkeypatch):
    for frag in (
        "然后现在他要我交学费",
        "就是交学费的那里吗？",
        "好像没开始选",
        "选哪个咨询",
        "okay 哪一个",
        "然后这个是把所有照片内容放在一个文件里交上去吗",
        "然后这个是不是把所有照片和截图内容放在同一个文件里面上传呢",
    ):
        assert triage.is_followup_fragment(frag), frag
    for standalone in REAL + [
        "FIT2102 有期末考试吗",
        "那边天气怎么样要带什么衣服",
        "这课好烂怎么退",
        "然后我在WES里选课提交后怎么确认",
    ]:
        assert not triage.is_followup_fragment(standalone), standalone

    # 1. Bare follow-up with no prior context and no open pending is screened as vague.
    out_bare = say(b, "u1@im.wechat", "就是交学费的那里吗？")
    assert "说完整" in out_bare[0].text and not b.kb.open_pending()

    # 2. Follow-up while a pending note is open merges into it without calling hub/rag.
    say(b, "u3@im.wechat", "一个月生活费大概多少")
    assert len(b.kb.open_pending()) == 1

    async def fail_answer(*a, **kw):
        raise AssertionError("Brain.answer must not fire when merging into an open pending note")

    monkeypatch.setattr(b, "answer", fail_answer)
    say(b, "u3@im.wechat", "然后现在他要我交学费")
    pending = b.kb.open_pending()
    assert len(pending) == 1 and "然后现在他要我交学费" in pending[0]["question"]

    # 3. Follow-up right after a recent question appends context into Brain.answer.
    seen_queries = []

    async def fake_answer(question, budget_s=None, *, allow_auto=True, context=""):
        seen_queries.append(question)
        return ("学费在 WES 的 Online Payment 缴费。", "qa", "test")

    monkeypatch.setattr(b, "answer", fake_answer)
    say(b, "u2@im.wechat", "学费一般怎么交")
    out_ctx = say(b, "u2@im.wechat", "就是交学费的那里吗？")
    assert "Online Payment" in out_ctx[0].text
    assert seen_queries[-1] == "学费一般怎么交 就是交学费的那里吗？"


def test_bare_context_only_message_skips_hub_and_rag_and_asks_for_details(tmp_path, monkeypatch):
    async def fail_hub(*a, **kw):
        raise AssertionError("Hub must not be called for bare context-only queries")

    class _NoRag:
        def __init__(self):
            self.soon = []

        def search_soon(self, q):
            self.soon.append(q)
            return None

        async def answer(self, *a, **kw):
            raise AssertionError("RAG must not be called")

    monkeypatch.setattr(hub, "ask", fail_hub)
    monkeypatch.setattr(hub, "key_dates", fail_hub)
    kb = KB(tmp_path / "kb.sqlite")
    mpu_id = kb.add_qa("MPU是什么", "General Studies 研究生不用修")
    kb.add_phrase(mpu_id, "研究生要修MPU吗")
    kb.add_qa("马来西亚校区在哪", "马来西亚校区在双威城")
    rag = _NoRag()
    brain = Brain(kb, http=None, admins={ADMIN}, rag=rag)

    out = say(brain, USER, "研究生")
    assert "说完整" in out[0].text and not brain.kb.open_pending() and rag.soon == []

    campus_out = say(brain, USER, "马来西亚校区")
    assert "双威城" in campus_out[0].text
