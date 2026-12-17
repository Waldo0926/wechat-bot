"""Old versions of Q&A pairs (历史, 回滚, 撤销 after a restart), owner-only topics, and import-qa keeping
answers changed on the bot."""
import asyncio
import json
import sys
import time

import pytest

from wxbot import __main__ as cli, brain as brain_mod, config, evaluate, hub
from wxbot.brain import REVIEW_AGAIN_S, Brain, forward_topic, review_time
from wxbot.kb import KB, REVISIONS_KEPT

ADMIN, USER = "admin@im.wechat", "mp:student_1"


async def _no_hub(http, q, *a, **kw):
    return None


@pytest.fixture
def b(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "ask", _no_hub)
    monkeypatch.setattr(hub, "key_dates", _no_hub)
    return Brain(KB(tmp_path / "kb.sqlite"), http=None, admins={ADMIN})


def say(b, who, text):
    return asyncio.run(b.handle(who, text))


# -- old versions -------------------------------------------------------------------------------------------
def test_an_edit_keeps_the_old_answer_out_of_matching(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    qa_id = kb.add_qa("图书馆几点关门", "晚上十点")
    kb.add_phrase(qa_id, "图书馆开到几点")
    kb.update_qa(qa_id, "晚上十一点")
    kb.set_phrases(qa_id, ["图书馆几点关门"])
    revs = kb.history(qa_id)
    assert [r["action"] for r in revs] == ["phrases", "update"]
    assert revs[1]["answer"] == "晚上十点"
    assert json.loads(revs[0]["phrases"]) == ["图书馆几点关门", "图书馆开到几点"]
    # The old phrasing lives only in qa_revision now, and the matcher never reads it.
    assert all(m.phrase != "图书馆开到几点" for m in kb.match_qa("图书馆开到几点"))


def test_an_unchanged_save_adds_no_version(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    qa_id = kb.add_qa("图书馆几点关门", "晚上十点", "https://a.example")
    kb.update_qa(qa_id, "晚上十点")
    kb.set_phrases(qa_id, ["图书馆几点关门"])
    assert kb.history(qa_id) == []


def test_only_the_newest_versions_are_kept(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    qa_id = kb.add_qa("图书馆几点关门", "v0")
    for i in range(1, REVISIONS_KEPT + 6):
        kb.update_qa(qa_id, f"v{i}")
    revs = kb.history(qa_id)
    assert len(revs) == REVISIONS_KEPT and revs[0]["answer"] == f"v{REVISIONS_KEPT + 4}"


def test_a_deleted_pair_comes_back_under_its_old_number(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    qa_id = kb.add_qa("图书馆几点关门", "晚上十点", "https://a.example")
    kb.add_phrase(qa_id, "图书馆开到几点")
    kb.add_qa("食堂在哪", "三号楼")
    kb.delete_qa(qa_id)
    got = kb.restore_revision(kb.latest_revision(qa_id)["id"])
    assert got == (qa_id, None)
    row = kb.get_qa(qa_id)
    assert row["answer"] == "晚上十点" and row["url"] == "https://a.example"
    assert kb.phrases(qa_id) == ["图书馆几点关门", "图书馆开到几点"]
    assert kb.match_qa("图书馆开到几点")[0].id == qa_id


def test_history_and_rollback_by_command(b):
    qa_id = b.kb.add_qa("图书馆几点关门", "晚上十点")
    say(b, ADMIN, f"改 {qa_id} 晚上十一点")
    say(b, ADMIN, f"改 {qa_id} 晚上十二点")
    text = say(b, ADMIN, f"历史 {qa_id}")[0].text
    assert "现在：晚上十二点" in text and "1." in text and "晚上十一点" in text and "晚上十点" in text
    assert text.index("晚上十一点") < text.index("晚上十点")          # newest first
    assert "回滚" in text

    assert "换回了第 2 个旧版本" in say(b, ADMIN, f"回滚 {qa_id} 2")[0].text
    assert b.kb.get_qa(qa_id)["answer"] == "晚上十点"
    assert "恢复成回滚前" in say(b, ADMIN, "撤销")[0].text
    assert b.kb.get_qa(qa_id)["answer"] == "晚上十二点"
    assert "只有" in say(b, ADMIN, f"回滚 {qa_id} 99")[0].text


def test_rollback_brings_back_a_deleted_pair(b):
    qa_id = b.kb.add_qa("图书馆几点关门", "晚上十点")
    say(b, ADMIN, f"删 {qa_id}")
    assert "回滚" in say(b, ADMIN, f"看 {qa_id}")[0].text
    say(b, ADMIN, f"回滚 {qa_id}")
    assert b.kb.get_qa(qa_id)["answer"] == "晚上十点"
    assert "旧版本" in say(b, ADMIN, f"看 {qa_id}")[0].text


def test_history_in_plain_words(b):
    qa_id = b.kb.add_qa("图书馆几点关门", "晚上十点")
    say(b, ADMIN, f"改 {qa_id} 晚上十一点")
    assert "的旧版本" in say(b, ADMIN, f"#{qa_id} 的历史")[0].text
    assert "确认执行" in say(b, ADMIN, f"把 #{qa_id} 换回原来的")[0].text
    say(b, ADMIN, "1")
    assert b.kb.get_qa(qa_id)["answer"] == "晚上十点"


def test_undo_outlives_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "ask", _no_hub)
    monkeypatch.setattr(hub, "key_dates", _no_hub)
    path = tmp_path / "kb.sqlite"
    first = Brain(KB(path), http=None, admins={ADMIN})
    qa_id = first.kb.add_qa("图书馆几点关门", "晚上十点")
    first.kb.add_phrase(qa_id, "图书馆开到几点")
    assert "撤销" in say(first, ADMIN, f"删 {qa_id}")[0].text

    again = Brain(KB(path), http=None, admins={ADMIN})          # a deploy restarts the bot
    assert f"#{qa_id}" in say(again, ADMIN, "撤销")[0].text
    assert again.kb.phrases(qa_id) == ["图书馆几点关门", "图书馆开到几点"]
    assert "没有可以撤销" in say(again, ADMIN, "撤销")[0].text


def test_a_plain_edit_command_can_be_undone(b):
    qa_id = b.kb.add_qa("图书馆几点关门", "晚上十点")
    say(b, ADMIN, f"改 {qa_id} 晚上十一点")
    say(b, ADMIN, "撤销")
    assert b.kb.get_qa(qa_id)["answer"] == "晚上十点"


# -- owner-only topics ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("q", ["GWP是什么", "gwp 怎么申请", "MPU3999 要怎么修", "MPU 3999是必修吗",
                               "level 3 的课最多能修几门", "level1的unit有上限吗", "最多能选几门 level 3 的课",
                               "你好 我想咨询一下交换一对一服务～", "请问承接合作需求嘛"])
def test_owner_only_topics(q):
    assert forward_topic(q)


@pytest.mark.parametrize("q", ["Monash Connect 在 Building 3 Level 1 吗", "图书馆 level 1 打印机在哪",
                               "level 2 的课最多几门", "FIT3155 是 level 3 吗", "MPU3143 怎么修",
                               "怎么申请交换", "如何选课"])
def test_not_owner_only_topics(q):
    assert forward_topic(q) is None


class _NoRag:
    def search_soon(self, q):
        raise AssertionError("an owner-only topic must not reach the RAG answer")


def test_an_owner_only_question_goes_to_him_without_any_lookup(b):
    b.rag = _NoRag()
    say(b, USER, "GWP是什么")
    waiting = b.kb.open_pending()
    assert [p["question"] for p in waiting] == ["GWP是什么"]


def test_a_short_owner_only_question_is_not_held_by_the_miss_screen(b, monkeypatch):
    monkeypatch.setattr(config, "SCREEN", True)
    say(b, USER, "GWP?")
    assert len(b.kb.open_pending()) == 1


def test_his_own_answer_to_an_owner_only_topic_is_still_given(b):
    b.kb.add_qa("GWP是什么", "GWP 的事请直接问 Waldo，下面是他写的说明")
    outs = say(b, USER, "GWP是什么")
    assert "他写的说明" in outs[0].text and b.kb.open_pending() == []


def test_the_admin_hears_why_it_was_not_answered(b):
    assert "只由你回答" in say(b, ADMIN, "MPU3999 要怎么修")[0].text


def test_eval_has_owner_only_questions_to_forward():
    qs = [json.loads(line) for line in open(evaluate.QUESTIONS, encoding="utf-8")]
    owner_only = [q for q in qs if "只由作者回答" in q["tags"]]
    assert owner_only and all(not q["answerable"] and forward_topic(q["question"]) for q in owner_only)


# -- import-qa and the live bot ----------------------------------------------------------------------------------
def test_replace_keeps_an_answer_changed_on_the_bot(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    kb.import_qa([{"phrases": ["怎么进群"], "answer": "扫码进群"}, {"phrases": ["食堂在哪"], "answer": "三号楼"}])
    kb.update_qa(1, "群满 200 人了，加 MonashGuide 邀请")          # taught by chat after the import
    stale = [{"phrases": ["怎么进群"], "answer": "扫码进群"}, {"phrases": ["食堂在哪"], "answer": "四号楼"}]
    kept: list = []
    assert kb.import_qa(stale, replace=True, kept=kept) == (0, 0, 1)
    assert kept == [(1, "怎么进群")]
    assert kb.get_qa(1)["answer"].startswith("群满") and kb.get_qa(2)["answer"] == "四号楼"
    assert kb.history(2)[0]["action"] == "import" and kb.history(2)[0]["answer"] == "三号楼"
    kept = []
    assert kb.import_qa(stale, replace=True, kept=kept) == (0, 0, 0) and kept == [(1, "怎么进群")]  # still kept

    assert kb.import_qa(stale, replace=True, force=True) == (0, 0, 1)
    assert kb.get_qa(1)["answer"] == "扫码进群"
    assert kb.history(1)[0]["answer"].startswith("群满")          # still there to roll back to


def test_before_any_recorded_import_replace_needs_force(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    kb.add_qa("怎么进群", "扫码进群")
    kept: list = []
    assert kb.import_qa([{"phrases": ["怎么进群"], "answer": "加 MonashGuide"}], replace=True, kept=kept) == (0, 0, 0)
    assert kept == [(1, "怎么进群")]


def test_qa_diff_lists_both_sides(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    kb.import_qa([{"phrases": ["怎么进群"], "answer": "扫码进群"}, {"phrases": ["食堂在哪"], "answer": "三号楼"}])
    kb.update_qa(1, "加 MonashGuide 邀请")
    kb.add_qa("驾校推荐", "马莫百科没有推荐的驾校")
    kb.add_qa("自动加的", "网上找的", source="auto_web")
    files = [{"phrases": ["怎么进群"], "answer": "扫码进群"}, {"phrases": ["食堂在哪"], "answer": "四号楼"}]
    diff = kb.diff_qa(files)
    assert diff["differs"] == [(1, "怎么进群"), (2, "食堂在哪")]
    assert diff["live_newer"] == [(1, "怎么进群")]
    assert diff["live_only"] == [(3, "驾校推荐")]


def test_import_and_diff_commands(tmp_path, monkeypatch, capsys):
    db = tmp_path / "kb.sqlite"
    monkeypatch.setattr(config, "DB_FILE", db)
    f = tmp_path / "qa.json"
    f.write_text(json.dumps([{"phrases": ["怎么进群"], "answer": "扫码进群"}], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["wxbot", "import-qa", str(f)])
    cli.main()
    KB(db).update_qa(1, "加 MonashGuide 邀请")
    f.write_text(json.dumps([{"phrases": ["怎么进群"], "answer": "扫码"}], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["wxbot", "import-qa", str(f), "--replace"])
    cli.main()
    assert "kept 1" in capsys.readouterr().out and KB(db).get_qa(1)["answer"] == "加 MonashGuide 邀请"
    monkeypatch.setattr(sys, "argv", ["wxbot", "qa-diff", str(f)])
    cli.main()
    out = capsys.readouterr().out
    assert "#1 changed on the bot" in out


def test_help_lists_the_new_commands():
    assert all(c in brain_mod.ADMIN_HELP for c in ("历史 编号", "回滚 编号", "复查 编号"))


# -- 复查 -------------------------------------------------------------------------------------------------
def _local(y, m, d):
    return time.mktime((y, m, d, 9, 0, 0, 0, 0, -1))


def test_review_time_reads_dates_and_spans():
    now = _local(2026, 12, 13)
    assert review_time("2027-02-01", now) == _local(2027, 2, 1)
    assert review_time("2027年2月1日", now) == _local(2027, 2, 1)
    assert review_time("3-1", now) == _local(2027, 3, 1)            # no year and already past: next year
    assert review_time("12-20", now) == _local(2026, 12, 20)
    assert review_time("3个月", now) == now + 90 * 86400
    assert review_time("2周", now) == now + 14 * 86400
    assert review_time("不用", now) == 0
    assert review_time("2-30", now) is None and review_time("明年", now) is None


def test_review_reminder_shows_once_a_week_until_handled(b):
    qa_id = b.kb.add_qa("怎么进群", "群满 200 人了，加 MonashGuide 邀请")
    assert "会在" in say(b, ADMIN, f"复查 {qa_id} 3天")[0].text
    assert "提醒复查" in say(b, ADMIN, f"看 {qa_id}")[0].text
    assert f"#{qa_id}" in say(b, ADMIN, "复查")[0].text
    assert b.auto_digest(time.time()) is None                       # not due yet

    b.kb.set_review(qa_id, time.time() - 60)
    digest = b.auto_digest(time.time())
    assert "到了复查时间" in digest and "怎么进群" in digest
    assert b.auto_digest(time.time()) is None                       # not again tomorrow
    b.kb.kv_set(f"review_shown.{qa_id}", str(int(time.time() - REVIEW_AGAIN_S)))
    assert "到了复查时间" in b.auto_digest(time.time())              # back a week later

    say(b, ADMIN, f"改 {qa_id} 群还没满，扫码进群")                   # a new answer is the check
    assert b.kb.get_qa(qa_id)["review_after"] is None


def test_review_can_be_switched_off_and_needs_a_real_pair(b):
    qa_id = b.kb.add_qa("怎么进群", "加 MonashGuide")
    say(b, ADMIN, f"复查 {qa_id} 2027-02-01")
    assert "不再提醒" in say(b, ADMIN, f"复查 {qa_id} 不用")[0].text
    assert b.kb.get_qa(qa_id)["review_after"] is None
    assert "没有 #99" in say(b, ADMIN, "复查 99 3天")[0].text
    assert "格式" in say(b, ADMIN, f"复查 {qa_id} 下学期")[0].text


# -- how much of what reaches the owner he skips ------------------------------------------------------------
def test_weekly_summary_counts_what_he_ignored(b):
    for q in ("食堂哪家好吃", "图书馆的打印机坏了吗", "宿舍可以养猫吗"):
        say(b, USER + q, q)
    ids = [p["id"] for p in b.kb.open_pending()]
    assert len(ids) == 3
    say(b, ADMIN, f"忽略 {ids[2]}")
    say(b, ADMIN, f"答 {ids[0]} 三号楼那家")
    text = b.forward_summary(7)
    assert "转给你 3 条：回答 1，忽略 1，还没处理 1，忽略的占处理过的 50%" in text
    assert "宿舍可以养猫吗" in text.split("你忽略的")[1]
    assert "近 30 天转给你 3 条" in say(b, ADMIN, "统计")[0].text
