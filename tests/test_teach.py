"""The owner sends what he knows without a command, and skips several waiting questions at once."""
import asyncio
import time

import pytest

from wxbot import hub, teach
from wxbot.brain import Brain
from wxbot.kb import KB

ADMIN, USER, OTHER = "admin@im.wechat", "stranger@im.wechat", "other@im.wechat"


@pytest.mark.parametrize("text,question,answer,guessed", [
    ("学生证丢了怎么办？去 Student Services 补办，要 RM50", "学生证丢了怎么办", "去 Student Services 补办，要 RM50", False),
    ("续签材料\n护照、照片、成绩单", "续签材料", "护照、照片、成绩单", False),
    ("驾校：马莫百科不推荐，自己查", "驾校", "马莫百科不推荐，自己查", False),
    ("Level 2 上限 | 没有上限", "Level 2 上限", "没有上限", False),
    ("学生证丢了去 Student Services 补办，要 RM50", "学生证丢了去", "学生证丢了去 Student Services 补办，要 RM50", True),
    ("校内早餐有档口，周边自己找找", "校内早餐有档口", "校内早餐有档口，周边自己找找", True),
])
def test_parse_reads_the_shape_of_the_message(text, question, answer, guessed):
    note = teach.parse(text)
    assert (note.question, note.answer, note.guessed) == (question, answer, guessed)


@pytest.mark.parametrize("text", ["学费怎么交", "FIT2102 有期末考试吗", "我想了解一下转学去澳洲的流程", "可以", "好的收到", "学费"])
def test_a_question_or_a_short_remark_is_not_knowledge(text):
    assert teach.parse(text) is None


def test_parse_keeps_a_link_and_the_address_colon():
    note = teach.parse("校车时刻表：看学校官网 | https://www.monash.edu.my/shuttle")
    assert (note.question, note.answer, note.url) == ("校车时刻表", "看学校官网", "https://www.monash.edu.my/shuttle")
    # The colon of a link is not a label.
    assert teach.parse("官网 https://www.monash.edu.my 上都有写清楚的流程").guessed


def test_numbers_reads_lists_ranges_and_all():
    assert teach.numbers("123 124 125") == [123, 124, 125]
    assert teach.numbers("#3、#5,7") == [3, 5, 7]
    assert teach.numbers("12-15 20") == [12, 13, 14, 15, 20]
    assert teach.numbers("全部") == [] and teach.numbers("这些") is None


@pytest.fixture
def b(tmp_path, monkeypatch):
    async def no_hub(http, q):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    return Brain(KB(tmp_path / "kb.sqlite"), http=None, admins={ADMIN})


def say(b, who, text, quoted=""):
    return asyncio.run(b.handle(who, text, quoted))


def ask(b, who, question):
    """A question nobody can answer, with its note to the owner sent."""
    say(b, who, question)
    b.due_notes(time.time() + 3600)
    return b.kb.open_pending()[-1]["id"]


def test_a_plain_statement_becomes_a_pair_the_bot_then_answers(b):
    out = say(b, ADMIN, "学生证丢了去 Student Services 补办，要 RM50")[0].text
    assert "✅ 记住了 #1" in out and "撤销" in out
    assert "Student Services 补办" in say(b, USER, "学生证丢了怎么办")[0].text


def test_question_and_answer_in_one_message(b):
    say(b, ADMIN, "宿舍可以做饭吗？公寓有公共厨房，房间里不能用明火")
    assert b.kb.phrases(1) == ["宿舍可以做饭吗"]
    assert "公共厨房" in say(b, USER, "宿舍可以做饭吗")[0].text


def test_a_question_from_the_owner_is_still_answered_not_stored(b):
    say(b, ADMIN, "教 学费怎么交 | 用 Flywire")
    assert "Flywire" in say(b, ADMIN, "学费怎么交")[0].text
    assert b.kb.count("qa") == 1


def test_undo_takes_back_what_was_just_stored(b):
    say(b, ADMIN, "校内早餐有档口，周边自己找找")
    assert "已撤销" in say(b, ADMIN, "撤销")[0].text and b.kb.count("qa") == 0
    assert "没有可以撤销的" in say(b, ADMIN, "撤销")[0].text


