"""Ask Monash Hub's model-free /ask endpoint and turn its answer into a Chinese WeChat message.

We ask with ?locale=zh. Official FAQ answers and page titles then come back in Chinese already
(with a ``translation`` marker saying how they were translated); Handbook answers come back as
English plus translation keys, which hub_i18n renders the way the website does. The official
link always goes with the answer, so the English original is one tap away.
"""
from __future__ import annotations

import asyncio
import datetime
import logging
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import aiohttp
import jieba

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
    "handbook_outcomes": "strong",
    "subjective": "strong",
    "official_faq": "medium",
    "official_search": "weak",
    "community_fallback": "weak",
}
MAX_TEXT = 300
MAX_ROWS = 6
# The bot's readers are Monash Malaysia students (马莫百科): Australia-only pages go last. Malaysia and
# all-campus pages keep the Hub's relevance order - ranking every Malaysia page first put a pharmacy
# page above "internal course transfer" for 转专业.
CAMPUS_RANK = {"malaysia": 0, "all": 0, "australia": 2}


@dataclass
class HubError:
    """Monash Hub could not be asked (down, deploying, timed out) - not the same as "no answer"."""
    reason: str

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


# A Handbook year typed in the question: "FIT2102 2026", "2026版", "2026 年的 FIT2102", or 今年/明年/去年.
# Unit and degree codes are taken out first, so the 2004 in FIT2004 and the 2026 in B2026 are not years.
_UNIT_IN_TEXT = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{3,4}\s?-?\s?[0-9]{4}(?![A-Za-z0-9])")
_CODE_IN_TEXT = re.compile(_UNIT_IN_TEXT.pattern + r"|(?<![A-Za-z0-9])[ABCDEFLMPSabcdeflmps][0-9]{4}(?![A-Za-z0-9])")
_YEAR_WORD = re.compile(r"(?<![0-9])(20[1-3][0-9])(?![0-9])\s*(?:年版|年的|年|版)?|今年|明年|去年")


def split_year(question: str) -> tuple[str, int | None]:
    """(the question without the year words, the Handbook year asked for or None)."""
    year: int | None = None

    def take(m: re.Match[str]) -> str:
        nonlocal year
        if year is None:
            word = m.group(0)
            this = time.localtime().tm_year
            year = int(m.group(1)) if m.group(1) else this + {"今年": 0, "明年": 1, "去年": -1}[word]
        return " "

    kept: list[str] = []
    pos = 0
    for code in _CODE_IN_TEXT.finditer(question):
        kept.append(_YEAR_WORD.sub(take, question[pos:code.start()]))
        kept.append(code.group(0))
        pos = code.end()
    kept.append(_YEAR_WORD.sub(take, question[pos:]))
    return " ".join("".join(kept).split()), year


def wanted_year(question: str) -> tuple[str, int | None]:
    """The year to ask the Hub for: one typed in the question, else WXBOT_HUB_YEAR, else None (the
    Hub's default). Also the question with the year words removed, so they are not search keywords."""
    clean, year = split_year(question)
    return clean, year or config.HUB_YEAR


def years_hint(code: str, shown: int | None, available: list[int] | None) -> str | None:
    """Other Handbook years that list the unit, and how to ask for one. Up to two, newest first."""
    others = [int(y) for y in available or [] if y and int(y) != shown][:2]
    if not others:
        return None
    return f"📅 {code} 还有 {' / '.join(map(str, others))} 年的 Handbook，回复「{code} {others[0]}」查看"


def community_lines(data: dict[str, Any], limit: int = 2) -> list[str]:
    """Monash Hub's related community posts: student experience, so always labelled as such and
    never the first thing in a reply. Solved threads first, then ones with answers."""
    posts = [p for p in data.get("related_community") or [] if isinstance(p, dict) and p.get("id") and p.get("title")]
    posts = [p for p in posts if p.get("is_solved")] + [p for p in posts if not p.get("is_solved") and p.get("answer_count")]
    if not posts:
        return []
    lines = ["💬 社区里相关的讨论（学生经验，非官方）："]
    for p in posts[:limit]:
        state = "已解决" if p.get("is_solved") else f"{p['answer_count']} 个回答"
        lines.append(f"· {_brief(str(p['title']), 40)}（{state}）{config.HUB_SITE}/community/post/{p['id']}")
    return lines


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
                items = b.get("items") or []
        # sorted() is stable, so the Hub's relevance order holds within each campus group.
        items = sorted(items, key=lambda p: CAMPUS_RANK.get(p.get("applies_to") or "", 1))[:3]
        if not items:
            return None
        lines.append("Monash Hub 里找到这些相关的官方页面：")
        machine = None
        for n, p in enumerate(items, 1):
            title = p.get("title") or ""
            where = {"australia": "（澳洲校区）", "malaysia": "（马来西亚校区）"}.get(p.get("applies_to") or "", "")
            # Monash Hub now puts the campus in the title itself ("费用和资金（马来西亚校区）").
            if where and (where.strip("（）") in title or ("澳大利亚" in title and "澳洲" in where)):
                where = ""
            lines.append(f"{n}. {title}{where}")
            if _useful_summary(p.get("summary")):
                # The page's own summary (the Hub's translation of it), so every hit says something
                # before anyone taps. The top hit gets the longest one.
                lines.append("   " + _brief(p["summary"], 90 if n == 1 else 60))
            if p.get("slug"):
                # Every page has a Chinese version on Monash Hub, not only the top hit.
                lines.append(f"   📘 中文全文：{config.HUB_SITE}/guides/{p['slug']}")
            lines.append(f"   🔗 {p.get('url')}")
            machine = machine or p.get("translation")
        if machine:
            lines.append("ℹ️ 标题和摘要为翻译，以官网英文原文为准。")
        lines.extend(community_lines(data))
        lines.extend(_suggestions(data))
        return HubAnswer(strength, "\n".join(lines), atype)

    if atype == "community_fallback":
        # Nothing official: the Hub offers community threads only. Worth a reply when there are some
        # (the asker can still say 人工); otherwise it is a miss, as before.
        lines = community_lines(data)
        return HubAnswer(strength, "\n".join(lines), atype) if lines else None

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
    lines.extend(_hub_links(data))
    lines.extend(community_lines(data))
    if atype == "official_faq":
        lines.extend(_suggestions(data))
    return HubAnswer(strength, "\n".join(lines), atype)


def _hub_links(data: dict[str, Any]) -> list[str]:
    """Where the answer is on Monash Hub: the guide page an FAQ comes from (it shows the FAQ with the
    whole page in Chinese), the unit, and any page the answer links to. Each URL once."""
    links: dict[str, str] = {}
    if data.get("page_slug"):
        links[f"{config.HUB_SITE}/guides/{data['page_slug']}"] = "📘 Monash Hub 中文全文"
    if data.get("unit_code"):
        links.setdefault(f"{config.HUB_SITE}/units/{data['unit_code']}", "📘 Monash Hub")
    for b in data.get("blocks") or []:
        to = b.get("to") if b.get("type") == "link" else None
        if isinstance(to, str) and to.startswith("/"):
            links.setdefault(config.HUB_SITE + to, "📘 Monash Hub")
    return [f"{label}：{url}" for url, label in links.items()]


def _useful_summary(text: str | None) -> bool:
    """A Chinese sentence, not navigation crumbs ("学位课程与课程信息 • Handbook • 团队领导 …")."""
    return _zh(text) and (text or "").count("•") < 2


