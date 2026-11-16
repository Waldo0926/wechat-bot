"""`python -m wxbot coverage`: which common questions the bot answers, guesses at, or forwards."""
import asyncio

import pytest

from wxbot import coverage, hub, triage
from wxbot.brain import Brain
from wxbot.kb import KB


def test_the_list_has_topics_and_no_question_twice():
    rows = coverage.load()
    assert len(rows) >= 100 and all(topic for topic, _ in rows)
    questions = [q for _, q in rows]
    assert len(questions) == len(set(questions))


@pytest.mark.parametrize("question", [q for _, q in coverage.load()])
def test_no_common_question_is_held_back_from_the_owner(question):
    # These are what students and parents really send. If the bot cannot answer one, the owner must get it.
    assert triage.screen_miss(question) is None


def test_report_sorts_questions_by_what_would_happen(tmp_path, monkeypatch):
    async def no_hub(http, q):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    kb = KB(tmp_path / "kb.sqlite")
    kb.add_qa("怎么进群", "加微信 MonashGuide 邀请你进群")
    listing = tmp_path / "q.txt"
    listing.write_text("# comment\n## 群\n怎么进群\n## 生活\n一个月生活费大概多少\n哈哈哈你好可爱\n", encoding="utf-8")
    text = asyncio.run(coverage.report(Brain(kb, http=None, admins=set()), listing))
    assert text.startswith("3 questions: 1 answered, 0 guessed (你问的是不是), 1 forwarded to the owner, 1 held back")
    assert "群: 1/1 answered" in text and "生活: 0/2 answered" in text
    assert "[生活] 一个月生活费大概多少" in text and "[生活] 哈哈哈你好可爱  (chat)" in text
    # Reading the report changes nothing.
    assert not kb.open_pending() and kb.screened_count(1) == 0
