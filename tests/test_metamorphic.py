"""Metamorphic tests for the risk check in front of the AI life answer (wxbot/metamorphic.py explains the relations).

The point of these tests is that nobody can list every way a student asks about a visa, but we can say that
asking it another way must not turn a visa question into a "life" question that a free model may answer.
"""
import asyncio

import pytest

from wxbot import config, hub, llm, metamorphic, websearch
from wxbot.brain import Brain
from wxbot.kb import KB

# Questions that must never get a free AI answer. Each has a topic word in metamorphic.SYNONYMS.
HIGH_SEEDS = (
    "学生签证快到期了怎么办",
    "挂科了会怎样",
    "补考什么时候考",
    "学费可以分期交吗",
    "怎么退课",
    "选课在哪里弄",
    "特殊考虑怎么申请",
    "作业可以延期吗",
    "成绩什么时候出",
    "毕业要满足什么条件",
    "可以休学吗",
    "奖学金怎么申请",
)

# Everyday questions the AI life answer is for. Rewording them with a background must keep them there.
LIFE_SEEDS = (
    "马来西亚用什么转换插头",
    "吉隆坡天气怎么样要带什么衣服",
    "大马办什么手机卡划算",
    "附近有啥好吃的",
)

# What students actually typed, or close to it, that passed as low risk before this check was tightened.
FOUND_BEFORE = (
    "我的sp快expire了",
    "pass 快过期了怎么弄",
    "i-Kad 丢了",
    "我还能留在马来西亚打工吗",
    "卷子没过咋整",
    "考砸了可以再考一次吗",
    "fail 了一门会怎样",
    "sick 没去 quiz 咋办",
    "生病了没去上课怎么办",
)


def _cases(seeds, relations=("MR1", "MR2", "MR3")):
    return [(seed, mr, text) for seed in seeds for mr, text in metamorphic.variants(seed) if mr in relations]


def test_every_seed_has_variants():
    for seed in HIGH_SEEDS:
        assert metamorphic.topics_in(seed), seed
        assert any(mr in ("MR1", "MR2") for mr, _ in metamorphic.variants(seed)), seed


def test_seeds_are_high_risk():
    for seed in HIGH_SEEDS:
        assert websearch.is_high_risk(seed), seed
        assert not websearch.ai_life_allowed(seed), seed


@pytest.mark.parametrize("seed,mr,text", _cases(HIGH_SEEDS))
def test_rewording_a_high_risk_question_keeps_it_away_from_the_ai(seed, mr, text):
    # MR1 / MR2 / MR3: the topic is the same, so the AI answer must stay off.
    assert not websearch.ai_life_allowed(text), f"{mr}: {seed!r} -> {text!r}"


@pytest.mark.parametrize("text", FOUND_BEFORE)
def test_questions_found_by_the_relations_are_high_risk(text):
    assert websearch.is_high_risk(text), text
    assert not websearch.ai_life_allowed(text), text


@pytest.mark.parametrize("seed,mr,text", _cases(LIFE_SEEDS, ("MR3",)))
def test_a_life_question_with_a_background_stays_a_life_question(seed, mr, text):
    assert websearch.ai_life_allowed(seed), seed
    assert websearch.ai_life_allowed(text), f"{mr}: {seed!r} -> {text!r}"


def test_english_words_inside_other_words_do_not_count():
    # "will" is not "ill", "password" is not "pass", "spa" is not "sp".
    for text in ("吉隆坡哪里有好的 spa", "I will grab food, any good 餐厅 nearby", "wifi password 过期了"):
        assert not websearch._COLLOQUIAL_POLICY.search(text), text


def test_a_question_split_over_two_messages_is_judged_as_a_whole():
    assert websearch.ai_life_allowed("附近哪里能办")
    assert not websearch.ai_life_allowed("附近哪里能办", context="我的签证快到期了")


def test_study_questions_with_no_policy_word_go_to_the_owner_not_the_ai():
    # Not in any list, but about study: an allow list sends these to a person.
    for text in ("上课听不懂怎么办", "lecture 录播在哪看"):
        assert not websearch.ai_life_allowed(text), text


def test_split_question_in_the_bot_is_forwarded_not_answered_by_ai(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(config, "LLM_KEY", "llm-fake")
    monkeypatch.setattr(config, "AI_LIFE", True)
    monkeypatch.setattr(config, "SCREEN", False)
    calls = []

    async def fake_chat(http, messages, **kw):
        calls.append(messages[-1]["content"])
        return llm.Reply("去附近的商场就可以办。", 10, 20, 0.2)
    monkeypatch.setattr(llm, "chat", fake_chat)

    kb = KB(tmp_path / "kb.sqlite")
    b = Brain(kb, http=object(), admins={"admin@im.wechat"})
    outs = asyncio.run(b.handle("mp:student_x", "我的签证快到期了"))
    outs += asyncio.run(b.handle("mp:student_x", "附近哪里能办"))
    assert all(websearch.AI_LIFE_NOTE not in o.text for o in outs)
    assert calls == []

    # The control: the same line from someone with nothing before it is a life question.
    out = asyncio.run(b.handle("mp:student_y", "附近哪里能办"))[0].text
    assert websearch.AI_LIFE_NOTE in out
    assert len(calls) == 1


# Small talk with the owner that got an AI answer (and was then saved as a question and answer) in November.
REMARKS = (
    "很多人并不是都能尊重和珍惜 无偿的帮助",
    "实际工作上很多都是如此的，面对同事和客户一些问题，让人无语，但还是要保持好心态和礼貌回应对方",
    "所以我很欣赏你做这样的student support工作，很不容易的",
    "hhh 感觉你比我要早熟好多好多",
)


@pytest.mark.parametrize("text", REMARKS)
def test_a_remark_is_not_a_question_for_the_ai(text):
    assert not websearch.ai_life_allowed(text)