def teach_out_lines(i18n: HubI18n, unit: dict[str, Any] | None) -> list[str]:
    """The faculty's notice that a unit is being taught out and what replaces it. The wording is the
    faculty's and stays in English, as on the Hub's unit page (TeachOutNotice.vue)."""
    notice = (unit or {}).get("teach_out") or {}
    entries = [e for e in notice.get("entries") or [] if e.get("change") or e.get("plan")]
    if not entries:
        return []
    title = "📌 " + (i18n.t("teachOut.title") or "学院通知：这门课有变动")
    # Each faculty page is one campus's (applies_to). FIT2004's Australian and Malaysia entries list
    # different degrees; FIT1049's change is on the Australian page only, so it is labelled as such.
    campus = config.HUB_CAMPUS
    if campus and any(e.get("applies_to") for e in entries):
        here = [e for e in entries if e.get("applies_to") in (campus, None)]
        if not here:
            title += "（只有澳洲校区的页面写了，马来西亚校区的页面没有列这门课）" if campus == "malaysia" else ""
        entries = here or entries
    lines = [title]
    for e in entries[:3]:
        who = f"（{e['course']}）" if e.get("course") else ""
        lines.append("· " + "：".join(x for x in (f"{e.get('change') or ''}{who}", e.get("plan") or "") if x))
    sources = notice.get("sources") or {}
    used = [sources.get(e.get("source")) for e in entries] + list(sources.values())
    url = next((v.get("url") for v in used if isinstance(v, dict) and v.get("url")), None)
    lines.append("学院原文照录，请向学院确认是否适用于你的校区和入学年份。" + (f"\n🔗 {url}" if url else ""))
    return lines


def _suggestions(data: dict[str, Any]) -> list[str]:
    """The Hub's related curated questions - phrased so that sending one back gets its answer."""
    asks = [s for s in data.get("suggestions") or [] if isinstance(s, str) and _zh(s)][:2]
    return ["💡 也可以问：" + "　".join(f"「{s}」" for s in asks)] if asks else []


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
        lines.extend(teach_out_lines(i18n, unit))
        if extras and (hint := years_hint(code, year, unit.get("available_years"))):
            lines.append(hint)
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


# -- degrees (courses, in Monash's words) ------------------------------------------------------------

# Monash course codes are one faculty letter and four digits (C2001, B2000, S3701). Not the unit
# pattern: that needs three or four letters.
_COURSE_CODE = re.compile(r"(?<![A-Za-z0-9])([ABCDEFLMPSabcdeflmps])([0-9]{4})(?![A-Za-z0-9])")
COURSE_BUDGET = 1500


def course_codes(text: str) -> list[str]:
    seen: list[str] = []
    for letter, digits in _COURSE_CODE.findall(text or ""):
        code = f"{letter.upper()}{digits}"
        if code not in seen:
            seen.append(code)
    return seen


def _campus_order(campuses: list[str]) -> list[str]:
    return sorted(campuses, key=lambda c: (not c.startswith("马来西亚") and not c.startswith("Malaysia"), c))


def course_year_notice(code: str, missing: int | None, year: int | None) -> str | None:
    if not (missing and year and missing != year):
        return None
    return (f"ℹ️ {code} 不在 {missing} 年 Handbook 中（可能停招或改了代码），以下是 {year} 年 Handbook 的内容；"
            f"申请或转学位前请向学院确认。")


def format_course(course: dict[str, Any], i18n: HubI18n | None = None) -> HubAnswer:
    """What a student asking about a degree wants first: what it is, how long and how many credit
    points, where it is taught, its majors/minors and how the structure splits up - with links."""
    i18n = i18n or _i18n.get()
    code, year = course.get("course_code"), course.get("academic_year")
    missing = course.get("not_in_year")
    link_year = f"?year={year}" if missing else ""
    tail = []
    if course.get("source_url"):
        tail.append(f"🔗 Handbook 官网：{course['source_url']}")
    tail.append(f"📘 Monash Hub：{config.HUB_SITE}/courses/{code}{link_year}")

    def build(overview_n: int, parts_n: int) -> str:
        abbr = course.get("abbreviated_name")
        lines = [f"🎓 {code} · {course.get('title') or ''}（{abbr + '，' if abbr else ''}{year} Handbook）"]
        meta = [course.get("course_type") or "",
                f"{course['credit_points']} 学分" if course.get("credit_points") else "",
                f"{course['duration_years']:g} 年" if isinstance(course.get("duration_years"), (int, float)) else "",
                course.get("faculty") or ""]
        lines.append("｜".join(m for m in meta if m))
        if course.get("campuses"):
            lines.append("📍 校区：" + "、".join(_campus_order(list(course["campuses"]))))
        notice = course_year_notice(code, missing, year)
        if notice:
            lines.append(notice)
        if overview_n and _zh(course.get("overview")):
            lines.append("📖 简介：" + _brief(course["overview"], overview_n))
        majors: dict[str, list[str]] = {}
        for a in course.get("areas_of_study") or []:
            kind = a.get("aos_type") or "专业方向"
            if a.get("title") and a["title"] not in majors.setdefault(kind, []):
                majors[kind].append(a["title"])
        for kind, titles in majors.items():
            lines.append(f"🧭 {kind}：" + "、".join(titles[:8]) + ("等" if len(titles) > 8 else ""))
        parts = [c for c in course.get("containers") or [] if c.get("title")]
        if parts and parts_n:
            lines.append("🧱 课程结构：")
            for c in parts[:parts_n]:
                cp = f"（{c['credit_points']} 学分）" if c.get("credit_points") else ""
                lines.append(f"· {_brief(c['title'], 30)}{cp}")
            if len(parts) > parts_n:
                lines.append(f"· …共 {len(parts)} 部分，全部见下方链接")
        note = _translation_note(i18n, course.get("translation"))
        if note:
            lines.append(note)
        return "\n".join(lines + tail)

    for overview_n, parts_n in ((150, 6), (110, 5), (80, 4), (60, 3), (0, 3), (0, 0)):
        text = build(overview_n, parts_n)
        if len(text.encode()) <= COURSE_BUDGET:
            break
    return HubAnswer("strong", text, "course_overview")


# Area of study (major/minor/specialisation) codes: letters then two digits (MMEDCHEM01, ALGSFTWR01).
_AOS_CODE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{4,9}[0-9]{2})(?![A-Za-z0-9])")


def aos_codes(text: str) -> list[str]:
    return list(dict.fromkeys(c.upper() for c in _AOS_CODE.findall(text or "")))


def format_aos(aos: dict[str, Any], i18n: HubI18n | None = None) -> HubAnswer:
    i18n = i18n or _i18n.get()
    code, year, missing = aos.get("aos_code"), aos.get("academic_year"), aos.get("not_in_year")
    names = {c: (u or {}).get("title") for c, u in (aos.get("units") or {}).items()}
    tail = []
    if aos.get("source_url"):
        tail.append(f"🔗 Handbook 官网：{aos['source_url']}")
    tail.append(f"📘 Monash Hub：{config.HUB_SITE}/courses/aos/{code}" + (f"?year={year}" if missing else ""))

    def build(per_part: int, overview_n: int) -> str:
        kind = aos.get("aos_type") or "专业方向"
        lines = [f"🧭 {code} · {aos.get('title') or ''}（{kind}，{year} Handbook）"]
        meta = [aos.get("study_level") or "", f"{aos['credit_points']} 学分" if aos.get("credit_points") else "",
                aos.get("faculty") or ""]
        lines.append("｜".join(m for m in meta if m))
        if missing and year and missing != year:
            lines.append(f"ℹ️ {code} 不在 {missing} 年 Handbook 中，以下是 {year} 年 Handbook 的内容；选专业前请向学院确认。")
        if overview_n and _zh(aos.get("overview")):
            lines.append("📖 简介：" + _brief(aos["overview"], overview_n))
        parts = [c for c in aos.get("containers") or [] if c.get("title")]
        if parts:
            lines.append("🧱 结构：")
        for c in parts[:5]:
            cp = f"（{c['credit_points']} 学分）" if c.get("credit_points") else ""
            items = [i for i in c.get("items") or [] if i.get("code")]
            shown = "、".join(f"{i['code']} {names.get(i['code']) or i.get('name') or ''}".strip()
                             for i in items[:per_part])
            more = f" 等 {len(items)} 门" if len(items) > per_part else ""
            lines.append(f"· {_brief(c['title'], 24)}{cp}" + (f"：{shown}{more}" if shown else ""))
        note = _translation_note(i18n, aos.get("translation"))
        if note:
            lines.append(note)
        return "\n".join(lines + tail)

    for per_part, overview_n in ((8, 120), (5, 80), (3, 60), (2, 0), (0, 0)):
        text = build(per_part, overview_n)
        if len(text.encode()) <= COURSE_BUDGET:
            break
    return HubAnswer("strong", text, "aos_overview")


