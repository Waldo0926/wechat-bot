"""Ask Monash Hub's model-free /ask endpoint and turn its answer into a Chinese WeChat message.

We ask with ?locale=zh. Official FAQ answers and page titles then come back in Chinese already
(with a ``translation`` marker saying how they were translated); Handbook answers come back as
English plus translation keys, which hub_i18n renders the way the website does. The official
link always goes with the answer, so the English original is one tap away.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

import aiohttp

from . import config
from .hub_i18n import Cached, HubI18n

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
MAX_TEXT = 300
MAX_ROWS = 6

# Monash Hub's wording for what a translation is (TranslationNotice.vue), shortened for a chat.
TRANSLATION_LABEL = {"machine": "translation.label.machine", "mixed": "translation.label.mixed",
                     "human": "translation.label.human"}
AUSTRALIA_NOTE = "📍 以上内容取自 Monash 澳大利亚校区网站，马来西亚校区的规定可能不同，请以 monash.edu.my 为准。"

_i18n = Cached(config.HUB_I18N_DIR)


@dataclass
class HubAnswer:
    strength: str      # strong | medium | weak
    text: str
    answer_type: str


def _clip(text: str, n: int = MAX_TEXT) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


_HOURS = re.compile(r"^(\d+(?:\.\d+)?) hours?$")
_CJK = re.compile(r"[\u4e00-\u9fff]")


def _cell(i18n: HubI18n, block: dict[str, Any], row: dict[str, Any], key: str) -> str | None:
    value = row.get(key)
    if value in (None, ""):
        return None
    kind = (block.get("terms") or {}).get(key)
    text = i18n.term(kind, str(value)) if kind else str(value)
    m = _HOURS.match(text)
    return f"{m.group(1)} 小时" if m else text


def _table(i18n: HubI18n, block: dict[str, Any]) -> list[str]:
    keys = block.get("keys") or []
    col_keys = block.get("column_keys") or []
    headers = [i18n.t(k) or c for k, c in zip(col_keys, block.get("columns") or [])] if col_keys else []
    lines = []
    # "#" columns carry no meaning in a chat list; the other headers say what the cells are.
    shown = [(k, h) for k, h in zip(keys, headers or keys) if h not in ("#",)]
    if headers:
        lines.append("（" + "｜".join(h for _, h in shown) + "）")
    for row in (block.get("rows") or [])[:MAX_ROWS]:
        cells = [_cell(i18n, block, row, k) or "—" for k, _ in shown]
        lines.append("· " + "｜".join(cells))
    extra = len(block.get("rows") or []) - MAX_ROWS
    if extra > 0:
        lines.append(f"· …还有 {extra} 项")
    caption = i18n.say(block.get("caption_key"), block.get("caption"), block.get("caption_params"))
    if caption:
        lines.append(caption)
    return lines


def _requisites(i18n: HubI18n, block: dict[str, Any]) -> list[str]:
    kind = i18n.term("requisiteType", block.get("requisite_type") or "")
    parts = []
    for g in block.get("groups") or []:
        joiner = f" {i18n.term('connector', g.get('connector') or 'AND')} "
        items = [str(i.get("code") or i.get("unit_code") or i.get("label") or "") if isinstance(i, dict) else str(i)
                 for i in g.get("items") or []]
        items = [i for i in items if i]
        if items:
            parts.append(joiner.join(items))
        elif g.get("description"):
            parts.append(_clip(g["description"], 200))
    return [f"{kind}：" + "；".join(parts)] if parts else []


def _blocks(i18n: HubI18n, blocks: list[dict[str, Any]], handbook: bool = False) -> list[str]:
    out: list[str] = []
    for b in blocks:
        t = b.get("type")
        if t == "verdict":
            out.append(i18n.say(b.get("key"), b.get("text"), b.get("params"), b.get("terms")))
        elif t == "text":
            title = i18n.say(b.get("title_key"), b.get("title"))
            body = b.get("text") or ""
            if handbook and not _CJK.search(body):
                # Handbook prose has no reviewed Chinese, and the website never machine-translates
                # it. A paragraph of English in a Chinese chat reads as noise; point to it instead.
                out.append(f"【{title or 'Handbook 说明'}】英文原文见下方 Handbook 官网链接")
                continue
            if title:
                out.append(f"【{title}】")
            out.append(_clip(body))
        elif t == "table":
            out.extend(_table(i18n, b))
        elif t == "requisite_group":
            out.extend(_requisites(i18n, b))
        elif t == "list":
            for item in (b.get("items") or [])[:MAX_ROWS]:
                out.append("· " + _clip(item if isinstance(item, str) else str(item.get("text") or item), 150))
    return [line for line in out if line]


def _translation_note(i18n: HubI18n, tr: dict[str, Any] | None) -> str | None:
    if not tr:
        return None
    kind = "mixed" if tr.get("machine") and tr.get("reviewed") else "machine" if tr.get("machine") else "human"
    label = i18n.t(TRANSLATION_LABEL[kind]) or ""
    note = f"ℹ️ 中文为{label.rstrip('。')}，以官网英文原文为准。" if label else "ℹ️ 中文为翻译，以官网英文原文为准。"
    if tr.get("stale"):
        note += (i18n.t("translation.stale") or "")
    return note


def format_answer(data: dict[str, Any], i18n: HubI18n | None = None) -> HubAnswer | None:
    i18n = i18n or _i18n.get()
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
        machine = None
        for n, p in enumerate(items, 1):
            where = "（澳洲校区）" if p.get("applies_to") == "australia" else ""
            lines.append(f"{n}. {p.get('title')}{where}\n{p.get('url')}")
            machine = machine or p.get("translation")
        if machine:
            lines.append("ℹ️ 页面标题为翻译，点链接看官网英文原文。")
        return HubAnswer(strength, "\n".join(lines), atype)

    title = i18n.say(data.get("title_key"), data.get("title"), data.get("title_params"))
    lines.append(f"最接近的官方说明：{title}" if atype == "official_faq" else title)
    lines.extend(_blocks(i18n, data.get("blocks") or [], handbook=bool(data.get("unit_code"))))
    caveat = i18n.say(data.get("caveat_key"), data.get("caveat"))
    if caveat:
        lines.append(f"⚠️ {_clip(caveat, 200)}")
    note = _translation_note(i18n, data.get("translation"))
    if note:
        lines.append(note)
    if data.get("applies_to") == "australia":
        lines.append(AUSTRALIA_NOTE)

    for s in data.get("sources") or []:
        if s.get("url"):
            label = "Handbook 官网" if s.get("kind") == "handbook" else "官网原文"
            lines.append(f"🔗 {label}：{s['url']}")
    if data.get("unit_code"):
        lines.append(f"📘 Monash Hub：{config.HUB_SITE}/units/{data['unit_code']}")
    return HubAnswer(strength, "\n".join(lines), atype)


async def ask(session: aiohttp.ClientSession, question: str, timeout: float = 3.0) -> HubAnswer | None:
    try:
        async with session.post(f"{config.HUB_API}/ask", params={"locale": "zh"}, json={"query": question[:500]},
                                timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status != 200:
                log.warning("hub /ask HTTP %s", resp.status)
                return None
            data = await resp.json()
    except Exception as exc:
        log.warning("hub /ask failed: %s", exc)
        return None
    return format_answer(data)
