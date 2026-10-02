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


def year_notice(code: str, missing: int | None, year: int | None) -> str | None:
    """When the default Handbook dropped a unit and we read an earlier one (the site says the same)."""
    if not (missing and year and missing != year):
        return None
    return (f"ℹ️ {code} 不在 {missing} 年 Handbook 中（可能已改课程代码或撤课），以下是 {year} 年 Handbook 的内容；"
            f"规划明年选课前请向学院确认。")


def format_answer(data: dict[str, Any], i18n: HubI18n | None = None, notice: str | None = None) -> HubAnswer | None:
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
    if notice:
        lines.append(notice)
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


OVERVIEW_BUDGET = 1500      # bytes; a 订阅号 reply is capped at 2048 and may carry a welcome as well
# (overview chars, learning-outcome chars, outcomes shown) - tried in order until the reply fits.
PROFILES = [(170, 60, 4), (130, 46, 4), (100, 36, 4), (80, 28, 3), (60, 24, 3)]


def _brief(text: str, n: int) -> str:
    """At most n characters, ending on a sentence when there is one."""
    text = " ".join((text or "").split())
    if len(text) <= n:
        return text
    cut = text[:n]
    end = max(cut.rfind("。"), cut.rfind("；"), cut.rfind("."))
    return cut[: end + 1] if end >= n // 2 else cut.rstrip("，、 ") + "…"


def _zh(text: str | None) -> bool:
    return bool(text and _CJK.search(text))


def _requisite_lines(i18n: HubI18n, unit: dict[str, Any]) -> list[str]:
    out = []
    for r in unit.get("requisites") or []:
        codes = [str(i.get("code")) for i in r.get("items") or [] if isinstance(i, dict) and i.get("code")]
        kind = i18n.term("requisiteType", r.get("requisite_type") or "") or "要求"
        if codes:
            out.append(f"{kind}：" + f" {i18n.term('connector', r.get('connector') or 'AND')} ".join(codes))
        elif _zh(r.get("description")):
            out.append(f"{kind}：" + _brief(r["description"], 60))
    return out


def _offering_line(i18n: HubI18n, unit: dict[str, Any]) -> str | None:
    by_campus: dict[str, list[str]] = {}
    for o in unit.get("offerings") or []:
        campus = o.get("campus")
        if campus:
            by_campus.setdefault(campus, [])
            if o.get("teaching_period") and o["teaching_period"] not in by_campus[campus]:
                by_campus[campus].append(o["teaching_period"])
    if not by_campus:
        return None
    # The reader is a Monash Malaysia student: their campus first.
    order = sorted(by_campus, key=lambda c: (not c.startswith("马来西亚") and not c.startswith("Malaysia"), c))
    return "📍 开课：" + "；".join(f"{c}（{'、'.join(by_campus[c])}）" if by_campus[c] else c for c in order[:3])


def format_overview(unit: dict[str, Any], i18n: HubI18n | None = None, missing_year: int | None = None) -> HubAnswer:
    """What a student means by "FIT2102 学什么": the unit's summary, learning outcomes and assessment,
    from /units/{code}. The Chinese is the site's own (machine translated, partly reviewed - and it
    says so); text with no Chinese is not pasted, the Handbook link is the way to the original."""
    i18n = i18n or _i18n.get()
    code, year = unit.get("unit_code"), unit.get("academic_year")
    link_year = f"?year={year}" if missing_year else ""
    tail = []
    if unit.get("source_url"):
        tail.append(f"🔗 Handbook 官网：{unit['source_url']}")
    tail.append(f"📘 Monash Hub：{config.HUB_SITE}/units/{code}{link_year}")

    def build(profile: tuple[int, int, int], extras: bool) -> str:
        ov_n, out_n, out_k = profile
        lines = [f"{code} · {unit.get('title') or ''}（{year} Handbook）"]
        meta = [f"{unit['credit_points']} 学分" if unit.get("credit_points") else "", unit.get("level") or "",
                unit.get("faculty") or unit.get("school") or ""]
        lines.append("｜".join(m for m in meta if m))
        notice = year_notice(code, missing_year, year)
        if notice:
            lines.append(notice)
        if _zh(unit.get("overview")):
            lines.append("📖 课程简介：" + _brief(unit["overview"], ov_n))
        outcomes = [o for o in unit.get("learning_outcomes") or [] if _zh(o.get("description"))]
        if outcomes:
            lines.append("🎯 学习目标：")
            lines.extend(f"{n}. {_brief(o['description'], out_n)}" for n, o in enumerate(outcomes[:out_k], 1))
            if len(outcomes) > out_k:
                lines.append(f"…共 {len(outcomes)} 条，全文见官网")
        elif unit.get("learning_outcomes") or unit.get("overview"):
            lines.append("📖 简介和学习目标暂无中文，英文原文见官网链接")
        assessments = unit.get("assessments") or []
        if assessments:
            exam = {True: "含考试", False: "Handbook 未列期末考试"}.get(unit.get("has_exam"), "")
            lines.append(f"📝 考核方式（{exam}）：" if exam else "📝 考核方式：")
            for a in assessments[:6]:
                weight = f"{a['weight']}%" if a.get("weight") not in (None, "") else ""
                hurdle = i18n.term("hurdle", a.get("hurdle")) if a.get("hurdle") else ""
                kind = i18n.term("assessmentType", a.get("type")) if a.get("type") else ""
                cells = [_brief(str(a.get("name") or "").strip(), 36), kind, weight + (f"（{hurdle}）" if hurdle else "")]
                lines.append("· " + "｜".join(c for c in cells if c))
        if extras:
            offering = _offering_line(i18n, unit)
            if offering:
                lines.append(offering)
            lines.extend(_requisite_lines(i18n, unit))
        note = _translation_note(i18n, unit.get("translation"))
        if note and (_zh(unit.get("overview")) or outcomes):
            lines.append(note)
        return "\n".join(lines + tail)

    text = build(PROFILES[0], True)
    for profile in PROFILES:
        text = build(profile, True)
        if len(text.encode()) <= OVERVIEW_BUDGET:
            break
    else:
        text = build(PROFILES[-1], False)
    return HubAnswer("strong", text, "handbook_overview")