def test_something_already_taught_is_replaced_added_to_or_kept_with_one_digit(b):
    say(b, ADMIN, "教 驾校推荐 | 马莫百科不推荐驾校")
    out = say(b, ADMIN, "驾校推荐：自己上网查，注意看评价")[0].text
    assert "像是同一件事" in out and "回 1：换成新的" in out and b.kb.count("qa") == 1
    assert "换成新的了" in say(b, ADMIN, "1")[0].text
    assert b.kb.get_qa(1)["answer"] == "自己上网查，注意看评价"
    assert "恢复" in say(b, ADMIN, "撤销")[0].text and b.kb.get_qa(1)["answer"] == "马莫百科不推荐驾校"

    say(b, ADMIN, "驾校推荐：自己上网查，注意看评价")
    say(b, ADMIN, "2")
    assert b.kb.get_qa(1)["answer"] == "马莫百科不推荐驾校\n自己上网查，注意看评价"

    say(b, ADMIN, "驾校推荐：别的校区的同学说 Sunway 附近有")
    say(b, ADMIN, "3")
    assert b.kb.count("qa") == 2


def test_saying_something_else_drops_the_choice(b):
    say(b, ADMIN, "教 驾校推荐 | 马莫百科不推荐驾校")
    say(b, ADMIN, "驾校推荐：自己上网查，注意看评价")
    say(b, ADMIN, "统计")
    # "1" is no longer a choice, and nothing was changed.
    say(b, ADMIN, "1")
    assert b.kb.get_qa(1)["answer"] == "马莫百科不推荐驾校"


def test_a_line_that_repeats_a_waiting_question_answers_it(b):
    pid = ask(b, USER, "一个月生活费大概多少")
    outs = say(b, ADMIN, "一个月生活费大概 2000 到 3000 马币，看住哪里")
    assert "已回复提问人" in outs[0].text
    assert any(o.to == USER and "2000 到 3000 马币" in o.text for o in outs)
    assert b.kb.get_pending(pid)["status"] == "answered"


def test_a_short_reply_asks_before_it_is_sent_to_anyone(b):
    pid = ask(b, USER, "可以带电饭煲吗")
    out = say(b, ADMIN, "可以带")
    assert f"这句是回答待答 #{pid}" in out[0].text and len(out) == 1          # nothing went to the asker yet
    outs = say(b, ADMIN, "1")
    assert any(o.to == USER and "可以带" in o.text for o in outs)


def test_with_several_waiting_the_owner_names_the_one_by_its_number(b):
    first = ask(b, USER, "可以带电饭煲吗")
    second = ask(b, OTHER, "周末有校车吗")
    out = say(b, ADMIN, "没有的")[0].text
    assert "回答哪一条" in out and f"#{first}" in out and f"#{second}" in out
    outs = say(b, ADMIN, str(second))
    assert any(o.to == OTHER and "没有的" in o.text for o in outs)
    assert b.kb.get_pending(first)["status"] == "open"


def test_unrelated_knowledge_is_stored_while_something_else_waits(b):
    old = ask(b, USER, "可以带电饭煲吗")
    b.kb.db.execute("UPDATE pending SET created_at=? WHERE id=?", (time.time() - 86400, old))
    out = say(b, ADMIN, "图书馆考试周开到晚上十二点")[0].text
    assert "✅ 记住了" in out and b.kb.get_pending(old)["status"] == "open"


def test_ignore_takes_any_number_of_ids(b):
    ids = [ask(b, f"u{i}@im.wechat", q) for i, q in enumerate(
        ["可以带电饭煲吗", "周末有校车吗", "一个月生活费大概多少", "女生一个人去安全吗", "银行卡怎么开"])]
    out = say(b, ADMIN, f"忽略 {ids[0]} {ids[1]} 999")[0].text
    assert f"已跳过 2 条：#{ids[0]} #{ids[1]}" in out and "不在待答列表里：#999" in out
    assert "已跳过 #" in say(b, ADMIN, f"忽略{ids[2]}")[0].text                 # one id, as before
    assert "已跳过 2 条" in say(b, ADMIN, "忽略全部")[0].text
    assert not b.kb.open_pending() and "没有待答问题" in say(b, ADMIN, "忽略 全部")[0].text


def test_ignore_a_range_and_by_quoting_the_note(b):
    ids = [ask(b, f"u{i}@im.wechat", q) for i, q in enumerate(["可以带电饭煲吗", "周末有校车吗", "银行卡怎么开"])]
    assert "已跳过 2 条" in say(b, ADMIN, f"忽略 {ids[0]}-{ids[1]}")[0].text
    note = b._note(ids[2], "u2@im.wechat", "银行卡怎么开")
    assert f"已跳过 #{ids[2]}" in say(b, ADMIN, "跳过", quoted=note)[0].text


def test_the_forced_form_takes_a_line_that_reads_like_a_question(b):
    assert "✅ 记住了" in say(b, ADMIN, "记 Level 2 没什么上限，想修几门修几门")[0].text
    assert b.kb.count("qa") == 1
