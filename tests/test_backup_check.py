"""Tests for wechat-bot backup freshness checks, scratch-copy restore drills, and failure alerts."""
from __future__ import annotations

import asyncio
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import aiohttp
import pytest
from aiohttp import test_utils, web

from wxbot import __main__ as cli, alerts, backup_check
from wxbot.kb import KB

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_synthetic_backup(
    tmp_path: Path,
    name: str = "kb-20270102-033000.sqlite",
    *,
    with_qa: bool = True,
    with_article: bool = True,
    with_pending_and_outbox: bool = True,
) -> Path:
    src = KB(tmp_path / f"source-{name}")
    if with_qa:
        qa1 = src.add_qa("图书馆几点关门", "晚上十点", "https://www.monash.edu.my/library")
        src.add_phrase(qa1, "图书馆什么时候关门")
        src.add_qa("学费怎么交", "在 WES 查看账单后缴费。", "https://www.monash.edu.my/fees")
    if with_article:
        src.upsert_article(
            "https://mp.weixin.qq.com/s/synthetic-guide",
            "新生入学指南",
            "摘要",
            "正文内容",
            1767225600.0,
        )
    if with_pending_and_outbox:
        src.add_pending("mp:synthetic-user", "校车周末有吗")
        src.queue_outbox("mp:synthetic-user", "测试待发回复")
    src.kv_set("synthetic_key", "synthetic_val")
    backups = tmp_path / "backups"
    dest = backups / name
    src.backup(dest)
    src.db.close()
    return dest


def test_backup_freshness_passes_on_readonly_wal_backup_without_sidecars(tmp_path):
    """Real KB.backup() writes a WAL-header DB; mode=ro&immutable=1 must open it in a 0555 dir."""
    backup = _make_synthetic_backup(tmp_path)
    backups = backup.parent
    now = time.time()
    os.utime(backup, (now - 1800, now - 1800))

    # Confirm the SQLite header is WAL (bytes 18-19 == 0x02, 0x02) as produced by KB.backup().
    header = backup.read_bytes()[:20]
    assert header[18:20] == b"\x02\x02"

    before_entries = sorted(p.name for p in backups.iterdir())
    assert before_entries == [backup.name]

    os.chmod(backups, 0o555)
    try:
        assert (backups.stat().st_mode & 0o777) == 0o555

        fresh = backup_check.check_backup_freshness(backups, max_age_hours=36.0, now=now)
        assert fresh.ok is True, fresh.reason
        assert fresh.latest_file == backup.name

        drill = backup_check.run_restore_drill(backup)
        assert drill.ok is True, drill.errors

        after_entries = sorted(p.name for p in backups.iterdir())
        assert after_entries == before_entries
    finally:
        os.chmod(backups, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)


def test_backup_freshness_passes_when_recent_and_fails_when_stale_or_corrupt(tmp_path):
    backup = _make_synthetic_backup(tmp_path)
    backups = backup.parent
    now = time.time()
    os.utime(backup, (now - 3600, now - 3600))

    fresh = backup_check.check_backup_freshness(backups, max_age_hours=36.0, now=now)
    assert fresh.ok is True
    assert fresh.latest_file == backup.name
    assert fresh.age_hours == pytest.approx(1.0, abs=0.05)

    os.utime(backup, (now - 40 * 3600, now - 40 * 3600))
    stale = backup_check.check_backup_freshness(backups, max_age_hours=36.0, now=now)
    assert stale.ok is False
    assert "40.0h old" in (stale.reason or "")

    corrupt = backups / "kb-20270103-033000.sqlite"
    corrupt.write_bytes(b"not a valid sqlite database")
    os.utime(corrupt, (now - 60, now - 60))
    bad = backup_check.check_backup_freshness(backups, max_age_hours=36.0, now=now)
    assert bad.ok is False
    assert "SQLite check" in (bad.reason or "")


def test_backup_freshness_handles_missing_and_empty_dirs(tmp_path):
    assert backup_check.check_backup_freshness(tmp_path / "missing").ok is False
    empty = tmp_path / "empty"
    empty.mkdir()
    assert backup_check.check_backup_freshness(empty).ok is False


