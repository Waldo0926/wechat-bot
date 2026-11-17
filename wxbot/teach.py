"""What the owner means when he sends the bot a line that is not a command. Pure functions, no I/O.

The owner's words (2026-11-17): having to write 「答 12 …」 or 「教 问题 | 答案」 every time is a chore, so
often he does not reply at all. He wants to send what he knows the way he thinks of it and have the bot
work out whether it is new knowledge, a correction, or the answer to a waiting question.

No language model is involved, like the rest of the rules. parse() reads the shape of the message:

    学生证丢了怎么办？去 Student Services 补办          question mark  -> question / answer
    续签材料\\n护照、照片、成绩单                         first line     -> question / the rest
    驾校：马莫百科不推荐，自己查                          short label    -> label / the rest
    学生证丢了去 Student Services 补办，要 RM50          a statement    -> its first clause is the phrasing

A question with nothing after it ("学费怎么交") is not knowledge: the owner is trying the bot, and it answers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .kb import squeeze, tokens

# A line that asks. Narrower than triage._ASK: 介绍, 帮我 and 推荐 turn up in what the owner states.
_QUESTION = re.compile(
    r"[?？]|(吗|呢|么|嘛)\s*$|怎么|怎样|如何|什么|为什么|为啥|多少|哪里|哪个|哪些|哪儿|是否|能不能|可不可以|"
    r"有没有|是不是|要不要|^(我)?(想问|想了解|想知道|想咨询)|请问|咨询一下|求助|求推荐|有人知道|"
    r"\b(how|what|when|where|which|why|who)\b", re.I)
_URL_TAIL = re.compile(r"\s*[|｜]\s*(https?://\S+)\s*$")
_PIPE = re.compile(r"\s*[|｜]\s*")
_QA_LINE = re.compile(r"^(.{2,60}?[?？])\s*(\S.+)$", re.S)
_LABEL = re.compile(r"^([^：:，,。？?\n]{2,20})[：:](?!//)\s*(\S.{3,})$", re.S)
_CLAUSE = re.compile(r"[，,。；;、！!\s]")

# Shortest statement taken as knowledge. Below it a line is more likely a remark than a fact.
MIN_STATEMENT = 8
# A statement this short is also kept whole as a phrasing.
WHOLE_PHRASE_MAX = 30
# The share of a waiting question's words that a line must repeat to be taken as its answer.
ANSWERS_FROM = 0.5
ANSWERS_LEAD = 0.2


@dataclass
class Note:
    question: str
    answer: str
    url: str | None = None
    guessed: bool = False                    # the phrasing was taken from a statement, not written by the owner
    more: list[str] = field(default_factory=list)   # other phrasings to store with it


def asks(text: str) -> bool:
    return bool(_QUESTION.search(text))


def parse(text: str, force: bool = False) -> Note | None:
    """The knowledge in a line the owner sent, or None when it is a question, a remark or too short.

    force (the 「记」 command): take any line as a statement, even one with 什么 in it."""
    text = text.strip()
    url = None
    tail = _URL_TAIL.search(text)
    if tail:
        url, text = tail.group(1), text[:tail.start()].strip()
    if not text:
        return None

    if _PIPE.search(text):
        q, a = _PIPE.split(text, maxsplit=1)
        if q.strip() and a.strip():
            return Note(_clean(q), a.strip(), url)

    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if len(lines) > 1 and len(squeeze(lines[0])) <= 40:
        return Note(_clean(lines[0]), "\n".join(lines[1:]), url)

    found = _QA_LINE.match(text)
    if found and len(squeeze(found.group(2))) >= 2:
        return Note(_clean(found.group(1)), found.group(2).strip(), url)

    found = _LABEL.match(text)
    if found:
        return Note(_clean(found.group(1)), found.group(2).strip(), url)

    if (force or not asks(text)) and len(squeeze(text)) >= (2 if force else MIN_STATEMENT):
        topic = _CLAUSE.split(text, maxsplit=1)[0].strip()
        whole = len(squeeze(text)) <= WHOLE_PHRASE_MAX
        if not 2 <= len(squeeze(topic)) <= 15:
            topic = text if whole else text[:15]
        more = [text] if whole and squeeze(text) != squeeze(topic) else []
        return Note(topic, text, url, guessed=True, more=more)
    return None


def _clean(question: str) -> str:
    return question.strip().rstrip("？?：:").strip()


def which_pending(text: str, waiting: list[tuple[int, str]]) -> int | None:
    """The waiting question a line answers, when it repeats enough of exactly one of them. waiting is
    (id, question) pairs. An answer usually says the thing it is about: 生活费一个月大概 RM2000."""
    said = tokens(text)
    scores = []
    for pid, question in waiting:
        asked = tokens(question)
        if asked:
            scores.append((len(asked & said) / len(asked), pid))
    scores.sort(reverse=True)
    if not scores or scores[0][0] < ANSWERS_FROM:
        return None
    if len(scores) > 1 and scores[0][0] - scores[1][0] < ANSWERS_LEAD:
        return None
    return scores[0][1]


_RANGE = re.compile(r"#?(\d+)\s*(?:-|~|－|到|至)\s*#?(\d+)")
_NUMBER = re.compile(r"\d+")
ALL = ("全部", "所有", "all", "全都", "全部待答")


def numbers(rest: str) -> list[int] | None:
    """The ids in 「忽略 123 124 125」, 「忽略 123-130」 or 「忽略 123、125」; [] for 全部; None when there is none."""
    rest = rest.strip()
    if rest.lower() in ALL:
        return []
    out: list[int] = []
    for a, b in _RANGE.findall(rest):
        lo, hi = sorted((int(a), int(b)))
        out.extend(range(lo, hi + 1))
    out.extend(int(n) for n in _NUMBER.findall(_RANGE.sub(" ", rest)))
    return list(dict.fromkeys(out)) or None
