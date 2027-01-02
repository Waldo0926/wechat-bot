"""Tests for wechat-bot backup freshness checks and scratch-copy restore drills."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from wxbot import __main__ as cli, backup_check
from wxbot.kb import KB

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_synthetic_backup(tmp_path: Path, name: str = "kb-20270102-033000.sqlite") -> Path:
    src = KB(tmp_path / "source.sqlite")
    qa1 = src.add_qa("图书馆几点关门", "晚上十点", "https://www.monash.edu.my/library")
    src.add_phrase(qa1, "图书馆什么时候关门")
    src.add_qa("学费怎么交", "在 WES 查看账单后缴费。", "https://www.monash.edu.my/fees")
    src.add_pending("mp:synthetic-user", "校车周末有吗")
    src.queue_outbox("mp:synthetic-user", "测试待发回复")
    src.kv_set("synthetic_key", "synthetic_val")
    backups = tmp_path / "backups"
    dest = backups / name
    src.backup(dest)
    src.db.close()
    return dest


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


def test_restore_drill_verifies_tables_rows_and_leaves_backup_untouched(tmp_path):
    backup = _make_synthetic_backup(tmp_path)
    before_bytes = backup.read_bytes()

    result = backup_check.run_restore_drill(
        backup,
        min_tables=len(backup_check.REQUIRED_TABLES),
        min_rows={"qa": 2, "qa_phrase": 3, "pending": 1, "outbox": 1},
    )
    assert result.ok is True
    assert result.integrity_ok is True
    assert result.table_count >= len(backup_check.REQUIRED_TABLES)
    assert result.row_counts["qa"] == 2
    assert result.row_counts["qa_phrase"] == 3
    assert result.row_counts["pending"] == 1
    assert result.row_counts["outbox"] == 1
    assert result.missing_tables == []
    assert backup.read_bytes() == before_bytes

    too_strict = backup_check.run_restore_drill(backup, min_rows={"qa": 10})
    assert too_strict.ok is False
    assert any("qa has 2 rows" in err for err in too_strict.errors)


def test_restore_drill_rejects_corrupt_and_missing_files(tmp_path):
    assert backup_check.run_restore_drill(tmp_path / "missing.sqlite").ok is False
    corrupt = tmp_path / "bad.sqlite"
    corrupt.write_bytes(b"corrupted payload")
    res = backup_check.run_restore_drill(corrupt)
    assert res.ok is False
    assert res.integrity_ok is False


def test_cli_backup_check_and_drill_and_shell_scripts(tmp_path, monkeypatch, capsys):
    backup = _make_synthetic_backup(tmp_path)
    backups = backup.parent
    now = time.time()
    os.utime(backup, (now - 1200, now - 1200))

    monkeypatch.setattr(sys, "argv", ["wxbot", "backup-check", "--dir", str(backups), "--json"])
    cli.main()
    chk = json.loads(capsys.readouterr().out)
    assert chk["ok"] is True

    monkeypatch.setattr(
        sys, "argv", ["wxbot", "backup-drill", "--dir", str(backups), "--min-rows", "qa=2", "--json"]
    )
    cli.main()
    drl = json.loads(capsys.readouterr().out)
    assert drl["ok"] is True
    assert drl["row_counts"]["qa"] == 2

    # Stale backup exits with code 1.
    os.utime(backup, (now - 50 * 3600, now - 50 * 3600))
    monkeypatch.setattr(sys, "argv", ["wxbot", "backup-check", "--dir", str(backups), "--max-age-hours", "36"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    capsys.readouterr()

    for name in ("check-backup-freshness.sh", "backup-drill.sh"):
        script = REPO_ROOT / "deploy" / name
        proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