def test_restore_drill_verifies_tables_rows_and_enforces_non_empty_core_tables(tmp_path):
    # Pending and outbox may be 0 while qa, qa_phrase, and article have rows.
    minimal_ok = _make_synthetic_backup(
        tmp_path / "ok",
        with_qa=True,
        with_article=True,
        with_pending_and_outbox=False,
    )
    before_bytes = minimal_ok.read_bytes()
    result = backup_check.run_restore_drill(minimal_ok)
    assert result.ok is True, result.errors
    assert result.integrity_ok is True
    assert result.table_count >= len(backup_check.REQUIRED_TABLES)
    assert result.row_counts["qa"] == 2
    assert result.row_counts["qa_phrase"] == 3
    assert result.row_counts["article"] == 1
    assert result.row_counts["pending"] == 0
    assert result.row_counts["outbox"] == 0
    assert result.missing_tables == []
    assert minimal_ok.read_bytes() == before_bytes

    # Empty qa + qa_phrase must fail.
    no_qa = _make_synthetic_backup(tmp_path / "no-qa", with_qa=False, with_article=True)
    res_no_qa = backup_check.run_restore_drill(no_qa)
    assert res_no_qa.ok is False
    assert any("qa has 0 rows" in err for err in res_no_qa.errors)
    assert any("qa_phrase has 0 rows" in err for err in res_no_qa.errors)

    # Empty article must fail.
    no_article = _make_synthetic_backup(tmp_path / "no-art", with_qa=True, with_article=False)
    res_no_art = backup_check.run_restore_drill(no_article)
    assert res_no_art.ok is False
    assert any("article has 0 rows" in err for err in res_no_art.errors)

    # Empty qa_phrase alone (with qa and article populated) must also fail.
    src = KB(tmp_path / "no-phrase-src.sqlite")
    src.add_qa("测试问法", "测试答案", None)
    src.upsert_article("https://example.com/a", "标题", None, "正文", None)
    src.db.execute("DELETE FROM qa_phrase")
    src.db.commit()
    no_phrase = tmp_path / "backups-np" / "kb-20270102-033000.sqlite"
    src.backup(no_phrase)
    src.db.close()
    res_no_phrase = backup_check.run_restore_drill(no_phrase)
    assert res_no_phrase.ok is False
    assert any("qa_phrase has 0 rows" in err for err in res_no_phrase.errors)

    too_strict = backup_check.run_restore_drill(minimal_ok, min_rows={"qa": 10})
    assert too_strict.ok is False
    assert any("qa has 2 rows" in err for err in too_strict.errors)


def test_restore_drill_rejects_corrupt_and_missing_files(tmp_path):
    assert backup_check.run_restore_drill(tmp_path / "missing.sqlite").ok is False
    corrupt = tmp_path / "bad.sqlite"
    corrupt.write_bytes(b"corrupted payload")
    res = backup_check.run_restore_drill(corrupt)
    assert res.ok is False
    assert res.integrity_ok is False