def course_not_found(code: str) -> HubAnswer:
    return HubAnswer("strong", f"没有在已收录的各年 Handbook 里找到学位 {code}。请检查代码是否写对，"
                     f"或者到 Monash Hub 按学位名称搜索：\n📘 {config.HUB_SITE}/courses", "course_not_found")


# -- finding a unit or degree by its name ------------------------------------------------------------

# What a question says *about* the unit or degree, as opposed to its name. Dropping these jieba
# tokens leaves the name: "编程范式有期末考试吗" -> 编程范式, "计算机科学学士要修多少学分" -> 计算机科学学士.
# Token-level, so a name that merely contains one of them (有机化学, 目的) stays whole.
_ASKING = set("""
有没有 有吗 是不是 是什么 是啥 什么 怎么样 怎么 如何 哪些 哪个 哪几个 多少 几个 几年 读几年 要读 要修 需要 可以 能不能
期末考试 期末 考试 考核 考不考 作业 占比 分数 先修课 先修 前置课 前置 预修 要求 条件 学分 开课 开不开 哪个 学期
学什么 讲什么 学 讲 内容 介绍 难不难 难吗 难 好过吗 好过 工作量 课程代码 代码 专业方向 方向 主修 辅修 校区 学位
马来西亚 马校 大马 澳洲 课程 这门课 那门课 这门 那门 一门 门 课 的 吗 呢 啊 呀 吧 了 有 是 在 不 要 修 开 读 几 个
请问 想问 问下 一下 我 你 这个 那个 哪 啥 还 都 么 能 会
workload exam exams final assessment assessments prerequisite prerequisites prereq prereqs credit credits points
what which is are the does do have has about unit units course courses degree how many much any
""".split())
_EDGE = {"of", "in", "for", "and", "&", "-", "·"}
# Asking-phrases jieba cuts across ("先修课" -> 先 / 修课), taken out before it sees them.
_GLUED = re.compile("先修课|先修|前置课|预修课|预修|期末考试|有没有|是什么|是不是|难不难|考不考|开不开|多少学分|几学分|专业方向")
_PUNCT = re.compile(r"[,，。.!！?？:：;；、“”\"'‘’()（）\[\]【】/|~～]+")
_CJK_CHAR = re.compile(r"[\u4e00-\u9fff]")

UNIT_CUES = ("课", "考试", "期末", "考核", "先修", "前置", "学分", "开课", "学什么", "难不难", "难吗", "工作量",
             "exam", "assessment", "prereq", "unit", "workload")
DEGREE_CUES = ("学士", "硕士", "博士", "学位", "bachelor", "master", "degree", "diploma", "文凭")


def name_phrase(question: str) -> str | None:
    """The longest run of the question that is not asking-words: the likely unit/degree name."""
    chunks: list[list[str]] = [[]]
    for tok in jieba.lcut(_GLUED.sub("|", question or "")):
        if not tok.strip():
            chunks[-1].append(" ")
        elif tok.strip().lower() in _ASKING or _PUNCT.fullmatch(tok.strip()):
            chunks.append([])
        else:
            chunks[-1].append(tok.strip())
    names = []
    for c in chunks:
        words = "".join(c).split()
        while words and words[0].lower() in _EDGE:
            words.pop(0)
        while words and words[-1].lower() in _EDGE:
            words.pop()
        name = " ".join(words)
        # jieba glues particles onto the name ("算法课有考试" -> 算法 / 课有); 算法课, 实习课: the name is before 课.
        while len(name) > 2 and name[-1] in "有的是吗呢了啊呀吧课":
            name = name[:-1]
        if len(name) >= (2 if _CJK_CHAR.search(name) else 4):
            names.append(name)
    return max(names, key=len) if names else None


def has_cue(question: str, cues: tuple[str, ...]) -> bool:
    low = question.lower()
    return any(c in low for c in cues)


def _norm(s: str | None) -> str:
    return re.sub(r"[\s（）()·\-]", "", (s or "").lower())


def pick(results: list[dict[str, Any]], phrase: str, title_key: str = "title") -> dict[str, Any] | None:
    """The one result the phrase clearly names: an exact title, or the only result and its title starts
    with the phrase. Not just "the only result": 计算机科学学士 alone finds 商学学士与计算机科学学士."""
    exact = [r for r in results if _norm(r.get(title_key)) == _norm(phrase)]
    if len(exact) == 1:
        return exact[0]
    if len(results) == 1 and _norm(results[0].get(title_key)).startswith(_norm(phrase)):
        return results[0]
    return None


def unit_candidates(results: list[dict[str, Any]], total: int, phrase: str) -> HubAnswer:
    lines = [f"按「{phrase}」找到这些课程：" if total <= 5 else f"按「{phrase}」找到 {total} 门课程，最相关的几门："]
    for r in results[:5]:
        lines.append(f"· {r['unit_code']} {r.get('title') or ''}")
    lines.append("回复课程代码加问题，比如「" + results[0]["unit_code"] + " 有期末考试吗」。")
    lines.append(f"📘 更多：{config.HUB_SITE}/units")
    return HubAnswer("medium", "\n".join(lines), "unit_candidates")


def course_candidates(results: list[dict[str, Any]], total: int, phrase: str) -> HubAnswer:
    lines = [f"按「{phrase}」找到这些学位：" if total <= 5 else f"按「{phrase}」找到 {total} 个学位，最相关的几个："]
    for r in results[:5]:
        where = "、".join(_campus_order(list(r.get("campuses") or [])))
        lines.append(f"· {r['course_code']} {r.get('title') or ''}" + (f"（{where}）" if where else ""))
    lines.append("回复学位代码（比如「" + results[0]["course_code"] + "」）看学分、专业方向和课程结构。")
    lines.append(f"📘 更多：{config.HUB_SITE}/courses")
    return HubAnswer("medium", "\n".join(lines), "course_candidates")


# -- talking to Monash Hub ---------------------------------------------------------------------------

class _Budget:
    """WeChat waits 5 s for a 公众号 reply, and one question can take several Hub calls; every call
    gets what is left of one overall budget instead of its own 2.5 s."""

    def __init__(self, seconds: float, per_call: float):
        self.end = time.monotonic() + seconds
        self.per_call = per_call

    def left(self) -> float:
        return min(self.per_call, self.end - time.monotonic())


# A call can time out only because the reply budget ran low (a slow unit search late in a 公众号 reply),
# so one timeout is not "the Hub is down". Several in a row with nothing answering in between is.
SLOW_ALERT_AFTER = 3
_timeouts_in_row = 0


