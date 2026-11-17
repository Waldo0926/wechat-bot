"""The Q&A files in qa/ as one knowledge base: every phrasing must find its own pair, and find it surely.

Two pairs taught with the same or nearly the same phrasing answer each other's questions, or turn both into
"你问的是不是…". This catches it when a file is edited, before it is imported on the server.
"""
import json
from pathlib import Path

import pytest

from wxbot import config
from wxbot.kb import KB, clear_lead, squeeze

QA_DIR = Path(__file__).resolve().parent.parent / "qa"
FILES = sorted(QA_DIR.glob("*.json"))


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    kb = KB(tmp_path_factory.mktemp("seeds") / "kb.sqlite")
    owner: dict[str, set[int]] = {}
    phrasings: list[tuple[int, str]] = []
    for file in FILES:
        for item in json.loads(file.read_text(encoding="utf-8")):
            qa_id = kb.add_qa(item["phrases"][0], item["answer"], item.get("url"))
            for phrase in item["phrases"][1:]:
                kb.add_phrase(qa_id, phrase)
            for phrase in item["phrases"]:
                owner.setdefault(squeeze(phrase), set()).add(qa_id)
                phrasings.append((qa_id, phrase))
    return kb, owner, phrasings


def test_there_are_seed_files():
    assert FILES and all(json.loads(f.read_text(encoding="utf-8")) for f in FILES)


def test_no_phrasing_belongs_to_two_pairs(seeded):
    _, owner, _ = seeded
    assert {key: ids for key, ids in owner.items() if len(ids) > 1} == {}


def test_every_phrasing_finds_its_own_pair_surely(seeded):
    kb, _, phrasings = seeded
    lost = []
    for qa_id, phrase in phrasings:
        found = kb.match_qa(phrase)
        sure = (found and found[0].id == qa_id and found[0].score >= config.QA_STRONG
                and clear_lead(found, config.QA_MARGIN))
        if not sure:
            lost.append((phrase, [(m.id, round(m.score, 2)) for m in found[:2]]))
    assert lost == []


def test_answers_fit_one_wechat_reply_and_carry_a_link(seeded):
    for file in FILES:
        for item in json.loads(file.read_text(encoding="utf-8")):
            assert len(item["answer"].encode()) <= config.REPLY_BYTES, item["phrases"][0]
    # The pairs written from the parents page all name the page they were checked against.
    for item in json.loads((QA_DIR / "parents-topics.json").read_text(encoding="utf-8")):
        assert item["url"].startswith("https://monashhub.secureview.tech/parents#"), item["phrases"][0]
        assert "https://" in item["answer"] or "MonashGuide" in item["answer"], item["phrases"][0]
