"""Tell Waldo about problems in his ClawBot chat, instead of him having to watch a log.

A logging handler picks up WARNING and above from the bot's own loggers and sends them through
the iLink channel, at most once per kind of problem per cooldown. When ClawBot itself cannot
deliver (its login expired, or there is no iLink login), bot.alert_sender passes the alert to the
owner's own WeChat through the MonashGuide account, if WXBOT_OWNER_WXID is set. Without that,
an expired session is only visible in the status file (`python -m wxbot status`).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import quote

import aiohttp

from . import config, ilink
from .tasks import spawn

COOLDOWN_S = 30 * 60
LOGGER = "wxbot.alerts"     # our own failures to deliver an alert must not become alerts

# What each kind of log line means for Waldo, in plain words, and how often he hears about it.
PLAIN = [
    (re.compile(r"reply to .* took over"), "公众号有一条回复超过 4 秒没算完，答案已放进待发，对方下一条消息时会看到", COOLDOWN_S),
    # hub._call logs "hub POST /ask failed: ..." and "hub GET /units/FIT2004 failed: ...": one kind for all.
    (re.compile(r"^hub (GET|POST) "), "连不上 Monash Hub（课程和官方政策的问题暂时答不了），看看网站是不是挂了", COOLDOWN_S),
    # Logged every 10 minutes until someone scans again; a reminder every 6 hours is enough.
    (re.compile(r"session expired"), "ClawBot 登录过期了，需要在 VPS 上重新扫码：python -m wxbot login", 6 * 3600),
    # pcwx.watch repeats this every 5 minutes while MonashGuide is away.
    (re.compile(r"MonashGuide not logged in"),
     "MonashGuide 小号掉线了，群里 @ 它不会回复。在 VPS 上 docker restart wxbot-wechat，再用 MonashGuide 的手机确认登录", 6 * 3600),
    (re.compile(r"getupdates|poll error"), "ClawBot 连续 3 次收消息出错，30 秒后自动重试；一直收到这条提醒的话，看看 VPS 的网络", COOLDOWN_S),
    (re.compile(r"handling message failed"), "处理一条消息时程序出错了", COOLDOWN_S),
    (re.compile(r"send to .* failed|dropped message"), "有一条消息没能发出去", COOLDOWN_S),
    # bot.py retries these every few minutes until they go out; one reminder every 6 hours is enough.
    (re.compile(r"(digest|reminder) not delivered"), "22:00 汇总、本周小结或待答提醒没发出去，机器人会自动重试", 6 * 3600),
    (re.compile(r"bad signature"), "有请求用错误的签名访问公众号接口（可能是扫描器，一般可以忽略）", COOLDOWN_S),
    (re.compile(r"i18n files unavailable"), "读不到 Monash Hub 的中文词典，课程答案暂时会是英文", COOLDOWN_S),
    # Remote reranker falls back to local ONNX when unavailable; only warn on repeated failures.
    (re.compile(r"^reranker .* failed"), "远程重排服务连续超时或不可用，已自动切回本地模型继续回复，不影响正常使用", 6 * 3600),
]


def _stored_context_token(db_file: Path, user_id: str) -> str | None:
    """The session token of the owner's last ClawBot message, read from the live database.

    Strictly read-only: this runs in another process while the bot has the database open. Not
    immutable=1, which would skip the WAL and read an old token. None when it cannot be read,
    and the alert is then tried without one.
    """
    if not db_file.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{quote(db_file.resolve().as_posix(), safe='/')}?mode=ro", uri=True, timeout=5)
        try:
            row = conn.execute("SELECT context_token FROM contact WHERE user_id=?", (user_id,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        logging.getLogger(LOGGER).warning("could not read the ClawBot session token: %s", exc)
        return None
    return row[0] if row and row[0] else None


async def deliver_standalone_alert(
    text: str,
    *,
    account_file: Path | None = None,
    db_file: Path | None = None,
    pcwx_api: str | None = None,
    owner_wxid: str | None = None,
    http: aiohttp.ClientSession | None = None,
) -> str:
    """Send an operational alert from a one-shot CLI/systemd job through the bot's real channels.

    Tries ClawBot (iLink) first using account.json and the session token the running bot stored
    for the owner, then falls back to MonashGuide PC WeChat (/api/sendtxtmsg) when WXBOT_PCWX_API
    and WXBOT_OWNER_WXID are configured. Why ClawBot did not take it goes to the log, because a
    fallback that works hides it. Only reads live data/kb.sqlite, never writes to it.
    """
    log = logging.getLogger(LOGGER)
    acct_path = config.ACCOUNT_FILE if account_file is None else account_file
    api_base = (config.PCWX_API if pcwx_api is None else pcwx_api).rstrip("/")
    wxid = (config.OWNER_WXID if owner_wxid is None else owner_wxid).strip()

    account: dict[str, str] | None = None
    if acct_path.is_file():
        try:
            loaded = json.loads(acct_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                account = {str(k): str(v) for k, v in loaded.items() if v is not None}
        except Exception as exc:
            log.warning("failed to read %s: %s", acct_path, exc)

    errors: list[str] = []

    async def _send(session: aiohttp.ClientSession) -> str:
        if account and account.get("base_url") and account.get("token") and account.get("user_id"):
            context_token = _stored_context_token(
                config.DB_FILE if db_file is None else db_file, account["user_id"]
            )
            try:
                client = ilink.Client(
                    session, base_url=account["base_url"], token=account["token"]
                )
                await client.send_text(account["user_id"], text, context_token)
                return "ilink"
            except Exception as exc:
                # A timeout has no message of its own.
                reason = f"{type(exc).__name__}: {exc}"[:300]
                errors.append(f"ilink: {reason}")
                log.warning("ClawBot did not take the alert (%s session token): %s",
                            "with a" if context_token else "no", reason)

        if api_base and wxid:
            try:
                async with session.post(
                    f"{api_base}/api/sendtxtmsg",
                    json={"wxid": wxid, "content": text},
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    body = await resp.json(content_type=None)
                if resp.status == 200 and isinstance(body, dict) and body.get("code") == 200:
                    return "pcwx"
                errors.append(f"pcwx: HTTP {resp.status} {str(body)[:160]}")
            except Exception as exc:
                errors.append(f"pcwx: {exc}")

        if not errors:
            raise RuntimeError(
                "no standalone alert channel configured (missing account.json and PCWX/OWNER_WXID)"
            )
        raise RuntimeError("; ".join(errors))

    if http is not None:
        return await _send(http)
    async with aiohttp.ClientSession() as session:
        return await _send(session)


def _match(message: str) -> tuple[str, str, float]:
    """(kind, plain words, cooldown) for a log message."""
    for pattern, text, cooldown in PLAIN:
        if pattern.search(message):
            return pattern.pattern, text, cooldown
    return re.sub(r"[0-9a-f]{6,}|\d+", "#", message)[:60], "程序报了一个错误", COOLDOWN_S


class AlertHandler(logging.Handler):
    def __init__(self, send: Callable[[str], Awaitable[None]], loop: asyncio.AbstractEventLoop):
        super().__init__(level=logging.WARNING)
        self.send = send
        self.loop = loop
        self.last: dict[str, float] = {}
        self.pending: set[str] = set()
        self.retry_after: dict[str, float] = {}

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith(LOGGER) or not record.name.startswith("wxbot"):
            return
        try:
            message = record.getMessage()
        except Exception:
            return
        kind, plain, cooldown = _match(message)
        # Logging can run in a worker thread; all delivery state belongs to the event loop.
        self.loop.call_soon_threadsafe(self._queue, kind, plain, cooldown)

    def _queue(self, kind: str, plain: str, cooldown: float) -> None:
        now = time.time()
        if kind in self.pending or now < self.retry_after.get(kind, 0):
            return
        if kind in self.last and now - self.last[kind] < cooldown:
            return
        self.pending.add(kind)
        quiet = f"{cooldown // 3600:g} 小时" if cooldown >= 3600 else f"{cooldown // 60:g} 分钟"
        # Raw logs can carry messages, openids or credentials. Only fixed summaries leave the process.
        text = f"⚠️ 机器人提醒：{plain}\n（{time.strftime('%H:%M')}，同类问题 {quiet}内不再重复提醒）"
        spawn(self._safe_send(text, kind))

    async def _safe_send(self, text: str, kind: str) -> None:
        try:
            await self.send(text)
        except Exception:
            # Short backoff on the next matching event, not a successful-delivery cooldown.
            self.retry_after[kind] = time.time() + 60
            logging.getLogger(LOGGER).warning("could not deliver alert; retry on next matching event after 60s")
        else:
            self.last[kind] = time.time()
            self.retry_after.pop(kind, None)
        finally:
            self.pending.discard(kind)