async def _call(session: aiohttp.ClientSession, method: str, path: str, budget: _Budget | float, **kw: Any
                ) -> tuple[int, Any]:
    """(HTTP status, JSON body); (0, None) when the hub cannot be reached in time."""
    global _timeouts_in_row
    timeout = budget.left() if isinstance(budget, _Budget) else budget
    if timeout < 0.2:
        return 0, None
    try:
        async with session.request(method, f"{config.HUB_API}{path}", timeout=aiohttp.ClientTimeout(total=timeout),
                                   **kw) as resp:
            body = await resp.json() if resp.status == 200 else None
            _timeouts_in_row = 0
            return resp.status, body
    except Exception as exc:
        level = logging.WARNING
        if isinstance(exc, TimeoutError):
            _timeouts_in_row += 1
            if _timeouts_in_row < SLOW_ALERT_AFTER:
                level = logging.INFO
        # str() of a timeout is empty, which made the alert end in "failed:" with no reason.
        log.log(level, "hub %s %s failed after %.1fs: %s", method, path, timeout, str(exc) or type(exc).__name__)
        return 0, None


# -- official links -> their pages on Monash Hub --------------------------------------------------------

_URL = re.compile(r"https?://[^\s，。；）)」】]+")


def _url_key(url: str) -> str:
    """Two spellings of one official page match: no scheme, no www., no query or trailing slash."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    return (host + parts.path.rstrip("/")).lower()


class GuideIndex:
    """Official page URL -> the slug of its guide page on Monash Hub. With it, any official link the bot
    sends (a taught answer, the owner's reply, an FAQ's source) goes out with the Hub's Chinese page
    under it. /guides lists every indexed page (762 on 2026-10-04), read in the background so no
    answer waits for it, and again every REFRESH_S."""
    REFRESH_S = 6 * 3600
    RETRY_S = 300
    PAGE = 500

    def __init__(self) -> None:
        self.by_url: dict[str, str] = {}
        self.next_load = 0.0
        self._task: asyncio.Task[None] | None = None

    def refresh_soon(self, session: aiohttp.ClientSession | None) -> None:
        if session is None or time.monotonic() < self.next_load or (self._task and not self._task.done()):
            return
        self._task = asyncio.ensure_future(self._load(session))

    async def load_now(self, session: aiohttp.ClientSession) -> None:
        """For one-off commands like ask, which close the session before a background load could finish."""
        self.refresh_soon(session)
        if self._task:
            await self._task

    async def _load(self, session: aiohttp.ClientSession) -> None:
        by_url: dict[str, str] = {}
        offset = 0
        while True:
            status, body = await _call(session, "GET", "/guides", 20.0, params={"limit": self.PAGE, "offset": offset})
            results = (body or {}).get("results")
            if results is None:
                # Keep what we had and try again soon; a reply without the Hub page still has the search link.
                self.next_load = time.monotonic() + self.RETRY_S
                return
            for p in results:
                if p.get("url") and p.get("slug"):
                    by_url.setdefault(_url_key(p["url"]), p["slug"])
            offset += len(results)
            if not results or offset >= (body.get("total") or 0):
                break
        self.by_url = by_url
        self.next_load = time.monotonic() + self.REFRESH_S
        log.info("hub guides: %d official pages", len(by_url))

    def link(self, url: str) -> str | None:
        slug = self.by_url.get(_url_key(url))
        return f"{config.HUB_SITE}/guides/{slug}" if slug else None


guides = GuideIndex()


def with_guides(text: str, room: int | None = None) -> str:
    """Under every line with an official link, the same page on Monash Hub, unless the reply has it.
    room: the bytes the reply may grow to. A Hub line that would take it past them is left out: the
    answer is what WeChat must not cut, and the official link above already gives the page."""
    # a link to a part of the page (#first-time-login) already gives the page
    seen = {u.split("#")[0] for u in _URL.findall(text)}
    size = len(text.encode())
    out = []
    for line in text.split("\n"):
        out.append(line)
        for url in _URL.findall(line):
            link = None if url.startswith(config.HUB_SITE) else guides.link(url)
            if link and link.split("#")[0] not in seen:
                indent = line[: len(line) - len(line.lstrip())]
                extra = f"{indent}📘 Monash Hub 中文全文：{link}"
                if room is not None and size + len(extra.encode()) + 1 > room:
                    continue
                seen.add(link.split("#")[0])
                size += len(extra.encode()) + 1
                out.append(extra)
    return "\n".join(out)


def _down(status: int) -> bool:
    return status == 0 or status >= 500


async def ask_course(session: aiohttp.ClientSession, code: str, budget: _Budget | float = 2.5,
                     year: int | None = None) -> HubAnswer | HubError:
    """year: as for units (typed in the question or WXBOT_HUB_YEAR). The Hub answers an explicit year
    strictly, so a degree that year does not list is read from the Hub's default year, saying so."""
    params = {"locale": "zh", **({"year": year} if year else {})}
    status, course = await _call(session, "GET", f"/courses/{code}", budget, params=params)
    if status == 404 and year:
        status, course = await _call(session, "GET", f"/courses/{code}", budget, params={"locale": "zh"})
        if course and course.get("academic_year") != year:
            course["not_in_year"] = year
    if status == 404:
        return course_not_found(code)
    if not course:
        return HubError(f"/courses/{code} {status}")
    return format_course(course)


async def find_unit(session: aiohttp.ClientSession, question: str, budget: _Budget | float, year: int | None = None
                    ) -> tuple[dict[str, Any] | None, HubAnswer | None]:
    """(the unit the question names, or None; a candidate list when the name is ambiguous)."""
    phrase = name_phrase(question)
    if not phrase:
        return None, None
    params = {"q": phrase, "locale": "zh", "limit": 8, **({"year": year} if year else {})}
    status, found = await _call(session, "GET", "/units", budget, params=params)
    results = (found or {}).get("results") or []
    if not results:
        return None, None
    chosen = pick(results, phrase)
    if chosen:
        return chosen, None
    # Only a list of units whose titles carry the words: "考试时间表" and "选课" are not unit names,
    # and the Hub's full-text matches for them are noise under the official pages.
    if _norm(phrase) not in _norm(results[0].get("title")):
        return None, None
    return None, unit_candidates(results, found.get("total") or len(results), phrase)


async def find_course(session: aiohttp.ClientSession, question: str, budget: _Budget | float,
                      year: int | None = None) -> HubAnswer | None:
    phrase = name_phrase(question)
    if not phrase:
        return None
    status, found = await _call(session, "GET", "/courses", budget, params={"q": phrase, "locale": "zh", "limit": 8})
    results = (found or {}).get("results") or []
    chosen = pick(results, phrase) if results else None
    if not chosen and found and found.get("academic_year"):
        # The default year can drop a degree that is still being taught out (C2001 is not in 2027).
        status, older = await _call(session, "GET", "/courses", budget,
                                    params={"q": phrase, "locale": "zh", "limit": 8,
                                            "year": int(found["academic_year"]) - 1})
        chosen = pick((older or {}).get("results") or [], phrase)
    if chosen:
        answer = await ask_course(session, chosen["course_code"], budget, year)
        return answer if isinstance(answer, HubAnswer) else None
    if results:
        return course_candidates(results, found.get("total") or len(results), phrase)
    return None


