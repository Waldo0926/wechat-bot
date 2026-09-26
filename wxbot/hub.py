"""Ask Monash Hub's model-free /ask endpoint and turn its answer blocks into a WeChat text message."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

import aiohttp

from . import config

log = logging.getLogger(__name__)

# How much we trust each Monash Hub answer type.
#   strong - answered from parsed Handbook fields for a named unit.
#   medium - the closest curated FAQ; can be the wrong FAQ, so it is framed as "closest".
#   weak   - a list of possibly relevant official pages.
STRENGTH = {
    "handbook_requisite": "strong",
    "handbook_assessment": "strong",
    "handbook_offering": "strong",
    "handbook_workload": "strong",
    "handbook_overview": "strong",
    "subjective": "strong",
    "official_faq": "medium",
    "official_search": "weak",
}
# Monash Hub finds unit codes with \b...\b, and Python counts CJK characters as word characters,
# so "FIT2004有期末考试吗" has no boundary after the code and the unit is missed. Spacing the code
# out works around it until the hub's regex is fixed.
_UNIT_IN_TEXT = re.compile(r"(?<![A-Za-z])([A-Za-z]{3,4})\s?-?\s?(\d{4})(?!\d)")


def space_unit_codes(question: str) -> str:
    return re.sub(r"\s+", " ", _UNIT_IN_TEXT.sub(lambda m: f" {m.group(1).upper()}{m.group(2)} ", question)).strip()


MAX_TEXT = 420
MAX_ROWS = 6


@dataclass
class HubAnswer:
    strength: str      # strong | medium | weak
    text: str
    answer_type: str


def _clip(text: str, n: int = MAX_TEXT) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _table(block: dict[str, Any]) -> list[str]:
    keys = block.get("keys") or []
    lines = []
    for row in (block.get("rows") or [])[:MAX_ROWS]:
        cells = [str(row.get(k)) for k in keys if row.get(k) not in (None, "")]
        lines.append("· " + " | ".join(cells))
    extra = len(block.get("rows") or []) - MAX_ROWS
    if extra > 0:
        lines.append(f"· …还有 {extra} 项")
    if block.get("caption"):
        lines.append(f"（{block['caption']}）")
    return lines


def _requisites(block: dict[str, Any]) -> list[str]:
    kind = {"prerequisite": "先修", "corequisite": "同修", "prohibition": "互斥"}.get(
        block.get("requisite_type") or "", block.get("requisite_type") or "")
    parts = []
    for g in block.get("groups") or []:
        items = [str(i.get("code") or i.get("unit_code") or i.get("label") or i) if isinstance(i, dict) else str(i)
                 for i in g.get("items") or []]
        if items:
            parts.append(f" {g.get('connector') or 'AND'} ".join(items))
        elif g.get("description"):
            parts.append(_clip(g["description"], 200))
    if not parts:
        return [f"{kind}要求：Handbook 未列出"]
    return [f"{kind}要求：" + "；".join(parts)]


def _blocks(blocks: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for b in blocks:
        t = b.get("type")
        if t in ("verdict", "text"):
            if b.get("title"):
                out.append(f"【{b['title']}】")
            out.append(_clip(b.get("text") or ""))
        elif t == "table":
            out.extend(_table(b))
        elif t == "requisite_group":
            out.extend(_requisites(b))
        elif t == "list":
            for item in (b.get("items") or [])[:MAX_ROWS]:
                out.append("· " + _clip(item if isinstance(item, str) else str(item.get("text") or item), 150))
    return [line for line in out if line]


def format_answer(data: dict[str, Any]) -> HubAnswer | None:
    atype = data.get("answer_type") or ""
    strength = STRENGTH.get(atype)
    if not strength:
        return None
    lines: list[str] = []

    if atype == "official_search":
        items = []
        for b in data.get("blocks") or []:
            if b.get("type") == "page_list":
                items = (b.get("items") or [])[:3]
        if not items:
            return None
        lines.append("Monash Hub 里找到这些可能相关的官方页面：")
        for i, p in enumerate(items, 1):
            lines.append(f"{i}. {p.get('title')}\n{p.get('url')}")
        return HubAnswer(strength, "\n".join(lines), atype)

    title = data.get("title") or ""
    if atype == "official_faq":
        lines.append(f"最接近的官方说明：{title}")
    else:
        lines.append(title)
    lines.extend(_blocks(data.get("blocks") or []))
    if data.get("caveat"):
        lines.append(f"⚠️ {_clip(data['caveat'], 200)}")

    links = []
    for s in data.get("sources") or []:
        if s.get("url"):
            links.append(f"🔗 官网（{s.get('label') or '来源'}）：{s['url']}")
    if data.get("unit_code"):
        links.append(f"📘 Monash Hub：{config.HUB_SITE}/units/{data['unit_code']}")
    lines.extend(links)
    return HubAnswer(strength, "\n".join(lines), atype)


async def ask(session: aiohttp.ClientSession, question: str, timeout: float = 3.0) -> HubAnswer | None:
    try:
        async with session.post(f"{config.HUB_API}/ask", json={"query": space_unit_codes(question)[:500]},
                                headers={"Accept-Language": "zh"},
                                timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status != 200:
                log.warning("hub /ask HTTP %s", resp.status)
                return None
            data = await resp.json()
    except Exception as exc:
        log.warning("hub /ask failed: %s", exc)
        return None
    return format_answer(data)