def not_found_answer(code: str) -> HubAnswer:
    return HubAnswer("strong", f"没有在已收录的各年 Handbook 里找到 {code}。请检查课程代码是否写对，"
                     f"或者到 Monash Hub 按课程名称搜索：\n📘 {config.HUB_SITE}/units", "unit_not_found")


async def _call(session: aiohttp.ClientSession, method: str, path: str, timeout: float, **kw: Any
                ) -> tuple[int, Any]:
    """(HTTP status, JSON body); (0, None) when the hub cannot be reached."""
    try:
        async with session.request(method, f"{config.HUB_API}{path}", timeout=aiohttp.ClientTimeout(total=timeout),
                                   **kw) as resp:
            body = await resp.json() if resp.status == 200 else None
            return resp.status, body
    except Exception as exc:
        log.warning("hub %s %s failed: %s", method, path, exc)
        return 0, None


async def ask(session: aiohttp.ClientSession, question: str, timeout: float = 2.5) -> HubAnswer | None:
    """Monash Hub's answer, in Chinese. Two things /ask does not do for us, done here:
    - an answer that is only a link ("FIT2102学什么") becomes the unit's summary, outcomes and assessment;
    - when the default Handbook year has dropped the unit (FIT2004 is gone from 2027), read the latest
      year that lists it, and say so."""
    payload = {"query": question[:500]}
    status, data = await _call(session, "POST", "/ask", timeout, params={"locale": "zh"}, json=payload)
    if not data:
        return None
    code, missing, year = data.get("unit_code"), None, None

    if data.get("answer_type") == "unit_not_found" and code:
        status, unit = await _call(session, "GET", f"/units/{code}", timeout, params={"locale": "zh"})
        if status == 404:
            return not_found_answer(code)
        if not unit:
            return None
        missing, year = unit.get("not_in_year") or (data.get("title_params") or {}).get("year"), unit.get("academic_year")
        status, data = await _call(session, "POST", "/ask", timeout, params={"locale": "zh"},
                                   json={**payload, "year": year})
        if not data:
            return None

    if data.get("answer_type") == "handbook_overview" and code:
        params = {"locale": "zh", **({"year": year} if year else {})}
        status, unit = await _call(session, "GET", f"/units/{code}", timeout, params=params)
        if unit:
            return format_overview(unit, missing_year=missing)

    if data.get("answer_type") == "handbook_workload" and code:
        # /ask leaves the workload paragraph in English; the unit detail has the site's Chinese for it.
        english = [b for b in data.get("blocks") or [] if b.get("type") == "text" and not _zh(b.get("text"))]
        answer_year = (data.get("title_params") or {}).get("year") or year
        if english:
            params = {"locale": "zh", **({"year": answer_year} if answer_year else {})}
            status, unit = await _call(session, "GET", f"/units/{code}", timeout, params=params)
            if unit and _zh(unit.get("workload_requirements")):
                english[0]["text"] = unit["workload_requirements"]

    return format_answer(data, notice=year_notice(code or "", missing, year))
