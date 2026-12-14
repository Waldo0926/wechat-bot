"""Taught answers checked against the official pages, to find the ones that went out of date.

A taught answer is the owner's own words, written once. The official pages change: a fee goes up, a deadline
moves, next year's dates come out. Nothing tells the owner. There is no oracle for "is this answer still
right", but there is a second source that answers the same question, so the two can be compared, as in
differential testing (DLLens, Li et al., TOSEM 2025, which compares one deep learning library with another
that should behave the same). Here a fact in a taught answer is compared with the closest sentence about the
same thing on an official page (the Hub's guides and FAQ). When they name a different amount of money, a
different share or length of time, or only an earlier year, the pair is listed in the 22:00 digest. It does
not change anything: the owner reads both and decides.

No model is used. Facts are read with patterns, and sentences are paired by how many character pairs they
share, so a disagreement is only reported when both sentences clearly talk about the same thing.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from .kb import KB
from .retrieve import Retriever

OFFICIAL = ("hub_guide", "hub_faq")
SIMILAR = 0.35           # share of character pairs two sentences must have in common to be about the same thing
PER_NIGHT = 30           # taught answers checked each night; the rest wait for the next nights
SEEN_KEEP = 300          # disagreements already reported, so the same one is not listed every night

_MONEY = re.compile(r"(?:RM|MYR|AUD|A\$|\$)\s?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s?(?:令吉|马币|澳元|ringgit)", re.I)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s?(?:%|％|percent)", re.I)
_SPAN = re.compile(r"(\d+(?:\.\d+)?)\s?(个?工作日|working\s+days?|天|日|周|星期|个月|weeks?|days?|months?)", re.I)
_YEAR = re.compile(r"(?<!\d)(20\d\d)(?!\d)")
_SENTENCE = re.compile(r"[^。！？!?\n]+[。！？!?]?")

_UNIT = {"天": "day", "日": "day", "day": "day", "days": "day", "周": "week", "星期": "week", "week": "week",
         "weeks": "week", "个月": "month", "month": "month", "months": "month"}


def _num(s: str) -> str:
    return s.replace(",", "").rstrip("0").rstrip(".") if "." in s else s.replace(",", "")


def facts(sentence: str) -> dict[str, set[str]]:
    """{kind: values}: money, percent, a length of time per unit ("span:day"), year."""
    out: dict[str, set[str]] = {}
    for m in _MONEY.finditer(sentence):
        out.setdefault("money", set()).add(_num(m.group(1) or m.group(2)))
    for m in _PERCENT.finditer(sentence):
        out.setdefault("percent", set()).add(_num(m.group(1)))
    for m in _SPAN.finditer(sentence):
        unit = m.group(2).lower()
        unit = "workday" if "工作日" in unit or "working" in unit else _UNIT.get(unit, unit)
        out.setdefault(f"span:{unit}", set()).add(_num(m.group(1)))
    years = set(_YEAR.findall(sentence))
    if years:
        out["year"] = years
    return out


def _pairs(text: str) -> set[str]:
    t = re.sub(r"[\s\W_]+", "", text.lower())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def similarity(a: str, b: str) -> float:
    """Share of the shorter sentence's character pairs that the other has too."""
    pa, pb = _pairs(a), _pairs(b)
    return len(pa & pb) / min(len(pa), len(pb)) if pa and pb else 0.0


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.findall(text) if len(s.strip()) >= 6]


def disagree(ours: dict[str, set[str]], theirs: dict[str, set[str]]) -> str | None:
    """The kind of fact two sentences about the same thing disagree on, or None."""
    for kind, values in ours.items():
        other = theirs.get(kind)
        if not other:
            continue
        if kind == "year":
            # Both years can hold ("2025 年起" next to "2026 年"); only an answer that names nothing but
            # earlier years than the official page is behind.
            if max(values) < min(other):
                return kind
        elif not values & other:
            return kind
    return None


@dataclass
class Finding:
    qa_id: int
    ours: str
    theirs: str
    url: str | None
    kind: str

    def key(self) -> str:
        return hashlib.sha1(f"{self.qa_id}\0{self.ours}\0{self.theirs}".encode()).hexdigest()[:12]


