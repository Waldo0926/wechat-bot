"""A suggested phrasing is checked against the other pairs before it is kept (KB.phrase_conflicts).

The suggestion may come from a model (the query rewrite) or from the owner (也问); either way the matching
itself is run with the phrasing added, and a question another pair answers now must not move to this one.
"""
import asyncio
import time

from wxbot.brain import Brain
from wxbot.kb import KB

ADMIN = "admin@im.wechat"


def _kb(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    visa = kb.add_qa("学生签证怎么续签", "在 EMGS 网站提交续签申请。")
    card = kb.add_qa("学生证丢了怎么补办", "去 Student Services 补办学生证。")
    short = kb.add_qa("续签", "签证续签看 EMGS 的说明。")
    return kb, visa, card, short


def test_a_phrasing_another_pair_already_has_is_a_conflict(tmp_path):
    kb, visa, card, short = _kb(tmp_path)
    assert kb.phrase_conflicts(visa, "续签") == [("续签", short)]
    assert kb.phrase_conflicts(visa, "签证到期前多久要续") == []


def test_the_trial_leaves_the_knowledge_base_as_it_was(tmp_path):
    kb, visa, card, short = _kb(tmp_path)
    before = kb.phrases(visa)
    kb.phrase_conflicts(visa, "续签")
    assert kb.phrases(visa) == before
    assert kb.match_qa("续签", limit=1)[0].id == short
    assert not kb.db.in_transaction


def test_real_questions_another_pair_answered_are_tried_too(tmp_path):
    kb, visa, card, short = _kb(tmp_path)
    kb.log("mp:a", "补办学生证要多久", "qa", f"qa#{card} 0.80")
    kb.log("mp:b", "随便问问", "qa", f"qa#{card} 0.30 (weak)")      # a guess is not something to protect
    assert kb.answered_by_others(visa) == ["补办学生证要多久"]
    assert kb.answered_by_others(card) == []


def test_also_ask_still_adds_but_tells_the_owner_what_it_takes(tmp_path):
    kb, visa, card, short = _kb(tmp_path)
    b = Brain(kb, http=object(), admins={ADMIN})
    out = asyncio.run(b.handle(ADMIN, f"也问 {visa} 续签"))[0].text
    assert "续签" in kb.phrases(visa)
    assert "⚠️" in out and f"本来答 #{short}" in out and f"不问 {visa} 续签" in out
    clean = asyncio.run(b.handle(ADMIN, f"也问 {visa} 签证到期前多久要续"))[0].text
    assert "⚠️" not in clean


def test_a_conflicting_suggestion_is_dropped_at_night_and_refused_on_approval(tmp_path):
    kb, visa, card, short = _kb(tmp_path)
    bad = kb.add_proposal("add_phrase", visa, "建议新增问法「续签」", phrase="续签")
    good = kb.add_proposal("add_phrase", visa, "建议新增问法「签证到期前多久要续」", phrase="签证到期前多久要续")
    b = Brain(kb, http=object(), admins={ADMIN})
    digest = b.auto_digest(time.time() - 86400)
    assert "已自动驳回（1 条）" in digest and f"P{bad}" in digest and f"本来答 #{short}" in digest
    assert [p["id"] for p in kb.open_proposals()] == [good]

    # Approving checks again: a pair taught after the suggestion was made can be the one it takes from.
    kb.add_qa("签证到期前多久要续", "最早提前三个月。")
    res = asyncio.run(b.handle(ADMIN, f"采纳 P{good}"))[0].text
    assert "没有采纳" in res and "签证到期前多久要续" not in kb.phrases(visa)
    assert not kb.open_proposals()