async def ask(session: aiohttp.ClientSession, question: str, timeout: float = 2.5, budget_s: float = 3.4
              ) -> HubAnswer | HubError | None:
    """Monash Hub's answer, in Chinese, or HubError when the Hub could not be reached. On top of /ask:
    - a degree code (C2001) or a degree name ("计算机科学学士") gets the degree card from /courses;
    - an answer that is only a link ("FIT2102学什么") becomes the unit's summary, outcomes and assessment;
    - when the default Handbook year has dropped the unit (FIT2004 is gone from 2027), read the latest
      year that lists it, and say so;
    - a unit asked about by name ("编程范式有考试吗") is found by title and asked about by code."""
    budget = _Budget(budget_s, timeout)
    question, year = wanted_year(question)
    unit_like = bool(_UNIT_IN_TEXT.search(question))
    courses = [] if unit_like else course_codes(question)
    if courses:
        return await ask_course(session, courses[0], budget, year)
    for code in ([] if unit_like else aos_codes(question)[:1]):
        status, aos = await _call(session, "GET", f"/courses/aos/{code}", budget, params={"locale": "zh"})
        if aos:
            return format_aos(aos)
        if _down(status):
            return HubError(f"/courses/aos/{code} {status}")
        # 404: letters and two digits that are not an area of study ("WEEK10"); ask as usual.

    answer = await _ask(session, question, budget, year)
    if isinstance(answer, HubError) or unit_like:
        return answer
    if answer and answer.strength == "strong":
        return answer
    if answer and answer.answer_type == "official_faq":
        return answer       # a curated answer to a policy question; the words were not a name

    found: HubAnswer | None = None
    if has_cue(question, DEGREE_CUES):
        found = await find_course(session, question, budget, year)
    elif has_cue(question, UNIT_CUES):
        unit, found = await find_unit(session, question, budget, year)
        if unit:
            by_code = await _ask(session, f"{unit['unit_code']} {question}", budget, year)
            if isinstance(by_code, HubAnswer) and by_code.strength == "strong":
                by_code.text = f"（按课程名找到：{unit['unit_code']} · {unit.get('title') or ''}）\n" + by_code.text
                return by_code
    if found and found.strength == "strong":
        return found
    if found and answer:
        # A list of candidate units/degrees, after the official pages the words also matched.
        return HubAnswer("medium", answer.text + "\n\n" + found.text, f"{answer.answer_type}+{found.answer_type}")
    return found or answer


async def _ask(session: aiohttp.ClientSession, question: str, budget: _Budget, year: int | None = None
               ) -> HubAnswer | HubError | None:
    """year: the Handbook year asked for (typed in the question or pinned by WXBOT_HUB_YEAR); None is the
    Hub's default. The Hub answers an explicit year strictly, so the unit_not_found fallback below still
    finds the latest year that lists the unit and says which year was asked for."""
    payload = {"query": question[:500], **({"year": year} if year else {}),
               **({"campus": config.HUB_CAMPUS} if config.HUB_CAMPUS else {})}
    status, data = await _call(session, "POST", "/ask", budget, params={"locale": "zh"}, json=payload)
    if not data:
        return HubError(f"/ask {status}") if _down(status) else None
    code, missing, asked = data.get("unit_code"), None, year
    # One answer can need the unit page up to three times (year fallback, Chinese outcomes or workload,
    # teach-out notice); within one budget each year's page is read once.
    pages: dict[Any, dict[str, Any] | None] = {}

    async def unit_page(page_year: Any) -> dict[str, Any] | None:
        if page_year not in pages:
            params = {"locale": "zh", **({"year": page_year} if page_year else {})}
            pages[page_year] = (await _call(session, "GET", f"/units/{code}", budget, params=params))[1]
        return pages[page_year]

    if data.get("answer_type") == "unit_not_found" and code:
        status, unit = await _call(session, "GET", f"/units/{code}", budget, params={"locale": "zh"})
        if status == 404:
            return not_found_answer(code)
        if not unit:
            return HubError(f"/units/{code} {status}")
        missing, year = asked or unit.get("not_in_year") or (data.get("title_params") or {}).get("year"), unit.get("academic_year")
        pages[year] = unit          # without a year the Hub serves the latest year that lists the unit
        if missing == year:
            missing = None
        status, data = await _call(session, "POST", "/ask", budget, params={"locale": "zh"},
                                   json={**payload, "year": year})
        if not data:
            return HubError(f"/ask {status}")

    if data.get("answer_type") in ("handbook_overview", "handbook_outcomes") and code:
        # Outcomes come back in English from /ask; the unit page has the site's Chinese for them.
        unit = await unit_page(year)
        if unit:
            return format_overview(unit, missing_year=missing)

    if data.get("answer_type") == "handbook_workload" and code:
        # /ask leaves the workload paragraph in English; the unit detail has the site's Chinese for it.
        english = [b for b in data.get("blocks") or [] if b.get("type") == "text" and not _zh(b.get("text"))]
        answer_year = (data.get("title_params") or {}).get("year") or year
        if english:
            unit = await unit_page(answer_year)
            if unit and _zh(unit.get("workload_requirements")):
                english[0]["text"] = unit["workload_requirements"]

    notice = year_notice(code or "", missing, year)
    atype = data.get("answer_type") or ""
    if code and (atype.startswith("handbook_") or atype == "subjective"):
        # The faculty's teach-out notice ("No longer offered - replace with FIT3234") is on the unit
        # detail, not in /ask; a student asking about FIT2004's exam needs to see it too. The same
        # page lists the other Handbook years for the unit (issue #6).
        answer_year = (data.get("title_params") or {}).get("year") or year
        unit = await unit_page(answer_year)
        extra = teach_out_lines(_i18n.get(), unit)
        hint = years_hint(code, answer_year or (unit or {}).get("academic_year"), (unit or {}).get("available_years"))
        notice = "\n".join(x for x in [notice, *extra, hint] if x) or None
    return format_answer(data, notice=notice)


# -- key dates (/key-dates) ------------------------------------------------------------------------------
# Monash Hub reads these from the official date pages (census, final assessments, Allocate+, WES,
# re-enrolment, public holidays) on every refresh, so a date changed on monash.edu reaches the bot without
# a code change here. Only the wording is ours, the same as the Hub's own card (frontend/utils/keyDates.ts).

# A question about when something happens: one of these and one of DATE_TOPICS.
DATE_WHEN = ("什么时候", "啥时候", "几号", "几月", "哪天", "日期", "什么时间", "选课时间", "排课时间",
             "考试时间", "开学时间", "放假时间", "缴费时间", "交费时间", "毕业时间",
             "截止", "开始", "开放", "关闭", "结束", "deadline", "when", "date", "还有多久", "还有几天")
# "接下来有哪些假期" / "最近有什么假": a list of holidays. Only with a holiday word: "哪些课要考试" asks which
# units and "下个学期选课" asks how, not when.
HOLIDAY_LIST = ("哪些", "什么", "几个", "多少", "哪几天", "接下来", "下一个", "下个", "最近", "近期",
                "upcoming", "next")
