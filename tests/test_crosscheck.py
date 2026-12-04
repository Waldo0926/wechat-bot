"""Taught answers compared with the official pages (wxbot/crosscheck.py) and listed in the 22:00 digest."""
import time

from wxbot import crosscheck
from wxbot.brain import Brain
from wxbot.chunks import Chunks, Doc
from wxbot.kb import KB
from wxbot.retrieve import Retriever

ADMIN = "admin@im.wechat"
FEE_URL = "https://www.monash.edu.my/visa-fee"


def test_facts_reads_money_shares_lengths_of_time_and_years():
    f = crosscheck.facts("续签费用 RM 1,060，要在 14 个工作日内交，逾期罚 20%，2025 年起执行。")
    assert f["money"] == {"1060"} and f["percent"] == {"20"} and f["span:workday"] == {"14"}
    assert f["year"] == {"2025"}
    assert crosscheck.facts("提前 3 months 申请")["span:month"] == {"3"}
    assert crosscheck.facts("没有数字的句子。") == {}


def test_disagree_only_on_the_same_kind_of_fact():
    assert crosscheck.disagree({"money": {"1060"}}, {"money": {"1200"}}) == "money"
    assert crosscheck.disagree({"money": {"1060"}}, {"money": {"1060", "50"}}) is None
    assert crosscheck.disagree({"money": {"1060"}}, {"percent": {"10"}}) is None
    # A year is only behind when every year the answer names is earlier than the page's.
    assert crosscheck.disagree({"year": {"2025"}}, {"year": {"2026"}}) == "year"
    assert crosscheck.disagree({"year": {"2025", "2026"}}, {"year": {"2026"}}) is None


def _kb(tmp_path, official):
    kb = KB(tmp_path / "kb.sqlite")
    qa = kb.add_qa("学生签证续签要多少钱", "学生签证续签费用是 RM 1,060，在 EMGS 网站缴纳。")
    Chunks(kb).sync("hub_faq", [Doc("hub_faq", "fee", 0, FEE_URL, "学生签证续签费用", official)])
    return kb, qa


def test_a_taught_amount_the_official_page_no_longer_says_is_found(tmp_path):
    kb, qa = _kb(tmp_path, "答：学生签证续签费用是 RM 1,200，在 EMGS 网站缴纳。")
    found = crosscheck.check_qa(kb, Retriever(kb), qa)
    assert [(f.qa_id, f.kind, f.url) for f in found] == [(qa, "money", FEE_URL)]
    assert "1,060" in found[0].ours and "1,200" in found[0].theirs


def test_the_same_amount_or_an_unrelated_sentence_is_not_reported(tmp_path):
    kb, qa = _kb(tmp_path, "答：学生签证续签费用是 RM 1,060，在 EMGS 网站缴纳。")
    assert crosscheck.check_qa(kb, Retriever(kb), qa) == []
    kb2, qa2 = _kb(tmp_path / "b", "答：图书馆每天开放到晚上 10 点，押金 RM 50。")
    assert crosscheck.check_qa(kb2, Retriever(kb2), qa2) == []


def test_the_digest_lists_a_disagreement_once_and_moves_on(tmp_path):
    kb, qa = _kb(tmp_path, "答：学生签证续签费用是 RM 1,200，在 EMGS 网站缴纳。")
    b = Brain(kb, http=object(), admins={ADMIN})
    digest = b.auto_digest(time.time() - 86400)
    assert "可能过期的问答（1 条" in digest and f"#{qa}「" in digest and "RM 1,200" in digest and FEE_URL in digest
    assert "改 编号 新答案" in digest
    # Seen once: the next night says nothing about it.
    assert b.auto_digest(time.time() - 86400) is None


def test_nightly_checks_a_share_each_night_and_wraps_around(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    ids = [kb.add_qa(f"问题{i}", f"答案{i}") for i in range(5)]
    Chunks(kb).sync("hub_faq", [Doc("hub_faq", "x", 0, None, "t", "答：无关内容。")])
    r = Retriever(kb)
    crosscheck.nightly(kb, r, per_night=3)
    assert kb.kv_get("crosscheck_next") == str(ids[2] + 1)
    crosscheck.nightly(kb, r, per_night=3)
    assert kb.kv_get("crosscheck_next") == str(ids[0] + 1)      # the last two, then back to the first
