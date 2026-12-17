"""The 22:00 digest, the weekly digest and the 待答 reminder only count as sent once they really went out."""
import asyncio
import time

import pytest

from wxbot import bot as bot_mod, config, hub
from wxbot.brain import Brain, Out
from wxbot.kb import KB

ADMIN = "admin@im.wechat"
DAY = 86400


@pytest.fixture
def b(tmp_path, monkeypatch):
    async def no_hub(http, q):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(bot_mod, "AUTO_DIGEST_CHECK_S", 0)
    monkeypatch.setattr(bot_mod, "DIGEST_CHECK_S", 0)
    monkeypatch.setattr(bot_mod, "NUDGE_CHECK_S", 0)
    monkeypatch.setattr(config, "AUTO_DIGEST_HOUR", 0)            # due at any time of day
    return Brain(KB(tmp_path / "kb.sqlite"), http=None, admins={ADMIN})


def one_round(loop_fn, brain, deliver):
    async def run():
        task = asyncio.ensure_future(loop_fn(brain, deliver))
        await asyncio.sleep(0.05)
        task.cancel()
    asyncio.run(run())


def test_quiet_day_still_gets_one_line_and_is_marked_sent(b):
    sent: list[Out] = []

    async def deliver(outs):
        sent.extend(outs)
        return True
    one_round(bot_mod.nightly_auto_digest, b, deliver)
    assert len(sent) == 1 and sent[0].to == ADMIN
    assert sent[0].text == bot_mod.EMPTY_AUTO_DIGEST
    assert b.kb.kv_get("auto_digest_sent").isdigit()
    assert b.kb.kv_get("auto_digest_pending") == ""
    one_round(bot_mod.nightly_auto_digest, b, deliver)
    assert len(sent) == 1                                          # once a day


def test_failed_digest_is_retried_with_the_same_text(b, monkeypatch):
    built = []

    def fake_digest(since):
        built.append(since)
        return f"🌙 今日知识库动态（22:00 汇总）\n第 {len(built)} 次生成"
    monkeypatch.setattr(b, "auto_digest", fake_digest)
    attempts: list[str] = []

    async def broken(outs):
        attempts.extend(o.text for o in outs)
        return False
    one_round(bot_mod.nightly_auto_digest, b, broken)
    assert attempts and not b.kb.kv_get("auto_digest_sent")       # not marked: tried again later
    assert len(built) == 1                                         # what it lists is not rebuilt
    sent: list[Out] = []

    async def deliver(outs):
        sent.extend(outs)
        return True
    one_round(bot_mod.nightly_auto_digest, b, deliver)
    assert len(sent) == 1 and sent[0].text.endswith("第 1 次生成")
    assert len(built) == 1 and b.kb.kv_get("auto_digest_sent").isdigit()
    assert b.kb.kv_get("auto_digest_pending") == ""


def test_weekly_digest_waits_for_a_successful_send(b, monkeypatch):
    monkeypatch.setattr(bot_mod, "digest_due", lambda now, last: not last.isdigit())
    monkeypatch.setattr(b, "near_misses", lambda days: "没答上：宿舍怎么申请")
    monkeypatch.setattr(b, "forward_summary", lambda days: "")
    monkeypatch.setattr(b, "qa_drift_summary", lambda: "")

    async def broken(outs):
        return False
    one_round(bot_mod.weekly_digest, b, broken)
    assert not b.kb.kv_get("digest_sent")
    sent: list[Out] = []

    async def deliver(outs):
        sent.extend(outs)
        return True
    one_round(bot_mod.weekly_digest, b, deliver)
    assert len(sent) == 1 and sent[0].text.startswith("📊 本周小结")
    assert b.kb.kv_get("digest_sent").isdigit()


def test_nudge_is_not_marked_when_it_could_not_be_sent(b):
    pid = b.kb.add_pending("mp:u1", "宿舍怎么申请")
    b.kb.db.execute("UPDATE pending SET created_at=? WHERE id=?", (time.time() - 2 * DAY, pid))

    async def broken(outs):
        return False
    one_round(bot_mod.pending_nudge, b, broken)
    assert not b.kb.kv_get("pending_nudged")


def test_deliver_pc_reports_failure():
    class Down:
        async def deliver(self, o):
            raise RuntimeError("HTTP 500")

    class Up:
        async def deliver(self, o):
            return None
    out = Out("pc:wxid_owner", "hi")
    assert asyncio.run(bot_mod.deliver_pc(None, out)) is False
    assert asyncio.run(bot_mod.deliver_pc(Down(), out)) is False
    assert asyncio.run(bot_mod.deliver_pc(Up(), out)) is True