# "选课时间冲突" is about a clash, not a date.
DATE_NOT = ("冲突", "撞课", "撞了", "clash")
# Topic words -> the kinds of key date they ask about. "重要日期" and "校历" ask about all of them.
DATE_TOPICS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("allocate", "排课", "调课", "课表", "选时间", "抢课"),
     ("allocate_pref_open", "allocate_pref_close", "allocate_adjust_open", "allocate_adjust_close")),
    (("wes", "续注册", "注册课", "re-enrol", "reenrol"), ("wes_open", "reenrol", "reenrol_late")),
    (("选课",), ("wes_open", "reenrol", "reenrol_late", "allocate_pref_open", "allocate_pref_close")),
    (("加课", "补选", "add unit"), ("add_unit",)),
    (("census",), ("census",)),
    (("退课",), ("census", "withdraw", "teaching_end")),
    (("语言班", "monash english"),
     ("me_apply_close", "me_visa_close", "me_start")),
    (("开学", "开课", "迎新", "新生报到", "orientation", "o-week", "o week", "oweek"),
     ("orientation", "teaching_start")),
    (("考完什么时候放假", "考完多久放假", "期末假", "学期结束", "学期什么时候结束",
      "考完", "考试结束"), ("exams",)),
    (("期中假", "期中休", "mid-semester", "mid semester", "mid break", "mid sem",
      "sem break", "semester break"),
     ("mid_break",)),
    (("补考", "延考", "延期考", "重考", "deferred", "supplementary"),
     ("deferred_timetable", "deferred_exams", "deferred_results", "rescheduled_exams")),
    (("考表", "考试时间表", "exam timetable"),
     ("exam_timetable", "deferred_timetable")),
    (("复习周", "swot"), ("swot_vac",)),
    (("考试",), ("exam_timetable", "swot_vac", "exams")),
    (("出成绩", "公布成绩", "成绩公布", "成绩什么时候", "出分"), ("results",)),
    (("学费", "缴费", "交学费", "交费", "fees due", "fee payment"),
     ("fees_due",)),
    (("转澳", "转澳洲", "跨校区转", "转校区", "internal transfer"),
     ("transfer_open", "transfer_close")),
    (("毕业典礼", "毕业申请", "毕业季", "graduation"),
     ("graduation_apply_open", "graduation_apply_close", "graduation_ceremony")),
    # The calendar has no 寒假 or 暑假; the break is what lies between these two (SCHOOL_BREAK_NOTE).
    (("寒假", "暑假"), ("exams", "teaching_start")),
    (("放假", "假期", "公共假", "公假", "节假日", "假日", "休息日", "什么假", "哪些假", "几个假",
      "public holiday", "holiday"), ("holiday",)),
)
DATE_ALL = ("重要日期", "重要的日期", "重要日子", "重要的日子", "校历", "学校日历", "key dates", "academic calendar")
SCHOOL_BREAK = ("寒假", "暑假")
SCHOOL_BREAK_NOTE = "校历没有单独写寒假和暑假，看上一学期考完和下一学期开学的日期"
EXAM_NOTE = "你自己哪天考，看 Monash Study app 里的 Assessment"
# "最近有什么截止日期" names no topic.
DEADLINES = ("census", "add_unit", "fees_due", "withdraw", "allocate_pref_close", "allocate_adjust_close",
             "transfer_close", "graduation_apply_close", "reenrol", "reenrol_late")
# "假期有什么活动" / "圣诞节图书馆关门吗" mention a holiday but ask about something the calendar does not have.
HOLIDAY_NOT = ("打工", "兼职", "实习", "工作", "宿舍", "住宿", "活动", "玩", "旅游", "图书馆", "作业", "调课", "补课", "请假",
               "病假", "事假", "签证", "机票", "回国")

# A message made only of a topic and words like these asks for the date itself: 假期, 开学时间, 1月有什么假期.
# 怎么, 能, 在哪 or any other noun is left over, and the question goes the usual way.
_SCOPE_WORDS = (r"20\d\d\s*年?|2\d\s*年|今年|明年|后年|(?:1[0-2]|[1-9]|十[一二]|[一二三四五六七八九十])月(?:份)?"
                r"(?:\d{1,2}[日号])?|[这本下]个?(?:月|学期)|(?:这|本|下)?个?(?:周|星期|礼拜)[一二三四五六日天]?|"
                r"今天|明天|后天|s[12]|第[一二12]学期|semester\s*(?:one|two|1|2)|"
                r"oct(?:ober)?\s*intake|(?:入学|intake)")
_FILLERS = (r"请问|想问|问下|问一下|一下|帮我|查|看看|马莫|莫纳什|monash|malaysia|马来西亚|马来|澳洲|澳大利亚|澳莫|"
            r"australia|clayton|caulfield|校区|学校|我们|咱们|大学|什么时候|啥时候|什么时间|什么|啥|哪些|哪几天|哪天|"
            r"几号|几月|几个|几天|多少天|多少|多久|多长|时间表|时间|日期|安排|日历|接下来|下一个|下一次|下次|下个|"
            r"最近|近期|还有|具体|大概|到底|开始|截止|结束|开放|关闭|公布|发布|出来|deadline|when|what|"
            r"date|dates|next|upcoming|is|are|the|期末|期中|final|交|放|出|开|到|有|要|会|是|的|了|吗|嘛|呢|啊|呀|吧|表")
# Words short enough to mean "when is it" on their own. 退课, 补考, 选课, 考试 or 毕业典礼 alone ask how it works.
BARE_TOPICS = ("放假", "假期", "公共假", "公假", "节假日", "假日", "休息日", "holiday", "寒假", "暑假",
               "期中假", "期中休", "mid-semester", "mid semester", "mid break", "mid sem", "sem break",
               "semester break", "开学", "迎新", "orientation", "o-week", "o week", "oweek", "复习周", "swot",
               "考试周", "census", "出成绩", "出分", "考表")
AUSTRALIA_WORDS = ("澳洲", "澳大利亚", "澳莫", "australia", "clayton", "caulfield")

# Holidays by name. The first two columns are the Hub's closed list (frontend/utils/keyDates.ts, HOLIDAYS_ZH),
# in its order, since the first hit wins there too: the part of the official English name to look for, and the
# Chinese the Hub shows. A name not in the list stays in English. The last column is how students name the
# holiday in a question. "国庆" is left out on purpose: in October it means China's National Day, which is a
# normal teaching day here.
HOLIDAYS_ZH: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("silver jubilee", "雪兰莪苏丹登基银禧", ("登基银禧", "silver jubilee")),
    ("birthday of the sultan", "雪兰莪苏丹诞辰", ("苏丹诞辰", "苏丹生日", "sultan")),
    ("deepavali", "屠妖节 Deepavali", ("屠妖节", "排灯节", "deepavali", "diwali")),
    ("christmas", "圣诞节", ("圣诞", "christmas", "xmas")),
    ("boxing day", "节礼日", ("节礼日", "boxing day")),
    ("new year's day", "元旦", ("元旦", "new year's day", "new year day")),
    ("chinese new year", "农历新年", ("农历新年", "春节", "过年", "华人新年", "chinese new year", "cny")),
    ("thaipusam", "大宝森节", ("大宝森", "thaipusam")),
    ("nuzul", "古兰经降示日", ("古兰经降示", "nuzul")),
    ("aidilfitri", "开斋节", ("开斋节", "aidilfitri", "hari raya puasa")),
    ("hari raya haji", "哈芝节", ("哈芝节", "宰牲节", "hari raya haji", "aidiladha")),
    ("labour day", "劳动节", ("劳动节", "五一", "labour day")),
    ("wesak", "卫塞节", ("卫塞", "wesak")),
    ("king's birthday", "最高元首诞辰", ("元首诞辰", "元首生日", "king's birthday")),
    ("awal muharram", "回历新年", ("回历新年", "伊斯兰新年", "awal muharram")),
    ("prophet muhammad", "先知穆罕默德诞辰", ("先知", "maulidur")),
    ("national day", "国庆日", ("独立日", "merdeka", "national day")),
    ("malaysia day", "马来西亚日", ("马来西亚日", "malaysia day")),
    ("good friday", "耶稣受难日", ("耶稣受难", "good friday")),
    ("easter", "复活节", ("复活节", "easter")),
    ("anzac", "Anzac Day", ("anzac",)),
    ("grand final", "AFL 总决赛前一天", ("grand final", "总决赛")),
)
# "圣诞节放假吗" / "圣诞节上课吗" has no when-word but asks whether that day is off. Only together with a
# holiday's name, so "圣诞节去哪玩" is left alone.
HOLIDAY_OFF = ("假", "休息", "关门", "开门", "上课", "有课", "上学", "几天", "多久", "多长", "closed", "day off")

