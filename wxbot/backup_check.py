"""SQLite backup freshness check, scratch-copy restore drill, and failure alerting.

    python -m wxbot backup-check --dir data/backups --max-age-hours 36 --notify
    python -m wxbot backup-drill --dir data/backups --notify

Both operations are read-only against the backup directory and never touch the
live ``data/kb.sqlite`` database. Freshness checks open WAL-mode SQLite backups
with ``mode=ro&immutable=1`` so read-only backup directories (such as systemd
``ReadOnlyPaths=``) never fail or accumulate ``-wal`` / ``-shm`` sidecar files.
The restore drill copies the chosen backup into a temporary directory, runs
``PRAGMA integrity_check``, verifies table and core row counts, and deletes the
temporary copy before returning.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import alerts, config
from .kb import KB

DEFAULT_BACKUP_GLOB = "kb-*.sqlite"
DEFAULT_MAX_AGE_HOURS = 36.0
ALERT_COOLDOWN_S = 24 * 3600
REQUIRED_TABLES: tuple[str, ...] = (
    "qa",
    "qa_phrase",
    "article",
    "pending",
    "outbox",
    "kv",
    "log",
)
# Core knowledge tables must contain data in a valid backup.
# pending and outbox are allowed to be 0.
DEFAULT_MIN_ROWS: dict[str, int] = {
    "qa": 1,
    "qa_phrase": 1,
    "article": 1,
}
_ALERT_LABELS: dict[str, str] = {
    "backup-check": "知识库备份过期或损坏",
    "backup-drill": "知识库备份恢复演练失败",
}


@dataclass(frozen=True)
class BackupFreshnessResult:
    ok: bool
    backup_dir: str
    max_age_hours: float
    latest_file: str | None = None
    size_bytes: int | None = None
    age_hours: float | None = None
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RestoreDrillResult:
    ok: bool
    backup_file: str
    integrity_ok: bool
    table_count: int
    row_counts: dict[str, int] = field(default_factory=dict)
    missing_tables: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class BackupAlertResult:
    sent: bool
    suppressed: bool
    channel: str | None = None
    error: str | None = None


def default_alert_state_dir() -> Path:
    """Writable directory for 24-hour alert dedup stamps, outside data/backups."""
    raw = (
        os.environ.get("WXBOT_BACKUP_ALERT_STATE_DIR")
        or os.environ.get("STATE_DIRECTORY")
        or str(config.DATA / "backup-alerts")
    )
    return Path(raw.split(":", 1)[0])


def _sqlite_quick_check(path: Path) -> tuple[bool, str]:
    conn: sqlite3.Connection | None = None
    try:
        encoded = quote(path.resolve().as_posix(), safe="/")
        # immutable=1 allows opening WAL-mode SQLite backups inside read-only
        # directories without attempting to create -shm/-wal sidecar files.
        uri = f"file:{encoded}?mode=ro&immutable=1"
        conn = sqlite3.connect(uri, uri=True)
        rows = conn.execute("PRAGMA quick_check").fetchall()
        results = [str(r[0]) for r in rows]
        if results == ["ok"]:
            return True, "ok"
        return False, "; ".join(results) or "empty quick_check output"
    except sqlite3.Error as exc:
        return False, str(exc)
    finally:
        if conn is not None:
            conn.close()


def latest_backup(backup_dir: Path, pattern: str = DEFAULT_BACKUP_GLOB) -> Path | None:
    if not backup_dir.is_dir():
        return None
    candidates = [p for p in backup_dir.glob(pattern) if p.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def check_backup_freshness(
    backup_dir: Path,
    *,
    pattern: str = DEFAULT_BACKUP_GLOB,
    max_age_hours: float = DEFAULT_MAX_AGE_HOURS,
    now: float | None = None,
) -> BackupFreshnessResult:
    """Ensure the newest SQLite backup exists, is readable, and is younger than max_age_hours."""
    current = time.time() if now is None else now
    if not backup_dir.is_dir():
        return BackupFreshnessResult(
            ok=False,
            backup_dir=str(backup_dir),
            max_age_hours=max_age_hours,
            reason=f"backup directory does not exist: {backup_dir}",
        )

    latest = latest_backup(backup_dir, pattern)
    if latest is None:
        return BackupFreshnessResult(
            ok=False,
            backup_dir=str(backup_dir),
            max_age_hours=max_age_hours,
            reason=f"no backup files matching {pattern!r} in {backup_dir}",
        )

    stat = latest.stat()
    age_hours = round(max(0.0, (current - stat.st_mtime) / 3600.0), 2)
    if stat.st_size <= 0:
        return BackupFreshnessResult(
            ok=False,
            backup_dir=str(backup_dir),
            max_age_hours=max_age_hours,
            latest_file=latest.name,
            size_bytes=stat.st_size,
            age_hours=age_hours,
            reason=f"latest backup {latest.name} is empty",
        )

    valid, detail = _sqlite_quick_check(latest)
    if not valid:
        return BackupFreshnessResult(
            ok=False,
            backup_dir=str(backup_dir),
            max_age_hours=max_age_hours,
            latest_file=latest.name,
            size_bytes=stat.st_size,
            age_hours=age_hours,
            reason=f"latest backup {latest.name} failed SQLite check: {detail}",
        )

    if age_hours > max_age_hours:
        return BackupFreshnessResult(
            ok=False,
            backup_dir=str(backup_dir),
            max_age_hours=max_age_hours,
            latest_file=latest.name,
            size_bytes=stat.st_size,
            age_hours=age_hours,
            reason=(
                f"latest backup {latest.name} is {age_hours:.1f}h old "
                f"(threshold: {max_age_hours:.1f}h)"
            ),
        )

    return BackupFreshnessResult(
        ok=True,
        backup_dir=str(backup_dir),
        max_age_hours=max_age_hours,
        latest_file=latest.name,
        size_bytes=stat.st_size,
        age_hours=age_hours,
    )


def run_restore_drill(
    backup_path: Path,
    *,
    required_tables: tuple[str, ...] = REQUIRED_TABLES,
    min_tables: int = len(REQUIRED_TABLES),
    min_rows: dict[str, int] | None = None,
) -> RestoreDrillResult:
    """Copy ``backup_path`` into a disposable temp DB, run integrity + row checks, then clean up."""
    if not backup_path.is_file():
        return RestoreDrillResult(
            ok=False,
            backup_file=str(backup_path),
            integrity_ok=False,
            table_count=0,
            errors=[f"backup file does not exist: {backup_path}"],
        )

    with tempfile.TemporaryDirectory(prefix="wxbot-backup-drill-") as tmpdir:
        scratch = Path(tmpdir) / "kb-drill.sqlite"
        shutil.copy2(backup_path, scratch)

        errors: list[str] = []
        integrity_ok = False
        tables: set[str] = set()
        row_counts: dict[str, int] = {}

        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(str(scratch))
            checks = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
            integrity_ok = checks == ["ok"]
            if not integrity_ok:
                errors.append(f"integrity_check failed: {'; '.join(checks)}")
            tables = {
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            for table in required_tables:
                if table in tables:
                    count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                    row_counts[table] = int(count)
        except sqlite3.Error as exc:
            errors.append(f"sqlite error: {exc}")
        finally:
            if conn is not None:
                conn.close()

        # Confirm the KB class can open the restored scratch copy cleanly.
        if integrity_ok and not errors:
            try:
                kb = KB(scratch)
                kb.db.close()
            except Exception as exc:
                errors.append(f"KB failed to open restored scratch DB: {exc}")

    effective_min_rows = dict(DEFAULT_MIN_ROWS)
    if min_rows:
        effective_min_rows.update(min_rows)

    missing = [t for t in required_tables if t not in tables]
    if len(tables) < min_tables:
        errors.append(f"expected at least {min_tables} tables, found {len(tables)}")
    if missing:
        errors.append(f"missing required tables: {', '.join(missing)}")
    for table, minimum in effective_min_rows.items():
        actual = row_counts.get(table)
        if actual is None:
            errors.append(f"cannot verify min_rows for missing table {table}")
        elif actual < minimum:
            errors.append(f"table {table} has {actual} rows (expected >= {minimum})")

    return RestoreDrillResult(
        ok=not errors,
        backup_file=backup_path.name,
        integrity_ok=integrity_ok,
        table_count=len(tables),
        row_counts=row_counts,
        missing_tables=missing,
        errors=errors,
    )


def notify_backup_failure(
    kind: str,
    detail: str,
    *,
    state_dir: Path | None = None,
    cooldown_s: float = ALERT_COOLDOWN_S,
    now: float | None = None,
    sender: Callable[[str], Awaitable[str]] | None = None,
) -> BackupAlertResult:
    """Send a deduplicated owner alert for a backup-check or backup-drill failure.

    Suppresses duplicate alerts of the same ``kind`` for ``cooldown_s`` (default 24h).
    Only updates the stamp file when delivery succeeds.
    """
    current = time.time() if now is None else now
    stamp_dir = default_alert_state_dir() if state_dir is None else state_dir
    stamp_file = stamp_dir / f"{kind}.stamp"

    if stamp_file.is_file():
        try:
            last_sent = float(stamp_file.read_text(encoding="utf-8").strip())
        except ValueError:
            last_sent = 0.0
        if last_sent > 0 and (current - last_sent) < cooldown_s:
            return BackupAlertResult(sent=False, suppressed=True)

    label = _ALERT_LABELS.get(kind, "知识库备份任务失败")
    hours = cooldown_s / 3600.0
    quiet = f"{hours:g} 小时" if hours >= 1 else f"{cooldown_s / 60.0:g} 分钟"
    clock = time.strftime("%H:%M", time.localtime(current))
    text = f"⚠️ 机器人提醒：{label}（{detail}）\n（{clock}，同类问题 {quiet}内不再重复提醒）"

    deliver = alerts.deliver_standalone_alert if sender is None else sender

    async def _dispatch() -> str:
        return await deliver(text)

    try:
        channel = asyncio.run(_dispatch())
    except Exception as exc:
        print(f"WARN: failed to send backup alert: {exc}", file=sys.stderr)
        return BackupAlertResult(sent=False, suppressed=False, error=str(exc))

    try:
        stamp_dir.mkdir(parents=True, exist_ok=True)
        tmp = stamp_file.with_suffix(".tmp")
        tmp.write_text(str(int(current)), encoding="utf-8")
        tmp.replace(stamp_file)
    except OSError as exc:
        print(f"WARN: alert delivered via {channel} but could not update stamp: {exc}", file=sys.stderr)
    return BackupAlertResult(sent=True, suppressed=False, channel=channel)


def parse_min_rows(specs: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for raw in specs:
        table, sep, count_text = raw.partition("=")
        table = table.strip()
        if not sep or not table or not count_text.strip().isdigit():
            raise ValueError(f"invalid --min-rows spec {raw!r}; expected TABLE=COUNT")
        out[table] = int(count_text.strip())
    return out
