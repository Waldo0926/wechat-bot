from wxbot.hub import format_answer
from wxbot.hub_i18n import HubI18n

INDEX_TS = """
const en: Messages = {
  'answer.col.number': '#',
  'answer.col.assessment': 'Assessment',
  'answer.assessment.title': '{code} · Assessment ({year} Handbook)',
  'answer.only.english': 'English only {x}',
}
const zh: Messages = {
  // a comment with a 'quote'
  'answer.col.number': '#',
  'answer.col.assessment': '考核项目',
  'answer.col.type': '类型',
  'answer.col.weight': '占比',
  'answer.col.hurdle': '必过要求',
  'answer.col.activity': '教学活动',
  'answer.col.duration': '时长',
  'answer.assessment.title': '{code} · 考核（{year} Handbook）',
  'answer.assessment.noExam':
    '{year} Handbook 的考核项目里没有列出期末考试。' +
    '这不等于保证一定没有考试。',
  'answer.assessment.caption': '共 {count} 项，合计 {total}%',
  'answer.workload.requirements': '工作量要求',
  'answer.workload.title': '{code} · 工作量（{year} Handbook）',
  'answer.caveat.moodle': '请以 Moodle 为准。',
  'translation.label.mixed': '机器翻译，部分已人工校对。',
  'it\\'s': 'escaped',
}
"""
TERMS_TS = """
const zhAssessmentType: Dictionary = {
  'Portfolio': '作品集',
  'Project': '项目作业',
  'Quiz / Test': '小测 / 测验'
}
const zhHurdle: Dictionary = {
  // A hurdle is a component you must pass
  'Competency': '能力达标'
}
const zhConnector: Dictionary = { AND: '且', OR: '或' }
const zhRequisiteType: Dictionary = { 'prerequisite': '先修要求' }
const zhMode: Dictionary = { 'ON-CAMPUS': '校内授课' }
const zhPeriod: Dictionary = { 'First semester': '第一学期', 'Second semester': '第二学期' }
const zhActivityType: Dictionary = { 'Workshops': '工作坊' }
"""
I18N = HubI18n.parse(INDEX_TS, TERMS_TS)


def test_parse_and_translate():
    assert I18N.t("answer.assessment.noExam", {"year": 2026}) == \
        "2026 Handbook 的考核项目里没有列出期末考试。这不等于保证一定没有考试。"
    assert I18N.t("it's") == "escaped"
    assert I18N.t("answer.only.english", {"x": 1}) == "English only 1"     # falls back to English
    assert I18N.t("answer.missing") is None
    assert I18N.term("connector", "OR") == "或"
    assert I18N.term("mode", "Teaching activities are on-campus (ON-CAMPUS)") == "校内授课（ON-CAMPUS）"
    assert I18N.term("period", "Second semester to First semester") == "第二学期 至 第一学期"
    assert I18N.term("period", "Term 9") == "Term 9"                        # unknown stays English
    assert I18N.assessment_name("2 - Portfolio") == "第 2 项 · 作品集"
    assert I18N.assessment_name("Weekly Quiz") == "Weekly Quiz"


ASSESSMENT = {
    "answer_type": "handbook_assessment", "unit_code": "FIT2004",
    "title": "FIT2004 · Assessment (2026 Handbook)", "title_key": "answer.assessment.title",
    "title_params": {"code": "FIT2004", "year": 2026},
    "blocks": [
        {"type": "verdict", "key": "answer.assessment.noExam", "params": {"year": 2026}, "text": "English verdict"},
        {"type": "table", "columns": ["#", "Assessment", "Type", "Weight", "Hurdle"],
         "column_keys": ["answer.col.number", "answer.col.assessment", "answer.col.type", "answer.col.weight",
                         "answer.col.hurdle"],
         "keys": ["number", "name", "type", "weight", "hurdle"],
         "terms": {"name": "assessmentName", "type": "assessmentType", "hurdle": "hurdle"},
         "rows": [{"number": 1, "name": "Learning Project Portfolio", "type": "Portfolio", "weight": "100%",
                   "hurdle": None},
                  {"number": 2, "name": "In class tests", "type": "Quiz / Test", "weight": "0%",
                   "hurdle": "Competency"}],
         "caption": "2 items", "caption_key": "answer.assessment.caption",
         "caption_params": {"count": 2, "total": 100}},
        {"type": "text", "title": "Workload requirements", "title_key": "answer.workload.requirements",
         "text": "Minimum total expected workload is 144 hours."},
        {"type": "table", "columns": ["Activity", "Duration"],
         "column_keys": ["answer.col.activity", "answer.col.duration"], "keys": ["activity_type", "name"],
         "terms": {"activity_type": "activityType"}, "rows": [{"activity_type": "Workshops", "name": "24 hours"}]},
    ],
    "caveat": "Teaching-period detail can still change", "caveat_key": "answer.caveat.moodle",
    "sources": [{"kind": "handbook", "url": "https://handbook.monash.edu/2026/units/FIT2004"}],
}