KEY_DATE_ZH = {
    "orientation": "迎新周 / 新生报到",
    "teaching_start": "新学期开学",
    "mid_break": "期中假期（Mid-semester break）",
    "census": "Census date（学籍统计日）",
    "add_unit": "最后加课截止日",
    "fees_due": "学费缴纳截止日",
    "withdraw": "退课记 Withdrawn 的最后一天，之后记 Withdrawn Fail",
    "teaching_end": "教学结束，最后退课日",
    "exam_timetable": "期末考表发布",
    "swot_vac": "复习周 Swot vac",
    "exams": "期末考核",
    "results": "公布成绩",
    "deferred_timetable": "补考与延期考考表发布",
    "deferred_exams": "补考与延期考试周",
    "deferred_results": "补考与延期考公布成绩",
    "rescheduled_exams": "二次延期考试周",
    "transfer_open": "转澳洲校区申请开放",
    "transfer_close": "转澳洲校区申请截止",
    "graduation_apply_open": "毕业申请开放",
    "graduation_apply_close": "毕业申请截止",
    "graduation_ceremony": "毕业典礼",
    "me_apply_close": "语言班（ME）国际生申请截止",
    "me_visa_close": "语言班（ME）学生签证申请截止",
    "me_start": "语言班（ME）迎新与开学",
    "holiday": "学校休息",
    "allocate_pref_open": "Allocate+ 开始填上课时间偏好",
    "allocate_pref_close": "Allocate+ 填时间偏好截止",
    "allocate_adjust_open": "Allocate+ 开放调整课表",
    "allocate_adjust_close": "Allocate+ 调整课表截止",
    "wes_open": "WES 开放选课（新生首次选课）",
    "reenrol": "WES 续注册（选下一学年的课）",
    "reenrol_late": "WES 逾期续注册（要交逾期费）",
}
PERIOD_ZH = {
    "S1-01": "第一学期",
    "S2-01": "第二学期",
    "OCT-MY-01": "十月入学",
    "ME": "Monash English 语言班",
}
ITEM_NAME_ZH = {
    "April": "4月毕业季",
    "November": "11月毕业季",
    "May": "5月毕业季",
    "Sep/Oct": "9至10月毕业季",
    "20-week Feb": "20周·2月班",
    "20-week Aug": "20周·8月班",
    "10-week May": "10周·5月班",
    "10-week Oct": "10周·10月班",
}
KEY_DATES_SHOWN = 6


def holidays_named(question: str) -> tuple[str, ...]:
    """The holidays the question names, as the English the official name contains ("christmas")."""
    low = (question or "").lower()
    return tuple(en for en, _, words in HOLIDAYS_ZH if any(w in low for w in words))


def _date_only_pattern() -> re.Pattern[str]:
    topics = [w for words, _ in DATE_TOPICS for w in words] + list(DATE_ALL)
    topics += [w for _, _, words in HOLIDAYS_ZH for w in words]
    # What the topic words leave behind: 考试周, 期中假期, public holidays, swot vac.
    topics += ["考试周", "期中假期", "公共假期", "holidays", "public", "swotvac", "swot vac", "mid-semester break",
               "mid semester break", "mid sem break", "orientation week", "迎新周", "allocate+", "学期", "几天假", "截止日期", "day", "节"]
    words = "|".join(sorted(map(re.escape, topics), key=len, reverse=True))
    return re.compile(rf"(?:{_SCOPE_WORDS}|{words}|{_FILLERS}|[^\w])+", re.I)


_DATE_ONLY = _date_only_pattern()


def only_asks_date(question: str) -> bool:
    """True when nothing is left of the question but a topic, a time and small words ("假期", "退课截止").
    "census date是什么" asks what it means."""
    return bool(_DATE_ONLY.fullmatch(question or "")) and not re.search(r"是(?:什么|啥)(?!时|日)", question)


def date_kinds(question: str) -> tuple[str, ...] | None:
    """The kinds of key date the question asks about; None when it is not asking when something is."""
    low = (question or "").lower()
    if any(w in low for w in DATE_ALL):
        return tuple(KEY_DATE_ZH)
    named = holidays_named(question)
    only = only_asks_date(question)
    kinds: list[str] = []
    for words, topic in DATE_TOPICS:
        if any(w in low for w in words):
            kinds += [k for k in topic if k not in kinds]
    # "语言班什么时候开学" asks for Monash English dates, not undergraduate semester orientation/start.
    if "me_start" in kinds and not any(w in low for w in ("本科", "硕士", "正课", "第一学期", "第二学期")):
        kinds = [k for k in kinds if k not in ("orientation", "teaching_start")]
    if "deferred_exams" in kinds:
        # "补考成绩什么时候出": the ordinary exam dates would push the deferred ones off the list.
        kinds = [k for k in kinds if k not in ("exam_timetable", "swot_vac", "exams", "results")]
    when = any(w in low for w in DATE_WHEN if w != "date") or "date" in low.replace("census date", "")
    if only and not kinds and not named:
        if "截止日期" in low or "deadline" in low:
            return DEADLINES
        if (when or any(w in low for w in ("时间", "安排"))) and ("学期" in low or date_scope(question)[0]):
            return ("teaching_start", "teaching_end", "exams")
    asks = (when or (named and any(w in low for w in HOLIDAY_OFF))
            or ("holiday" in kinds and any(w in low for w in HOLIDAY_LIST))
            or (only and (named or any(w in low for w in (*BARE_TOPICS, "时间", "安排")))))
    if not asks or any(w in low for w in DATE_NOT):
        return None
    if ("holiday" in kinds or named) and any(w in low for w in HOLIDAY_NOT):
        return None
    if "holiday" in kinds and not named:
        if any(w in low for w in ("公共假", "公假", "public holiday", "节假日")):
            pass
        elif any(k in kinds for k in ("mid_break", "exams")):
            kinds.remove("holiday")
        elif any(w in low for w in ("这学期", "本学期")) and not any(w in low for w in ("哪些", "哪几天")):
            # The break or the end of the semester, not the public holidays in it.
            kinds = ["mid_break", "exams"]
        else:
            # 假期 is the mid-semester break as much as a public holiday, and the Hub's page lists both.
            kinds.insert(0, "mid_break")
    if named and "holiday" not in kinds:
        kinds.append("holiday")
    return tuple(kinds) or None


# Not \b: Python counts Chinese characters as word characters, so \b finds no boundary in "27S2什么时候".
_END = r"(?![0-9a-z])"
_DATE_PERIODS = (
    (re.compile(rf"(?<![a-z])s1(?:-01)?{_END}|第一学期|第1学期|semester\s*(?:one|1){_END}", re.I), "S1-01"),
    (re.compile(rf"(?<![a-z])s2(?:-01)?{_END}|第二学期|第2学期|semester\s*(?:two|2){_END}", re.I), "S2-01"),
    (re.compile(r"oct(?:-my-01|(?:ober)?\s*intake)|(?:十|10)月(?:份)?(?:入学|intake)", re.I), "OCT-MY-01"),
)
_DATE_YEAR = re.compile(rf"(?<![0-9])(?:20([0-9]{{2}})(?![0-9])|(2[0-9])(?=\s*(?:年|s[12]{_END})))", re.I)


def date_scope(question: str) -> tuple[str | None, int | None]:
    period = next((code for pattern, code in _DATE_PERIODS if pattern.search(question)), None)
    match = _DATE_YEAR.search(question)
    return period, (2000 + int(match[1] or match[2])) if match else None


_MONTH_ZH = {z: n for n, z in enumerate("一 二 三 四 五 六 七 八 九 十 十一 十二".split(), 1)}
_MONTH = re.compile(r"(?<![\d个十])(1[0-2]|[1-9]|十[一二]|[一二三四五六七八九十])月(?:份)?(?:(\d{1,2})[日号])?"
                    r"(?!\s*(?:入学|开学|intake|班))")
_WEEKDAY = re.compile(r"(这个?|本|下个?)?(?:周|星期|礼拜)([一二三四五六日天])?")


