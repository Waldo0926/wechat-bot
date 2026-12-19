"""The research archive and the record of the owner's knowledge base decisions."""
import asyncio
import json

from wxbot import config, study
from wxbot.brain import Brain
from wxbot.kb import KB, research_id

ADMIN, USER = "admin@im.wechat", "mp:openid1"
DAY = 86400


def test_archive_is_off_without_a_salt(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESEARCH_SALT", "")
    kb = KB(tmp_path / "kb.sqlite")
    kb.log(USER, "签证怎么续", "miss")
    assert research_id(USER) == ""
    assert kb.db.execute("SELECT COUNT(*) FROM research_log").fetchone()[0] == 0


def test_archive_keeps_no_user_id_and_outlives_the_log(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESEARCH_SALT", "test-salt")
    kb = KB(tmp_path / "kb.sqlite")
    kb.log(USER, "签证怎么续", "miss")
    row = kb.db.execute("SELECT * FROM research_log").fetchone()
    assert row["person"] == research_id(USER) and USER not in row["person"] and "openid1" not in row["person"]
    assert row["question"] == "签证怎么续" and row["route"] == "miss"

    kb.db.execute("UPDATE log SET at=at-?", (120 * DAY,))
    kb.db.execute("UPDATE research_log SET at=at-?", (120 * DAY,))
    removed = kb.purge(config.LOG_DAYS, config.OUTBOX_DAYS)
    assert removed["log"] == 1 and removed["research"] == 0          # past LOG_DAYS, inside RESEARCH_DAYS
    kb.db.execute("UPDATE research_log SET at=at-?", (config.RESEARCH_DAYS * DAY,))
    assert kb.purge(config.LOG_DAYS, config.OUTBOX_DAYS)["research"] == 1


def test_same_person_in_group_and_private_chat_gets_one_id_and_forgetting_removes_both(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESEARCH_SALT", "test-salt")
    kb = KB(tmp_path / "kb.sqlite")
    kb.log("pc:room1|wxid_a", "在群里问的", "qa")
    kb.log("pc:wxid_a", "私聊问的", "qa")
    kb.log("pc:wxid_b", "别人问的", "qa")
    assert research_id("pc:room1|wxid_a") == research_id("pc:wxid_a") != research_id("pc:wxid_b")
    kb.forget_user("pc:wxid_a")
    left = [r["question"] for r in kb.db.execute("SELECT question FROM research_log")]
    assert left == ["别人问的"]


def test_the_salt_changes_the_id(monkeypatch):
    monkeypatch.setattr(config, "RESEARCH_SALT", "one")
    a = research_id(USER)
    monkeypatch.setattr(config, "RESEARCH_SALT", "two")
    assert a != research_id(USER)


def _brain(tmp_path):
    return Brain(KB(tmp_path / "kb.sqlite"), http=None, admins={ADMIN})


def test_proposal_decisions_record_when_and_how(tmp_path):
    b = _brain(tmp_path)
    kb = b.kb
    qa = kb.add_qa("签证怎么续", "到期前三个月在 Student Pass 页面申请")
    gone = kb.add_qa("旧问题", "旧答案")
    p_single = kb.add_proposal("add_phrase", qa, "常见问法", phrase="准证怎么续期")
    p_bulk1 = kb.add_proposal("add_phrase", qa, "常见问法", phrase="sp 续签流程")
    p_bulk2 = kb.add_proposal("update_qa", gone, "官网改了", answer="新答案")
    kb.delete_qa(gone)

    asyncio.run(b.handle(ADMIN, f"采纳 P{p_single}"))
    asyncio.run(b.handle(ADMIN, "采纳 全部"))

    rows = {r["id"]: r for r in kb.db.execute("SELECT * FROM kb_proposal")}
    assert rows[p_single]["status"] == "approved" and rows[p_single]["decided_via"] == "single"
    assert rows[p_bulk1]["status"] == "approved" and rows[p_bulk1]["decided_via"] == "bulk"
    assert rows[p_bulk2]["status"] == "rejected" and rows[p_bulk2]["decided_via"] == "auto"   # target was gone
    assert all(r["decided_at"] >= r["created_at"] for r in rows.values())


def test_old_databases_get_the_new_columns(tmp_path):
    path = tmp_path / "kb.sqlite"
    kb = KB(path)
    kb.db.execute("ALTER TABLE kb_proposal DROP COLUMN decided_at")
    kb.db.execute("ALTER TABLE kb_proposal DROP COLUMN decided_via")
    kb.db.close()
    cols = {r["name"] for r in KB(path).db.execute("PRAGMA table_info(kb_proposal)")}
    assert {"decided_at", "decided_via"} <= cols


def test_owner_pick_and_undo_are_recorded(tmp_path):
    b = _brain(tmp_path)
    kb = b.kb
    asyncio.run(b.handle(ADMIN, "学生证丢了怎么办？去 Student Services 补办"))
    asyncio.run(b.handle(ADMIN, "学生证丢了怎么办？去 Student Services 补办，要带护照"))
    asyncio.run(b.handle(ADMIN, "1"))
    asyncio.run(b.handle(ADMIN, "撤销"))
    events = [(r["action"], json.loads(r["detail"])) for r in kb.db.execute("SELECT * FROM kb_event ORDER BY id")]
    picks = [d for a, d in events if a == "owner_choice"]
    assert picks and picks[0]["pick"] == 1 and picks[0]["kind"] == "merge" and picks[0]["waited_s"] >= 0
    assert [d["what"] for a, d in events if a == "undo"] == ["restore"]


def test_research_export_writes_every_file_without_answer_text(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESEARCH_SALT", "test-salt")
    kb = KB(tmp_path / "kb.sqlite")
    qa = kb.add_qa("签证怎么续", "这段答案文字不应出现在导出里")
    kb.update_qa(qa, "改过的答案文字也不应出现", None)
    kb.add_proposal("add_phrase", qa, "常见问法", phrase="准证续期")
    kb.note_event("undo", qa, what="restore")
    kb.log(USER, "签证怎么续", "qa")
    counts = study.export_research(kb, tmp_path / "out")
    assert counts == {"questions": 1, "qa": 1, "revisions": 1, "proposals": 1, "events": 1}
    text = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "out").glob("*.jsonl"))
    assert "答案文字" not in text and USER not in text
    event = json.loads((tmp_path / "out" / "events.jsonl").read_text(encoding="utf-8"))
    assert event["detail"] == {"what": "restore"}
