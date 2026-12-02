"""Admin-only natural-language help and management intents (rules + optional LLM with 1/0 confirmation)."""
import asyncio
import json

import pytest

from wxbot import admin_nlp, brain as brain_mod, config, hub, llm
from wxbot.brain import Brain
from wxbot.kb import KB

ADMIN, USER = "admin@im.wechat", "mp:student_1"


@pytest.fixture
def b(tmp_path, monkeypatch):
    async def no_hub(http, q, *a, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    return Brain(KB(tmp_path / "kb.sqlite"), http=None, admins={ADMIN})


def say(b, who, text):
    return asyncio.run(b.handle(who, text))


def test_non_admin_never_triggers_admin_help_or_commands(b, monkeypatch):
    b.kb.add_qa("图书馆几点关门", "晚上十点")
    called = []

    async def spy_llm(*a, **kw):
        called.append(True)
        return llm.Reply('{"action": "confirm_delete_qa", "id": 1}', 1, 1, 0.1)
    monkeypatch.setattr(llm, "chat", spy_llm)
    monkeypatch.setattr(config, "LLM_KEY", "fake-key")
    b.http = object()

    for phrase in ("有哪些指令", "怎么拉黑一个人", "看看黑名单", "把 #1 删掉", "把图书馆那条删掉"):
        outs = say(b, USER, phrase)
        assert all("管理命令" not in o.text and "确认删除" not in o.text and "黑名单" not in o.text for o in outs)
    assert b.kb.count("qa") == 1
    assert called == []


def test_admin_can_ask_for_commands_and_topic_help(b):
    assert "管理命令" in say(b, ADMIN, "有哪些指令？")[0].text
    assert "管理命令" in say(b, ADMIN, "我忘了命令怎么用了")[0].text
    assert "拉黑 编号" in say(b, ADMIN, "怎么拉黑一个人？")[0].text
    assert "删 编号" in say(b, ADMIN, "怎么删问答？")[0].text
    assert "同义词" in say(b, ADMIN, "怎么加同义词")[0].text
    assert "关注语" in say(b, ADMIN, "怎么改关注语")[0].text


def test_admin_natural_read_queries(b):
    b.kb.add_qa("图书馆几点关门", "晚上十点")
    assert "没有待答" in say(b, ADMIN, "看看待答")[0].text
    assert "黑名单里没有人" in say(b, ADMIN, "拉黑了谁？")[0].text
    assert "问答 1 组" in say(b, ADMIN, "看看统计")[0].text
    assert "晚上十点" in say(b, ADMIN, "看看第 1 条")[0].text


def test_admin_rule_writes_require_confirmation_and_support_undo(b):
    qa_id = b.kb.add_qa("图书馆几点关门", "工作日晚上十点")
    b.kb.add_phrase(qa_id, "图书馆开到几点")

    # Append -> cancel with 0 leaves DB unchanged.
    preview = say(b, ADMIN, f"给 #{qa_id} 补充 周末晚上六点")[0].text
    assert "确认修改" in preview and "周末晚上六点" in preview
    assert "取消" in say(b, ADMIN, "0")[0].text
    assert b.kb.get_qa(qa_id)["answer"] == "工作日晚上十点"

    # Append -> confirm with 1 -> undo restores original.
    say(b, ADMIN, f"给 #{qa_id} 补充 周末晚上六点")
    assert "已更新" in say(b, ADMIN, "1")[0].text
    assert b.kb.get_qa(qa_id)["answer"] == "工作日晚上十点\n周末晚上六点"
    assert "恢复" in say(b, ADMIN, "撤销")[0].text
    assert b.kb.get_qa(qa_id)["answer"] == "工作日晚上十点"

    # Replace -> confirm with 1.
    assert "确认修改" in say(b, ADMIN, f"把 #{qa_id} 改成 每天晚上九点")[0].text
    assert "已更新" in say(b, ADMIN, "1")[0].text
    assert b.kb.get_qa(qa_id)["answer"] == "每天晚上九点"

    # Delete -> confirm with 1 -> undo recreates QA with both phrases.
    assert "确定要删除" in say(b, ADMIN, f"把 #{qa_id} 删掉")[0].text
    assert b.kb.count("qa") == 1
    assert "已删除" in say(b, ADMIN, "1")[0].text
    assert b.kb.count("qa") == 0
    assert "已恢复" in say(b, ADMIN, "撤销")[0].text
    assert b.kb.count("qa") == 1 and b.kb.count("qa_phrase") == 2


def test_admin_natural_moderation_with_confirmation(b):
    say(b, USER, "食堂哪家好吃")
    pid = b.kb.open_pending()[0]["id"]

    assert "确认执行" in say(b, ADMIN, f"把 {pid} 那个人以后别转给我了")[0].text
    assert b.kb.user_mode(USER) is None
    assert "不转人工" in say(b, ADMIN, "1")[0].text
    assert b.kb.user_mode(USER) == "no_forward"

    assert "确认执行" in say(b, ADMIN, f"把 {pid} 拉黑")[0].text
    assert "已拉黑" in say(b, ADMIN, "1")[0].text
    assert b.kb.user_mode(USER) == "muted"

    assert "确认执行" in say(b, ADMIN, "把黑名单第 1 个解封")[0].text
    assert "已解除" in say(b, ADMIN, "1")[0].text
    assert b.kb.user_mode(USER) is None


def test_admin_llm_partial_edit_and_safety_guards(b, monkeypatch):
    qa_id = b.kb.add_qa("补办学生证多少钱", "去 Student Services 补办，费用 RM50，旧网址 https://old.example")
    monkeypatch.setattr(config, "LLM_KEY", "fake-key")
    b.http = object()

    replies = []

    async def fake_chat(http, messages, **kw):
        return llm.Reply(replies.pop(0), 10, 10, 0.2)
    monkeypatch.setattr(llm, "chat", fake_chat)

    # 1) Fuzzy partial edit without ID: LLM sees matched_qa, trims old link and changes RM50 -> RM80.
    replies.append(json.dumps({
        "action": "confirm_update_qa",
        "id": qa_id,
        "answer": "去 Student Services 补办，费用 RM80",
        "url": None,
    }))
    preview = say(b, ADMIN, "把学生证补办那条里的 RM50 改成 RM80，再把旧网址去掉")[0].text
    assert f"确认修改 #{qa_id}" in preview and "RM80" in preview
    assert "old.example" not in preview.split("改后：", 1)[1]
    assert b.kb.get_qa(qa_id)["answer"].endswith("old.example")      # not written yet
    assert "已更新" in say(b, ADMIN, "1")[0].text
    assert b.kb.get_qa(qa_id)["answer"] == "去 Student Services 补办，费用 RM80"

    # 2) Student test question does NOT trigger LLM at all.
    called = []

    async def fail_if_called(*a, **kw):
        called.append(True)
        raise AssertionError("LLM must not be called for normal student test questions")
    monkeypatch.setattr(llm, "chat", fail_if_called)
    assert "RM80" in say(b, ADMIN, "补办学生证多少钱")[0].text
    assert called == []

    # 3) Disallowed command or bad JSON from LLM is safely rejected.
    assert admin_nlp._validate({"action": "run", "cmd": "删", "rest": "1"}) is None
    assert admin_nlp._validate({"action": "confirm_cmd", "cmd": "exec", "rest": "rm -rf"}) is None
    assert admin_nlp._extract_json("not json at all") is None


def test_admin_llm_override_settings(monkeypatch):
    monkeypatch.setattr(config, "LLM_BASE", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(config, "LLM_KEY", "groq-key")
    monkeypatch.setattr(config, "LLM_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setattr(config, "ADMIN_LLM_BASE", "")
    monkeypatch.setattr(config, "ADMIN_LLM_KEY", "")
    monkeypatch.setattr(config, "ADMIN_LLM_MODEL", "")
    opts = admin_nlp._admin_llm_opts()
    assert opts["base"] == "https://api.groq.com/openai/v1" and opts["key"] == "groq-key"

    monkeypatch.setattr(config, "ADMIN_LLM_BASE", "https://open.bigmodel.cn/api/paas/v4")
    monkeypatch.setattr(config, "ADMIN_LLM_KEY", "zhipu-key")
    monkeypatch.setattr(config, "ADMIN_LLM_MODEL", "glm-5.3-flash")
    opts2 = admin_nlp._admin_llm_opts()
    assert opts2["base"] == "https://open.bigmodel.cn/api/paas/v4" and opts2["model"] == "glm-5.3-flash"
    assert "管理命令" in brain_mod.ADMIN_HELP


def test_smart_owner_note_finds_existing_qa_and_enriches_with_phrases(b, monkeypatch):
    # Reproduces the exact screenshot case: #1 is "签证怎么续签", owner sends a plain paragraph about i-Kad renewal.
    visa_id = b.kb.add_qa("签证怎么续签", "提前三个月在 SORS 提交续签申请。")
    monkeypatch.setattr(config, "LLM_KEY", "fake-key")
    b.http = object()

    seen_prompts = []

    async def fake_chat(http, messages, **kw):
        seen_prompts.append(messages[-1]["content"])
        return llm.Reply(json.dumps({
            "action": "confirm_update_qa",
            "id": visa_id,
            "answer": "提前三个月在 SORS 提交续签申请。续签包括了续 i-Kad，续签费用已包含工本费，完成后会通知领取。",
            "add_phrases": ["续 i-Kad", "续签包括 i-Kad 吗"],
            "alt_phrases": ["续 i-Kad 怎么办理", "续签包括 i-Kad 吗"],
            "url": None,
        }), 10, 20, 0.2)
    monkeypatch.setattr(llm, "chat", fake_chat)

    preview = say(b, ADMIN, "续签包括了续 i-Kad，在续签完成后一段时间才会通知取 i-Kad，续签费用里已包括了工本费")[0].text
    # Context snapshot included existing #1 via phrasing/full-text search!
    assert "签证怎么续签" in seen_prompts[0]
    assert f"确认修改 #{visa_id}" in preview and "续 i-Kad" in preview and "回 2：不改旧条" in preview
    assert b.kb.count("qa") == 1                                      # did NOT blindly create #2

    # Confirm with 1 -> updates #1 AND adds new trigger phrasings!
    done = say(b, ADMIN, "1")[0].text
    assert f"#{visa_id} 已更新" in done and "续 i-Kad" in b.kb.phrases(visa_id)
    assert b.kb.count("qa") == 1


def test_smart_owner_note_without_llm_still_catches_existing_topic_by_full_text(b):
    # Even with http=None (no LLM), a guessed note sharing topic words with an existing Q&A asks before creating new.
    b.kb.add_qa("签证怎么续签", "提前三个月在 SORS 上提交续签申请。")
    out = say(b, ADMIN, "续签包括了续 i-Kad，在续签完成后会通知领取")[0].text
    assert "像是同一件事" in out and "回 2：接在现有答案后面" in out
    assert b.kb.count("qa") == 1


def test_admin_can_fix_phrases_directly_by_rule_or_quote_and_undo(b):
    qa_id = b.kb.add_qa("非一年签证的同学也需要跟续学生", "需要跟学生签证一样提前在 SORS 续 i-Kad。")

    # Direct rule command to replace ugly auto-guessed phrasing.
    preview = say(b, ADMIN, f"把 #{qa_id} 的问法改成 怎么续 i-Kad / i-Kad 怎么续签")[0].text
    assert "原问法：非一年签证的同学也需要跟续学生" in preview and "新问法：怎么续 i-Kad / i-Kad 怎么续签" in preview
    assert "已更新" in say(b, ADMIN, "1")[0].text
    assert b.kb.phrases(qa_id) == ["怎么续 i-Kad", "i-Kad 怎么续签"]

    # Undo restores original phrasing.
    assert "恢复成原来的了" in say(b, ADMIN, "撤销")[0].text
    assert b.kb.phrases(qa_id) == ["非一年签证的同学也需要跟续学生"]