def test_handbook_answer_in_chinese():
    text = format_answer(ASSESSMENT, I18N).text
    assert text.startswith("FIT2004 · 考核（2026 Handbook）")
    assert "没有列出期末考试" in text and "English verdict" not in text
    assert "（考核项目｜类型｜占比｜必过要求）" in text
    assert "· In class tests｜小测 / 测验｜0%｜能力达标" in text
    assert "共 2 项，合计 100%" in text
    assert "144 hours" not in text and "【工作量要求】英文原文见" in text
    assert "· 工作坊｜24 小时" in text
    assert "⚠️ 请以 Moodle 为准。" in text
    assert "🔗 Handbook 官网：https://handbook.monash.edu/2026/units/FIT2004" in text


def test_translated_faq_says_so_and_flags_australia():
    faq = {"answer_type": "official_faq", "title": "怎么申请特殊考虑？",
           "blocks": [{"type": "text", "title": None, "text": "中文正文"}],
           "translation": {"machine": True, "reviewed": True, "stale": False},
           "applies_to": "australia",
           "sources": [{"kind": "official", "url": "https://www.monash.edu/x"}]}
    text = format_answer(faq, I18N).text
    assert "中文正文" in text and "机器翻译，部分已人工校对" in text
    assert "澳大利亚校区" in text and "🔗 官网原文：https://www.monash.edu/x" in text


def test_without_i18n_files_everything_stays_english():
    text = format_answer(ASSESSMENT, HubI18n.empty()).text
    assert text.startswith("FIT2004 · Assessment (2026 Handbook)") and "English verdict" in text


# ---- the unit summary, and falling back to an earlier Handbook year ---------------------------------
import asyncio

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from wxbot import config, hub

UNIT_2102 = {
    "unit_code": "FIT2102", "title": "编程范式", "academic_year": 2027, "credit_points": 6, "level": "第 2 级",
    "faculty": "信息技术学院", "has_exam": False,
    "overview": "本课程通过比较命令式、面向对象、函数式和声明式编程风格，介绍了思考程序的主要方式。" + "它侧重于基本理念。" * 30,
    "learning_outcomes": [{"number": n, "description": f"学习目标{n}：" + "能够设计并评估程序" * 8} for n in range(1, 5)],
    "assessments": [
        {"number": 1, "name": "Assignment 1 Functional Reactive Programming ", "type": "Project", "weight": "30",
         "hurdle": None},
        {"number": 2, "name": "Applied quizzes", "type": "Quiz / Test", "weight": "20", "hurdle": "Competency"}],
    "offerings": [{"campus": "Clayton 校区", "teaching_period": "第二学期"},
                  {"campus": "马来西亚校区", "teaching_period": "第二学期"}],
    "requisites": [{"requisite_type": "prerequisite", "connector": "OR", "description": None,
                    "items": [{"code": "FIT1008"}, {"code": "FIT1054"}]}],
    "translation": {"machine": True, "reviewed": True, "stale": False},
    "source_url": "https://handbook.monash.edu/2027/units/FIT2102", "workload_requirements": "每学期 144 小时。",
}


def test_overview_has_summary_outcomes_assessment_then_links():
    text = hub.format_overview(UNIT_2102, I18N).text
    order = ["FIT2102 · 编程范式（2027 Handbook）", "6 学分｜第 2 级｜信息技术学院", "📖 课程简介：", "🎯 学习目标：",
             "📝 考核方式（Handbook 未列期末考试）：", "📍 开课：马来西亚校区（第二学期）；Clayton 校区",
             "先修要求：FIT1008 或 FIT1054", "ℹ️ 中文为机器翻译", "🔗 Handbook 官网：", "📘 Monash Hub："]
    positions = [text.index(x) for x in order]
    assert positions == sorted(positions)
    assert "· Assignment 1 Functional Reactive Pro…｜项目作业｜30%" in text
    assert "· Applied quizzes｜小测 / 测验｜20%（能力达标）" in text
    assert len(text.encode()) <= hub.OVERVIEW_BUDGET