def date_window(question: str, today: datetime.date) -> tuple[datetime.date, datetime.date, str] | None:
    """The days a holiday question names (明天, 下周一, 下个月, 1月, 2月6日) as first day, last day, wording."""
    day = datetime.timedelta(days=1)
    for word, n in (("今天", 0), ("明天", 1), ("后天", 2)):
        if word in question:
            d = today + n * day
            return d, d, f"{word}（{d.month}月{d.day}日）"
    m = _MONTH.search(question)
    if m or re.search(r"[这本下]个?月", question):
        year = date_scope(question)[1] or (today.year + 1 if "明年" in question else None)
        if m:
            month = _MONTH_ZH.get(m[1]) or int(m[1])
            if year is None:
                year = today.year + (month < today.month)
        else:
            step = 1 if re.search(r"下个?月", question) else 0
            year, month = today.year + (today.month + step > 12), (today.month + step - 1) % 12 + 1
        first = datetime.date(year, month, 1)
        last = (first + 31 * day).replace(day=1) - day
        if m and m[2]:
            if not 1 <= int(m[2]) <= last.day:
                return None
            first = last = first.replace(day=int(m[2]))
            return first, last, _md(first.isoformat(), today.year)
        return first, last, f"{year}年{month}月"
    m = _WEEKDAY.search(question)
    if m and (m[1] or m[2]):
        monday = today - today.weekday() * day + (7 * day if (m[1] or "").startswith("下") else 0 * day)
        if not m[2]:
            return monday, monday + 6 * day, f"{m[1]}周（{monday.month}月{monday.day}日起）"
        d = monday + "一二三四五六日".index(m[2].replace("天", "日")) * day
        if not m[1] and d < today:
            d += 7 * day
        return d, d, f"{m[1] or ''}周{m[2]}（{d.month}月{d.day}日）"
    return None


def _academic_year(item: dict[str, Any]) -> int:
    year, month, _ = (int(part) for part in item["date"].split("-"))
    return year - 1 if item.get("period") == "OCT-MY-01" and month <= 6 else year


def holiday_label(name: str) -> str:
    """The Chinese the Hub's /dates page shows for a holiday, with the official English after it."""
    low = name.lower()
    zh = next((zh for en, zh, _ in HOLIDAYS_ZH if en in low), None)
    if not zh or low in zh.lower():
        return zh or name
    return f"{zh} {name}"


def _md(iso: str, this_year: int) -> str:
    y, m, d = (int(x) for x in iso.split("-"))
    return f"{y}年{m}月{d}日" if y != this_year else f"{m}月{d}日"


def format_key_dates(data: dict[str, Any], kinds: tuple[str, ...], holidays: tuple[str, ...] = (),
                     *, period: str | None = None, year: int | None = None,
                     window: tuple[datetime.date, datetime.date, str] | None = None,
                     countdown: bool = False, note: str = "") -> HubAnswer | None:
    """holidays: when the question names some, only those holidays are listed, not the next six of any name.
    window: only what falls on these days. When nothing does, the reply says so and lists what comes next,
    but only while the calendar reaches past those days. countdown: say how many days away each one is."""
    items = [i for i in data.get("items") or [] if i.get("kind") in kinds and i.get("kind") in KEY_DATE_ZH]
    if period:
        items = [i for i in items if i.get("period") == period]
    if year is not None:
        items = [i for i in items if _academic_year(i) == year]
    if holidays:
        items = [i for i in items if i["kind"] != "holiday"
                 or any(h in (i.get("name") or "").lower() for h in holidays)]
    header = None
    if window and items:
        first, last, label = window
        inside = [i for i in items if i["date"] <= last.isoformat() and (i.get("end") or i["date"]) >= first.isoformat()]
        if inside:
            items = inside
            header = f"{label}的日期："
        elif any(i["kind"] == "holiday" and i["date"] > last.isoformat() for i in items):
            header = f"校历上没有写{label}放假，接下来的日期："
        else:
            return None
    if not items:
        return None
    campus = "澳洲" if data.get("campus") == "australia" else "马来西亚"
    today = data.get("today") or items[0]["date"]
    this_year = int(today[:4])
    scope = (f" {year} 年" if year else "") + PERIOD_ZH.get(period or "", "")
    lines = [f"{campus}校区{header}" if header else f"{campus}校区{scope or '接下来'}的日期："]
    if note:
        lines.append(note)
    for i in items[:KEY_DATES_SHOWN]:
        when = _md(i["date"], this_year)
        if i.get("end"):
            when += "–" + _md(i["end"], this_year)
        if i.get("time"):
            when += " " + i["time"]
        if i["kind"] == "holiday" and i.get("name"):
            # "放假吗" is the question, so the line says the university is closed, as the Hub's page does.
            what = f"{holiday_label(i['name'])}，{KEY_DATE_ZH['holiday']}"
        else:
            what = KEY_DATE_ZH[i["kind"]]
        term = PERIOD_ZH.get(i.get("period") or "", i.get("period") or "")
        extra = ""
        if i["kind"] != "holiday" and i.get("name"):
            extra = ITEM_NAME_ZH.get(i["name"], i["name"])
        meta = " · ".join(p for p in (term, extra) if p)
        days = (datetime.date.fromisoformat(i["date"]) - datetime.date.fromisoformat(today)).days
        if days <= 0:
            state = "（进行中）" if i.get("end") else "（今天）"
        else:
            state = f"（还有 {days} 天）" if countdown else ""
        lines.append(f"· {when} {what}" + (f"（{meta}）" if meta else "") + state)
    if "exams" in kinds and any(i["kind"] == "exams" for i in items[:KEY_DATES_SHOWN]) and campus == "马来西亚":
        lines.append(EXAM_NOTE)
    if (year or period or window) and len(items) > KEY_DATES_SHOWN:
        # A year or a semester was asked for, so a cut list must not read as the whole of it.
        lines.append(f"还有 {len(items) - KEY_DATES_SHOWN} 个日期，在下面的全部日期里")
    used = {i["source"] for i in items[:KEY_DATES_SHOWN]}
    sources = [s for slug, s in (data.get("sources") or {}).items() if slug in used and s.get("url")]
    if sources:
        lines.append("官网原文：")
        lines += [f"🔗 {s['url']}" for s in sources]
    lines.append(f"📅 全部日期：{config.HUB_SITE}/dates")
    lines.append("日期由 Monash Hub 从官网读取，以官网为准。")
    return HubAnswer("strong", "\n".join(lines), "key_dates")


async def key_dates(session: aiohttp.ClientSession, question: str, budget_s: float = 2.0
                    ) -> HubAnswer | HubError | None:
    """The upcoming official dates the question asks about, or None when it is not a when-question or the
    Hub has none of that kind. The campus is Australia only when the question names it."""
    kinds = date_kinds(question)
    if not kinds or _UNIT_IN_TEXT.search(question or ""):
        return None
    low = question.lower()
    campus = "australia" if any(w in low for w in AUSTRALIA_WORDS) else (config.HUB_CAMPUS or "malaysia")
    holidays = holidays_named(question)
    # A named holiday or a far-off graduation/ME/deferred milestone can sit past the first 100 dates.
    status, data = await _call(session, "GET", "/key-dates", budget_s,
                               params={"campus": campus, "limit": 180 if holidays else 120, "locale": "zh"})
    if not data:
        return HubError(f"/key-dates {status}") if _down(status) else None
    period, year = date_scope(question)
    today = datetime.date.fromisoformat(data.get("today") or datetime.date.today().isoformat())
    if year is None:
        year = next((today.year + n for w, n in (("今年", 0), ("明年", 1), ("后年", 2)) if w in low), None)
    # 2月开学 names an intake, not a month to search, so only holidays and the whole calendar take a window.
    window = date_window(low, today) if "holiday" in kinds and not holidays else None
    # Public holidays carry no teaching period. Without a date window the bot
    # cannot confidently attach them to a semester.
    return format_key_dates(data, kinds, holidays, period=period, year=None if window else year, window=window,
                            countdown=any(w in low for w in ("还有多久", "还有几天", "多少天", "还有多少")),
                            note=SCHOOL_BREAK_NOTE if any(w in low for w in SCHOOL_BREAK) else "")
