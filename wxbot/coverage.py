"""`python -m wxbot coverage`: ask the bot every question in eval/common-questions.txt and report the gaps.

The eval set (evaluate.py) scores answers against expected points, which someone has to write. This is the
cheaper question the owner asks more often: of the things students and parents actually send, which ones
would the bot answer, which would it guess at, and which would land in my chat? Nothing is written to the
knowledge base, the log or the pending list.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from . import triage
from .brain import Brain, is_about_me

QUESTIONS = Path(__file__).resolve().parent.parent / "eval" / "common-questions.txt"

ANSWERED, GUESS, FORWARDED, HELD = "answered", "guess", "forwarded", "held"


def load(path: Path = QUESTIONS) -> list[tuple[str, str]]:
    """(topic, question) for every question line; "## topic" lines name the topic, "# ..." is a comment."""
    topic, out = "", []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("##"):
            topic = line.lstrip("#").strip()
        elif line and not line.startswith("#"):
            out.append((topic, line))
    return out


async def outcome(brain: Brain, question: str) -> tuple[str, str]:
    """(answered | guess | forwarded | held, detail) for one question, as an ordinary user would get it."""
    if is_about_me(question):
        return ANSWERED, "intro"
    kind = triage.screen_early(question)
    if kind:
        return HELD, kind
    reply, route, detail = await brain.answer(question)
    if reply:
        return (GUESS if reply.startswith("你问的是不是") else ANSWERED), f"{route} {detail}".strip()
    kind = triage.screen_miss(question)
    return (HELD, kind) if kind else (FORWARDED, route)


async def report(brain: Brain, path: Path = QUESTIONS) -> str:
    rows = [(topic, q, *await outcome(brain, q)) for topic, q in load(path)]
    total = Counter(result for _, _, result, _ in rows)
    lines = [f"{len(rows)} questions: {total[ANSWERED]} answered, {total[GUESS]} guessed (你问的是不是), "
             f"{total[FORWARDED]} forwarded to the owner, {total[HELD]} held back", ""]
    for topic in dict.fromkeys(topic for topic, *_ in rows):
        mine = [row for row in rows if row[0] == topic]
        ok = sum(row[2] == ANSWERED for row in mine)
        lines.append(f"{topic}: {ok}/{len(mine)} answered")
    for label, result in (("Forwarded to the owner (teach these first)", FORWARDED),
                          ("Guessed (check the guess is the right one)", GUESS),
                          ("Held back by the screen (a real question here is a bug in triage.py)", HELD)):
        found = [row for row in rows if row[2] == result]
        if found:
            lines += ["", f"{label}:"]
            lines += [f"  [{topic}] {q}" + (f"  ({detail})" if result != FORWARDED else "")
                      for topic, q, _, detail in found]
    return "\n".join(lines)