def test_overview_never_pastes_english_prose():
    unit = {**UNIT_2102, "overview": "English only.", "translation": None,
            "learning_outcomes": [{"number": 1, "description": "English outcome"}]}
    text = hub.format_overview(unit, I18N).text
    assert "English only" not in text and "English outcome" not in text
    assert "暂无中文" in text and "📝 考核方式" in text and "🔗 Handbook 官网" in text


def test_overview_from_an_earlier_year_says_so():
    text = hub.format_overview({**UNIT_2102, "academic_year": 2026,
                                "source_url": "https://handbook.monash.edu/2026/units/FIT2102"}, I18N,
                               missing_year=2027).text
    assert "不在 2027 年 Handbook 中" in text and "2026 年 Handbook 的内容" in text
    assert "/units/FIT2102?year=2026" in text


def _fake_hub(unit_years: dict[str, list[int]]):
    """A stand-in for Monash Hub: /ask knows only the default year (2027) unless told one; units
    are listed in the given years."""
    async def ask(request):
        body = await request.json()
        year = body.get("year") or 2027
        code = "FIT2004" if "FIT2004" in body["query"] else "FIT2102" if "FIT2102" in body["query"] else "FIT9999"
        if year not in unit_years.get(code, []):
            return web.json_response({"answer_type": "unit_not_found", "unit_code": code,
                                      "title_params": {"code": code, "year": year}, "blocks": []})
        if "学什么" in body["query"]:
            return web.json_response({"answer_type": "handbook_overview", "unit_code": code, "blocks": []})
        return web.json_response({
            "answer_type": "handbook_workload", "unit_code": code, "title": f"{code} · Workload ({year} Handbook)",
            "title_key": "answer.workload.title", "title_params": {"code": code, "year": year},
            "blocks": [{"type": "text", "title": "Workload requirements", "title_key": "answer.workload.requirements",
                        "text": "Minimum total expected workload is 144 hours."}],
            "sources": [{"kind": "handbook", "url": f"https://handbook.monash.edu/{year}/units/{code}"}]})

    async def unit(request):
        code = request.match_info["code"]
        years = unit_years.get(code, [])
        if not years:
            return web.json_response({}, status=404)
        year = int(request.query["year"]) if "year" in request.query else (2027 if 2027 in years else max(years))
        return web.json_response({**UNIT_2102, "unit_code": code, "academic_year": year,
                                  "not_in_year": None if 2027 in years or "year" in request.query else 2027})
    app = web.Application()
    app.router.add_post("/ask", ask)
    app.router.add_get("/units/{code}", unit)
    return app


def _run_ask(monkeypatch, unit_years, question):
    async def go():
        async with TestServer(_fake_hub(unit_years)) as server:
            monkeypatch.setattr(config, "HUB_API", f"http://127.0.0.1:{server.port}")
            monkeypatch.setattr(hub, "_i18n", type("C", (), {"get": staticmethod(lambda: I18N)}))
            async with aiohttp.ClientSession() as session:
                return await hub.ask(session, question)
    return asyncio.run(go())


def test_ask_turns_a_bare_link_answer_into_the_unit_summary(monkeypatch):
    answer = _run_ask(monkeypatch, {"FIT2102": [2027, 2026]}, "FIT2102学什么")
    assert answer.answer_type == "handbook_overview" and "🎯 学习目标：" in answer.text


def test_ask_falls_back_to_the_latest_year_that_lists_the_unit(monkeypatch):
    answer = _run_ask(monkeypatch, {"FIT2004": [2026, 2025]}, "FIT2004 工作量")
    assert answer.answer_type == "handbook_workload"
    assert "FIT2004 不在 2027 年 Handbook 中" in answer.text and "（2026 Handbook）" in answer.text
    assert "每学期 144 小时。" in answer.text                 # the Chinese workload text replaced the English one
    assert "/2026/units/FIT2004" in answer.text
    summary = _run_ask(monkeypatch, {"FIT2004": [2026, 2025]}, "FIT2004学什么")
    assert "2026 年 Handbook 的内容" in summary.text and "🎯 学习目标：" in summary.text


def test_ask_says_when_a_unit_is_in_no_year(monkeypatch):
    answer = _run_ask(monkeypatch, {}, "FIT9999 工作量")
    assert answer.answer_type == "unit_not_found" and "FIT9999" in answer.text