def test_standalone_alert_delivery_ilink_and_pcwx_fallback(tmp_path):
    async def _run() -> None:
        ilink_received: list[dict] = []
        pcwx_received: list[dict] = []
        ilink_fail = False

        async def handle_ilink(request: web.Request) -> web.Response:
            payload = await request.json()
            if ilink_fail:
                return web.json_response({"ret": -14, "errmsg": "session expired"})
            ilink_received.append({"auth": request.headers.get("Authorization"), "body": payload})
            return web.json_response({"ret": 0})

        async def handle_pcwx(request: web.Request) -> web.Response:
            payload = await request.json()
            pcwx_received.append(payload)
            return web.json_response({"code": 200})

        ilink_app = web.Application()
        ilink_app.router.add_post("/ilink/bot/sendmessage", handle_ilink)
        pcwx_app = web.Application()
        pcwx_app.router.add_post("/api/sendtxtmsg", handle_pcwx)

        async with (
            test_utils.TestServer(ilink_app) as ilink_srv,
            test_utils.TestServer(pcwx_app) as pcwx_srv,
            aiohttp.ClientSession() as http,
        ):
            acct = tmp_path / "account.json"
            acct.write_text(
                json.dumps(
                    {
                        "account_id": "bot-1",
                        "token": "tok-123",
                        "base_url": str(ilink_srv.make_url("")).rstrip("/"),
                        "user_id": "owner@im.wechat",
                    }
                ),
                encoding="utf-8",
            )
            pcwx_base = str(pcwx_srv.make_url("")).rstrip("/")

            ch1 = await alerts.deliver_standalone_alert(
                "backup failed primary",
                account_file=acct,
                pcwx_api=pcwx_base,
                owner_wxid="wxid_owner",
                http=http,
            )
            assert ch1 == "ilink"
            assert len(ilink_received) == 1
            assert ilink_received[0]["auth"] == "Bearer tok-123"
            assert ilink_received[0]["body"]["msg"]["to_user_id"] == "owner@im.wechat"
            assert pcwx_received == []

            # When iLink fails (e.g. session expired), fall back to MonashGuide PC WeChat.
            ilink_fail = True
            ch2 = await alerts.deliver_standalone_alert(
                "backup failed fallback",
                account_file=acct,
                pcwx_api=pcwx_base,
                owner_wxid="wxid_owner",
                http=http,
            )
            assert ch2 == "pcwx"
            assert len(pcwx_received) == 1
            assert pcwx_received[0] == {"wxid": "wxid_owner", "content": "backup failed fallback"}

    asyncio.run(_run())


def test_standalone_alert_uses_the_stored_session_token_and_logs_why_clawbot_failed(tmp_path, caplog):
    owner = "owner@im.wechat"
    live = KB(tmp_path / "kb.sqlite")   # stays open, as in the running bot
    live.touch_contact(owner, "ctx-owner")
    live.touch_contact("someone-else@im.wechat", "ctx-other")
    before = (tmp_path / "kb.sqlite").read_bytes()
    tokens: list[str | None] = []
    reply: dict = {"ret": 0}

    async def handle_ilink(request: web.Request) -> web.Response:
        tokens.append((await request.json())["msg"].get("context_token"))
        return web.json_response(reply)

    async def handle_pcwx(request: web.Request) -> web.Response:
        return web.json_response({"code": 200})

    async def _run() -> None:
        app = web.Application()
        app.router.add_post("/ilink/bot/sendmessage", handle_ilink)
        app.router.add_post("/api/sendtxtmsg", handle_pcwx)
        async with test_utils.TestServer(app) as srv, aiohttp.ClientSession() as http:
            base = str(srv.make_url("")).rstrip("/")
            acct = tmp_path / "account.json"
            acct.write_text(json.dumps({"token": "tok-123", "base_url": base, "user_id": owner}), encoding="utf-8")

            async def send(db_file: Path) -> str:
                return await alerts.deliver_standalone_alert(
                    "backup failed", account_file=acct, db_file=db_file, pcwx_api=base, owner_wxid="wxid_owner", http=http)

            assert await send(tmp_path / "kb.sqlite") == "ilink"
            assert tokens == ["ctx-owner"]
            assert caplog.records == []

            # Refused: the fallback delivers, and the log says why ClawBot did not.
            reply.update(ret=-3, errmsg="not allowed now")
            assert await send(tmp_path / "kb.sqlite") == "pcwx"
            assert "with a session token" in caplog.text and "not allowed now" in caplog.text
            assert "ctx-owner" not in caplog.text and "tok-123" not in caplog.text

            # No database, or a broken one, must not stop the alert.
            caplog.clear()
            broken = tmp_path / "broken.sqlite"
            broken.write_bytes(b"not a database, only some text" * 50)
            reply.clear()
            tokens.clear()
            assert await send(tmp_path / "missing.sqlite") == "ilink"
            assert await send(broken) == "ilink"
            assert tokens == [None, None]
            assert "could not read the ClawBot session token" in caplog.text
            assert not (tmp_path / "missing.sqlite").exists()

    asyncio.run(_run())
    assert (tmp_path / "kb.sqlite").read_bytes() == before


