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
    kb, qa = _kb(tmp_path, "学生签证续签费用 | RM 1,200，在 EMGS 网站缴纳。")
    b = Brain(kb, http=object(), admins={ADMIN})
    digest = b.auto_digest(time.time() - 86400)
    assert "可能过期的问答（1 条" in digest and f"#{qa}「" in digest and "RM 1,200" in digest and FEE_URL in digest
    assert "待你确认的优化建议" not in digest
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


def test_qa_conflict_guard_detects_duplicates_and_possible_supersede(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    qa_id = kb.add_qa("学生签证续签要多少钱", "马来西亚学生签证续签费用是 RM 1,060，请在到期前三个月在 EMGS 网站缴费。")

    dup = kb.check_qa_conflict("换个问法：签证续费多少钱", "马来西亚学生签证续签费用是 RM 1,060，请在到期前三个月在 EMGS 网站缴费。")
    assert dup["kind"] == "duplicate_answer" and dup["qa_id"] == qa_id

    near_q = kb.check_qa_conflict("学生签证续签要多少钱？", "今年涨到了 RM 1,200。")
    assert near_q["kind"] == "possible_missing_supersede" and near_q["qa_id"] == qa_id

    near_a = kb.check_qa_conflict("新问题标题完全不同", "马来西亚学生签证续签费用改为 RM 1,200，请在到期前三个月在 EMGS 网站缴费。")
    assert near_a["kind"] == "possible_missing_supersede" and near_a["qa_id"] == qa_id

    assert kb.check_qa_conflict("图书馆几点开门", "工作日早上八点开门，周末十点开门。")["kind"] == "safe"


def test_teach_command_blocks_exact_duplicate_and_warns_near_supersede(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    b = Brain(kb, http=None, admins={ADMIN})
    import asyncio
    first = asyncio.run(b.handle(ADMIN, "教 签证续签多少钱 | 续签费用 RM 1,060，在 EMGS 缴费 | https://www.monash.edu.my/visa"))[0].text
    assert "✅ 记住了 #1" in first

    dup = asyncio.run(b.handle(ADMIN, "教 EMGS 续签交多少 | 续签费用 RM 1,060，在 EMGS 缴费"))[0].text
    assert "完全一致，未重复新增" in dup and "也问 1" in dup
    assert kb.count("qa") == 1

    warn = asyncio.run(b.handle(ADMIN, "教 签证续签多少钱啊 | 最新续签费用是 RM 1,200"))[0].text
    assert "✅ 记住了 #2" in warn and "高度相似" in warn and "改 1 新答案" in warn


def test_crosscheck_queues_update_proposal_and_supports_rollback(tmp_path):
    kb, qa = _kb(tmp_path, "答：学生签证续签费用是 RM 1,200，在 EMGS 网站缴纳。")
    b = Brain(kb, http=object(), admins={ADMIN})
    digest = b.auto_digest(time.time() - 86400)
    assert "待你确认的优化建议（1 条" in digest and "官网核对(money)" in digest and FEE_URL in digest
    assert "可能过期的问答" not in digest
    props = kb.open_proposals()
    assert len(props) == 1 and props[0]["kind"] == "update_qa" and "RM 1,200" in props[0]["answer"]

    import asyncio
    applied = asyncio.run(b.handle(ADMIN, f"采纳 P{props[0]['id']}"))[0].text
    assert f"已更新 #{qa}" in applied
    assert "RM 1,200" in kb.get_qa(qa)["answer"]
    assert "RM 1,060" in asyncio.run(b.handle(ADMIN, f"历史 {qa}"))[0].text
    reverted = asyncio.run(b.handle(ADMIN, f"回滚 {qa}"))[0].text
    assert f"#{qa} 换回了第" in reverted and "RM 1,060" in kb.get_qa(qa)["answer"]


def test_itemized_fee_row_is_not_flagged_when_page_confirms_total(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    qa = kb.add_qa(
        "学生签证多少钱",
        "新生办理马来西亚学生签证（Student Pass），学校官网列出的总费用约 RM2,515，有效期 12 个月。",
        url="https://monashhub.secureview.tech/parents#cost",
    )
    official_page = (
        "新生办理马来西亚学生签证（Student Pass）费用约 RM2,515。\n"
        "学生签证（Student Pass）费用 | RM60\n"
    )
    Chunks(kb).sync("hub_guide", [Doc("hub_guide", "visa", 0, FEE_URL, "新生学生签证", official_page)])
    assert crosscheck.check_qa(kb, Retriever(kb), qa) == []


def test_table_row_mismatch_alerts_but_does_not_queue_raw_table_proposal(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    qa = kb.add_qa(
        "房租多少钱",
        "· 房租：每月 RM500 起",
        url="https://monashhub.secureview.tech/parents#cost",
    )
    Chunks(kb).sync(
        "hub_guide",
        [Doc("hub_guide", "living", 0, FEE_URL, "房租多少钱", "每月租金 | 从 RM800 - RM1,500")],
    )
    findings = crosscheck.check_qa(kb, Retriever(kb), qa)
    assert len(findings) == 1 and findings[0].kind == "money"
    assert crosscheck.queue_proposals(kb, findings) == []
    assert kb.open_proposals() == []


def test_queue_proposals_preserves_existing_curated_url(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    curated = "https://monashhub.secureview.tech/parents#cost"
    qa = kb.add_qa("学生签证续签要多少钱", "学生签证续签费用是 RM 1,060，在 EMGS 网站缴纳。", url=curated)
    Chunks(kb).sync("hub_faq", [Doc("hub_faq", "fee", 0, FEE_URL, "学生签证续签费用", "答：学生签证续签费用是 RM 1,200，在 EMGS 网站缴纳。")])
    findings = crosscheck.check_qa(kb, Retriever(kb), qa)
    pids = crosscheck.queue_proposals(kb, findings)
    assert len(pids) == 1
    assert kb.get_proposal(pids[0])["url"] == curated


def test_propose_update_cli_helper_and_full_proposal_preview(tmp_path):
    from wxbot.__main__ import _propose_update
    from wxbot import config

    kb = KB(tmp_path / "kb.sqlite")
    curated = "https://monashhub.secureview.tech/parents#cost"
    qa = kb.add_qa("一个月生活费大概多少", "· 房租：每月 RM800 至 RM1,500", url=curated)
    long_new_answer = "学校官网给的参考价格（2026-12-15 核对）：\n· 房租：每月 RM900 至 RM1,600\n· 租房押金：RM1,500 至 RM2,500\n实际花费跟住宿选择和个人习惯有关"
    assert len(long_new_answer) > 80

    # Too long is rejected.
    too_long = _propose_update(kb, qa_id=qa, reason="官网更新", answer="字" * config.REPLY_BYTES)
    assert too_long["status"] == "too_long" and too_long["proposal_id"] is None

    # Valid proposal preserves curated URL and respects mark_shown in auto_digest.
    queued = _propose_update(
        kb,
        qa_id=qa,
        reason="官网更新(Money Matters)：房租上调至 RM900 至 RM1,600",
        answer=long_new_answer,
        mark_shown=True,
    )
    assert queued["status"] == "queued"
    pid = queued["proposal_id"]
    assert kb.get_proposal(pid)["url"] == curated

    b = Brain(kb, http=object(), admins={ADMIN})
    assert b.auto_digest(time.time() - 86400) is None

    # Duplicate proposal is rejected.
    dup = _propose_update(kb, qa_id=qa, reason="重复", answer=long_new_answer)
    assert dup["status"] == "duplicate"

    import asyncio
    preview = asyncio.run(b.handle(ADMIN, f"建议 P{pid}"))[0].text
    assert f"P{pid}" in preview and "RM900 至 RM1,600" in preview and "实际花费跟住宿选择和个人习惯有关" in preview and curated in preview
    applied = asyncio.run(b.handle(ADMIN, f"采纳 P{pid}"))[0].text
    assert f"已更新 #{qa}" in applied and "RM900 至 RM1,600" in kb.get_qa(qa)["answer"]
    undone = asyncio.run(b.handle(ADMIN, "撤销"))[0].text
    assert "RM800 至 RM1,500" in kb.get_qa(qa)["answer"] and "恢复成原来的答案" in undone