def _is_table_row(sentence: str) -> bool:
    """Extracted markdown/table rows contain pipes and must not be spliced verbatim into prose answers."""
    return "|" in sentence


def _page_facts(hits: list, target) -> dict[str, set[str]]:
    """Aggregate facts across all retrieved chunks from the same official page."""
    merged: dict[str, set[str]] = {}
    same_page = [h for h in hits if (target.url and h.url == target.url) or h is target]
    for h in same_page:
        for s in sentences(h.text):
            for kind, values in facts(s).items():
                merged.setdefault(kind, set()).update(values)
    return merged


def check_qa(kb: KB, retriever: Retriever, qa_id: int) -> list[Finding]:
    row = kb.get_qa(qa_id)
    phrases = kb.phrases(qa_id)
    if not row or not phrases:
        return []
    ours = [(s, f) for s in sentences(row["answer"]) if (f := facts(s))]
    if not ours:
        return []
    hits = retriever.search(f"{phrases[0]} {row['answer'][:80]}", limit=3, sources=OFFICIAL)
    official = [(s, h) for h in hits for s in sentences(h.text)]
    out = []
    for s, f in ours:
        best = max(official, key=lambda o: similarity(s, o[0]), default=None)
        if not best or similarity(s, best[0]) < SIMILAR:
            continue
        kind = disagree(f, facts(best[0]))
        if kind:
            if kind != "year":
                page_vals = _page_facts(hits, best[1]).get(kind, set())
                if f[kind] & page_vals:
                    continue
            out.append(Finding(qa_id, s, best[0], best[1].url, kind))
    return out


def nightly(kb: KB, retriever: Retriever, per_night: int = PER_NIGHT) -> list[Finding]:
    """Check the next `per_night` taught answers (owner's own, in id order, starting where the last night
    stopped) and return the disagreements not reported before."""
    ids = [r["id"] for r in kb.db.execute("SELECT id FROM qa WHERE source='owner' ORDER BY id")]
    if not ids:
        return []
    start = int(kb.kv_get("crosscheck_next") or 0)
    batch = [i for i in ids if i >= start][:per_night]
    if len(batch) < per_night:
        batch += [i for i in ids if i not in batch][:per_night - len(batch)]
    kb.kv_set("crosscheck_next", str(batch[-1] + 1))
    seen = [k for k in kb.kv_get("crosscheck_seen").split(",") if k]
    out = []
    for qa_id in batch:
        for f in check_qa(kb, retriever, qa_id):
            if f.key() not in seen:
                seen.append(f.key())
                out.append(f)
    kb.kv_set("crosscheck_seen", ",".join(seen[-SEEN_KEEP:]))
    return out


PROPOSAL_PREFIX = "官网核对("


def proposal_reason(f: Finding) -> str:
    """Canonical proposal reason string for a crosscheck finding."""
    return f"{PROPOSAL_PREFIX}{f.kind})：「{f.ours[:30]}」与官网不一致"


def queue_proposals(kb: KB, findings: list[Finding]) -> list[int]:
    """Turn single-sentence crosscheck findings into owner-reviewable update_qa proposals."""
    queued: list[int] = []
    for f in findings:
        if f.ours == f.theirs or _is_table_row(f.theirs):
            continue
        row = kb.get_qa(f.qa_id)
        if not row or row["answer"].count(f.ours) != 1:
            continue
        proposed = row["answer"].replace(f.ours, f.theirs, 1)
        if proposed == row["answer"]:
            continue
        main_q = (kb.phrases(f.qa_id) or [""])[0]
        if kb.check_qa_conflict(main_q, proposed, exclude_id=f.qa_id)["kind"] == "duplicate_answer":
            continue
        reason = proposal_reason(f)
        pid = kb.add_proposal(
            "update_qa",
            f.qa_id,
            reason,
            answer=proposed,
            url=row["url"] or f.url,
        )
        if pid is not None:
            queued.append(pid)
    return queued