def test_notify_backup_failure_sends_and_deduplicates_for_24_hours(tmp_path):
    state_dir = tmp_path / "state"
    sent_messages: list[str] = []

    async def fake_send(text: str) -> str:
        sent_messages.append(text)
        return "ilink"

    t0 = 1_800_000_000.0
    first = backup_check.notify_backup_failure(
        "backup-check", "latest backup is 40.0h old", state_dir=state_dir, now=t0, sender=fake_send
    )
    assert first.sent is True
    assert first.suppressed is False
    assert first.channel == "ilink"
    assert len(sent_messages) == 1
    assert "40.0h old" in sent_messages[0]

    # Repeat failures within 24 hours must not re-send.
    for delta in (60, 3600, 23 * 3600 + 59 * 60):
        dup = backup_check.notify_backup_failure(
            "backup-check",
            "latest backup is 41.0h old",
            state_dir=state_dir,
            now=t0 + delta,
            sender=fake_send,
        )
        assert dup.sent is False
        assert dup.suppressed is True
    assert len(sent_messages) == 1

    # A different kind ("backup-drill") is tracked independently.
    other = backup_check.notify_backup_failure(
        "backup-drill", "qa has 0 rows", state_dir=state_dir, now=t0 + 60, sender=fake_send
    )
    assert other.sent is True
    assert len(sent_messages) == 2

    # After 24 hours, backup-check sends again.
    after = backup_check.notify_backup_failure(
        "backup-check",
        "still stale",
        state_dir=state_dir,
        now=t0 + 24 * 3600 + 1,
        sender=fake_send,
    )
    assert after.sent is True
    assert len(sent_messages) == 3

    # A failed send must NOT record a cooldown stamp so the next check retries.
    fail_state = tmp_path / "fail-state"

    async def failing_send(text: str) -> str:
        raise RuntimeError("network down")

    failed = backup_check.notify_backup_failure(
        "backup-check", "stale", state_dir=fail_state, now=t0, sender=failing_send
    )
    assert failed.sent is False
    assert failed.suppressed is False
    assert "network down" in (failed.error or "")
    assert not (fail_state / "backup-check.stamp").exists()


def test_cli_backup_check_and_drill_notify_and_install_script(tmp_path, monkeypatch, capsys):
    backup = _make_synthetic_backup(tmp_path)
    backups = backup.parent
    state_dir = tmp_path / "alert-state"
    now = time.time()
    os.utime(backup, (now - 1200, now - 1200))

    delivered: list[str] = []

    async def fake_deliver(text: str) -> str:
        delivered.append(text)
        return "ilink"

    monkeypatch.setattr(alerts, "deliver_standalone_alert", fake_deliver)

    # Healthy check and drill do not trigger alerts.
    monkeypatch.setattr(
        sys,
        "argv",
        ["wxbot", "backup-check", "--dir", str(backups), "--notify", "--state-dir", str(state_dir), "--json"],
    )
    cli.main()
    chk = json.loads(capsys.readouterr().out)
    assert chk["ok"] is True
    assert delivered == []

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "wxbot",
            "backup-drill",
            "--dir",
            str(backups),
            "--min-rows",
            "qa=2",
            "--notify",
            "--state-dir",
            str(state_dir),
            "--json",
        ],
    )
    cli.main()
    drl = json.loads(capsys.readouterr().out)
    assert drl["ok"] is True
    assert drl["row_counts"]["qa"] == 2
    assert delivered == []

    # Stale backup exits with code 1, sends alert once, and suppresses immediate repeat.
    os.utime(backup, (now - 50 * 3600, now - 50 * 3600))
    for _ in range(2):
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "wxbot",
                "backup-check",
                "--dir",
                str(backups),
                "--max-age-hours",
                "36",
                "--notify",
                "--state-dir",
                str(state_dir),
            ],
        )
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 1
        capsys.readouterr()
    assert len(delivered) == 1

    # Shell scripts pass syntax checks, and install.sh installs all 4 new units without enabling them.
    for name in ("check-backup-freshness.sh", "backup-drill.sh"):
        script = REPO_ROOT / "deploy" / name
        proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr

    install_text = (REPO_ROOT / "deploy" / "install.sh").read_text(encoding="utf-8")
    for unit in (
        "wechat-bot-backup-check.service",
        "wechat-bot-backup-check.timer",
        "wechat-bot-backup-drill.service",
        "wechat-bot-backup-drill.timer",
    ):
        assert unit in install_text
    assert "systemctl enable" not in install_text
