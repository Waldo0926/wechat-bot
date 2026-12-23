"""Tell the owner when an official page that an answer is built on has changed.

The answers in qa/ and Monash Hub's FAQ are written by hand. Monash Hub re-reads the official pages
and keeps every version, but nobody was told when a page an answer quotes changed: on 2026-12-17
Monash announced free graduation ceremonies on its graduations page and both the bot and the Hub
still answered without it. Monash Hub's /official-changes lists the pages that changed since a time,
with the sentences added and removed and the Hub FAQ entries citing each one. Every few hours this
reads it and sends the owner the pages that a Hub FAQ or one of the bot's own answers cites.

It only reports. Changing an answer is the owner's call (AGENTS.md: better "不知道" than a guess).
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from . import hub
from .brain import Out
from .kb import KB

log = logging.getLogger("wxbot.watch")

CHECK_S = 6 * 3600
CURSOR = "official_watch_since"
#: Lines per page and pages per message: enough to see what moved, the page is one tap away.
LINES_PER_PAGE = 3
LINE_CHARS = 120
MAX_PAGES = 5

_URL = re.compile(r"https?://[^\s，。；）)」】]+")


_WRITTEN_DATE = re.compile(
    r"(?<![0-9])20[0-9]{2}-[0-9]{1,2}-[0-9]{1,2}(?![0-9])|[0-9]{1,2}\s*月\s*[0-9]{1,2}"
    r"|(?<![0-9])[0-9]{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*",
    re.IGNORECASE,
)


def answer_urls(kb: KB) -> dict[str, list[tuple[int, str]]]:
    """Official page (hub._url_key) -> the bot's answers that link it: (qa id, first phrasing)."""
    rows = kb.db.execute(
        "SELECT qa.id, qa.url, qa.answer, "
        "(SELECT text FROM qa_phrase WHERE qa_id=qa.id ORDER BY id LIMIT 1) AS question FROM qa"
    ).fetchall()
    found: dict[str, list[tuple[int, str]]] = {}
    for row in rows:
        urls = set(_URL.findall(row["answer"] or ""))
        if row["url"]:
            urls.add(row["url"])
        for url in urls:
            if "monash.edu" not in url:
                continue
            refs = found.setdefault(hub._url_key(url), [])
            if all(ref[0] != row["id"] for ref in refs):
                refs.append((row["id"], row["question"] or ""))
    return found


def _clip(line: str) -> str:
    return line if len(line) <= LINE_CHARS else line[: LINE_CHARS - 1] + "…"


def describe(
    changes: list[dict[str, Any]], answers: dict[str, list[tuple[int, str]]],
    dated_ids: set[int] | None = None,
) -> str:
    """One message for the owner, or "" when no changed page is cited by an answer."""
    parts: list[str] = []
    skipped: list[str] = []
    for change in changes:
        mine = answers.get(hub._url_key(change.get("url") or ""), [])
        faqs = change.get("faqs") or []
        if not mine and not faqs:
            continue
        if len(parts) >= MAX_PAGES:
            skipped.append(change.get("title") or change.get("url") or "")
            continue
        lines = [f"📄 {change.get('title') or ''}", change.get("url") or ""]
        is_calendar = change.get("slug") == "malaysia-principal-dates-for-monash-university-malay"
        if mine:
            if is_calendar and dated_ids is not None:
                for contains_date, label in ((True, "正文含日期，待核对"), (False, "引用校历")):
                    refs = [f"「{q}」(#{i})" for i, q in mine if (i in dated_ids) == contains_date]
                    if refs:
                        lines.append(f"{label}：" + "、".join(refs[:3]))
            else:
                lines.append("机器人回答：" + "、".join(f"「{q}」(#{i})" for i, q in mine[:3]))
        if faqs:
            lines.append("Monash Hub FAQ：" + "、".join(f"「{f.get('question', '')}」" for f in faqs[:3]))
        calendar = change.get("calendar") if is_calendar else None
        if is_calendar and not calendar:
            lines.append("校历表已更新，请打开原文核对退课、期中假和考试日期。")
            parts.append("\n".join(lines))
            continue
        diff = calendar or change
        for sign, key, more in (("+", "added", "more_added"), ("−", "removed", "more_removed")):
            got = diff.get(key) or []
            lines += [f"{sign} {_clip(s)}" for s in got[:LINES_PER_PAGE]]
            extra = max(0, len(got) - LINES_PER_PAGE) + (diff.get(more) or 0)
            if extra > 0:
                lines.append(f"{sign} …还有 {extra} " + ("条日期" if calendar else "句"))
        parts.append("\n".join(lines))
    if not parts:
        return ""
    text = "🔔 官网有页面改了，下面这些回答引用了它，看看要不要改\n\n" + "\n\n".join(parts)
    if skipped:
        text += f"\n\n另外还有 {len(skipped)} 个页面也改了：" + "、".join(skipped[:5])
    return text


async def check_once(kb: KB, session: Any, now: datetime | None = None) -> str:
    """Read the changes since the stored cursor and return the message to send ("" for none).

    The first run only sets the cursor, so a new install does not report a month of old changes.
    The cursor moves only when the Hub answered.
    """
    now = now or datetime.now(UTC)
    since = kb.kv_get(CURSOR)
    if not since:
        kb.kv_set(CURSOR, now.isoformat())
        return ""
    status, body = await hub._call(session, "GET", "/official-changes", 20.0, params={"since": since})
    if status != 200 or not isinstance(body, dict):
        return ""
    dated_ids = {
        row["id"] for row in kb.db.execute("SELECT id, answer FROM qa")
        if _WRITTEN_DATE.search(_URL.sub("", row["answer"] or ""))
    }
    text = describe(body.get("changes") or [], answer_urls(kb), dated_ids)
    kb.kv_set(CURSOR, body.get("until") or now.isoformat())
    return text


async def official_watch(kb: KB, session: Any, targets: Callable[[], list[str]],
                         deliver: Callable[[list[Out]], Awaitable[object]]) -> None:
    while True:
        await asyncio.sleep(CHECK_S)
        try:
            text = await check_once(kb, session)
            if text:
                await deliver([Out(to, text) for to in targets()])
                log.info("official page changes sent (%d bytes)", len(text.encode()))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("official page watch failed: %s", exc)
