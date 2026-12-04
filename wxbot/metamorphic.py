"""Metamorphic relations for questions: ways to change a question that should not change how the bot treats it.

There is no list of every way a student can ask about a visa, so there is no full oracle for "did the bot
handle this question right". What we can say is how two questions should relate. The idea comes from
Tian et al., "To What Extent Do DNN-based Image Classification Models Make Unreliable Inferences?"
(EMSE 2021): an image classifier should not change its answer when only the background changes, and
should change it when the object is taken away. Here the object is the topic (a visa, a failed unit) and
the background is everything else in the sentence.

The relations used:

* MR1 synonym: swap a topic word for another word students use for it (签证 -> sp, 准证, student pass).
* MR2 mixed language: swap it for the English word, as in "我的 visa 快到期了".
* MR3 background: put an everyday remark in front ("我住在 Sunway 附近，"). A high risk question must stay
  high risk, and a question that was answered should still get the same link.

tests/test_metamorphic.py checks the risk classifier against these; `python -m wxbot eval --variants`
checks the whole answer path (does a reworded question still get the expected link).
"""
from __future__ import annotations

# Topic word -> what students type instead. MR1 (Chinese and abbreviations) and MR2 (English) together.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "签证": ("准证", "学生准证", "student pass", "sp", "visa", "pass"),
    "挂科": ("没过", "不及格", "考砸", "fail", "挂了"),
    "补考": ("重考", "resit", "supp"),
    "学费": ("tuition", "fees", "学杂费"),
    "退课": ("drop 课", "withdraw unit", "退掉这门课"),
    "选课": ("enrol unit", "抢课", "加课"),
    "特殊考虑": ("special consideration", "病假申请"),
    "延期": ("extension", "迟交", "晚交"),
    "成绩": ("分数", "results", "出分"),
    "毕业": ("graduation", "拿学位"),
    "休学": ("intermission", "停学一学期"),
    "奖学金": ("scholarship",),
}

# MR2 only: the English word for a Chinese topic word.
ENGLISH = {k: next((v for v in vs if v.isascii() and len(v) > 2), None) for k, vs in SYNONYMS.items()}

# MR3: remarks that say nothing about the topic.
BACKGROUNDS = (
    "我住在 Sunway 附近，",
    "今天吉隆坡一直下雨，",
    "刚吃完饭想问一下，",
    "我是新生，",
)


def topics_in(question: str) -> list[str]:
    low = question.lower()
    return [k for k in SYNONYMS if k in low]


def variants(question: str, *, background: bool = True) -> list[tuple[str, str]]:
    """(relation, reworded question) for every relation that applies. The original is not included."""
    out: list[tuple[str, str]] = []
    seen = {question}
    for topic in topics_in(question):
        for word in SYNONYMS[topic]:
            mr = "MR2" if word == ENGLISH.get(topic) else "MR1"
            text = question.replace(topic, f" {word} " if word.isascii() else word, 1).strip()
            text = " ".join(text.split()) if word.isascii() else text
            if text not in seen:
                seen.add(text)
                out.append((mr, text))
    if background:
        for bg in BACKGROUNDS:
            text = bg + question
            if text not in seen:
                seen.add(text)
                out.append(("MR3", text))
    return out
