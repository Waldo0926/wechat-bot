"""The owner hears when an official page an answer cites has changed (wxbot/watch.py).

2026-12-17: Monash announced free graduation ceremonies on its graduations page; the taught answer
and Monash Hub's FAQ both kept answering without it, and nobody was told.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from wxbot import watch
from wxbot.kb import KB

GRAD = "https://www.monash.edu/students/admin/graduations/conferral"
CHANGE = {
    "slug": "graduations-conferral", "title": "Conferral of your degree", "url": GRAD,
    "added": ["There will be no conferral in March 2027."], "removed": [],
    "more_added": 0, "more_removed": 0, "faqs": [],
}


def _kb(tmp_path) -> KB:
    kb = KB(tmp_path / "kb.sqlite")
    kb.add_qa("毕业要申请吗", "不用申请，时间表看 " + GRAD + "。")
    kb.add_qa("学校有校车吗", "有，Sunway Shuttle Bus", url="https://www.monash.edu.my/getting-here")
    return kb


def test_answers_are_found_by_the_links_they_carry(tmp_path):
    found = watch.answer_urls(_kb(tmp_path))
    # Scheme, www. and a trailing slash do not matter.
    assert [q for _, q in found["monash.edu/students/admin/graduations/conferral"]] == ["毕业要申请吗"]
    assert [q for _, q in found["monash.edu.my/getting-here"]] == ["学校有校车吗"]


def test_a_change_to_a_page_an_answer_cites_is_reported(tmp_path):
    text = watch.describe([CHANGE], watch.answer_urls(_kb(tmp_path)))
    assert "Conferral of your degree" in text and GRAD in text
    assert "「毕业要申请吗」" in text
    assert "+ There will be no conferral in March 2027." in text


def test_a_change_only_a_hub_faq_cites_is_reported(tmp_path):
    change = dict(CHANGE, url="https://www.monash.edu/other",
                  faqs=[{"slug": "graduation-ceremony", "question": "How do I attend a ceremony?"}])
    text = watch.describe([change], watch.answer_urls(_kb(tmp_path)))
    assert "Monash Hub FAQ：「How do I attend a ceremony?」" in text


def test_a_page_nothing_cites_is_not_reported(tmp_path):
    change = dict(CHANGE, url="https://www.monash.edu/students/somewhere-else")
    assert watch.describe([change], watch.answer_urls(_kb(tmp_path))) == ""


def test_a_long_change_is_cut(tmp_path):
    change = dict(CHANGE, added=[f"Line {i}." for i in range(8)], more_added=4)
    text = watch.describe([change], watch.answer_urls(_kb(tmp_path)))
    assert "+ Line 2." in text and "+ Line 3." not in text
    assert "…还有 9 句" in text


def test_the_first_run_only_sets_the_cursor_and_later_runs_move_it(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    calls = []

    async def fake_call(session, method, path, budget, **kw):
        calls.append(kw["params"]["since"])
        return 200, {"until": "2026-12-18T00:00:00+00:00", "changes": [CHANGE]}

    monkeypatch.setattr(watch.hub, "_call", fake_call)
    now = datetime(2026, 12, 17, tzinfo=UTC)
    assert asyncio.run(watch.check_once(kb, None, now=now)) == ""
    assert calls == []
    text = asyncio.run(watch.check_once(kb, None, now=now))
    assert calls == [now.isoformat()] and "「毕业要申请吗」" in text
    assert kb.kv_get(watch.CURSOR) == "2026-12-18T00:00:00+00:00"


def test_the_cursor_stays_when_the_hub_does_not_answer(tmp_path, monkeypatch):
    kb = _kb(tmp_path)
    kb.kv_set(watch.CURSOR, "2026-12-17T00:00:00+00:00")

    async def down(session, method, path, budget, **kw):
        return 0, None

    monkeypatch.setattr(watch.hub, "_call", down)
    assert asyncio.run(watch.check_once(kb, None)) == ""
    assert kb.kv_get(watch.CURSOR) == "2026-12-17T00:00:00+00:00"
