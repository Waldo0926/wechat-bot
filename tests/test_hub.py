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
import datetime
import time

import aiohttp
import pytest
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


def _fake_hub(unit_years: dict[str, list[int]], calls: list[str] | None = None):
    """A stand-in for Monash Hub: /ask knows only the default year (2027) unless told one; units
    are listed in the given years."""
    async def ask(request):
        body = await request.json()
        if calls is not None:
            calls.append(f"ask campus={body.get('campus')}")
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
        if calls is not None:
            calls.append(request.path_qs)
        code = request.match_info["code"]
        years = unit_years.get(code, [])
        if not years:
            return web.json_response({}, status=404)
        year = int(request.query["year"]) if "year" in request.query else (2027 if 2027 in years else max(years))
        return web.json_response({**UNIT_2102, "unit_code": code, "academic_year": year,
                                  "available_years": sorted(years, reverse=True),
                                  "not_in_year": None if 2027 in years or "year" in request.query else 2027})
    app = web.Application()
    app.router.add_post("/ask", ask)
    app.router.add_get("/units/{code}", unit)
    return app


def _run_ask(monkeypatch, unit_years, question, calls=None):
    async def go():
        async with TestServer(_fake_hub(unit_years, calls)) as server:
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


def test_each_unit_page_is_read_once_per_answer(monkeypatch):
    calls = []
    _run_ask(monkeypatch, {"FIT2004": [2026, 2025]}, "FIT2004 工作量", calls)
    # Year fallback, Chinese workload and teach-out notice share one read.
    assert len([c for c in calls if c.startswith("/units")]) == 1
    calls.clear()
    _run_ask(monkeypatch, {"FIT2102": [2027]}, "FIT2102 工作量", calls)
    assert len([c for c in calls if c.startswith("/units")]) == 1


def test_ask_asks_for_malaysia_pages_first(monkeypatch):
    calls = []
    _run_ask(monkeypatch, {"FIT2102": [2027]}, "FIT2102 工作量", calls)
    assert "ask campus=malaysia" in calls
    monkeypatch.setattr(config, "HUB_CAMPUS", "")
    calls.clear()
    _run_ask(monkeypatch, {"FIT2102": [2027]}, "FIT2102 工作量", calls)
    assert "ask campus=None" in calls


def test_ask_says_when_a_unit_is_in_no_year(monkeypatch):
    answer = _run_ask(monkeypatch, {}, "FIT9999 工作量")
    assert answer.answer_type == "unit_not_found" and "FIT9999" in answer.text


# ---- the Handbook year (issue #6) --------------------------------------------------------------------

def test_year_words_in_the_question():
    this = time.localtime().tm_year
    assert hub.split_year("FIT2004 工作量") == ("FIT2004 工作量", None)             # 2004 is the unit code
    assert hub.split_year("fit 2004 和 FIT1008 有考试吗") == ("fit 2004 和 FIT1008 有考试吗", None)
    assert hub.split_year("FIT2102 2026 工作量") == ("FIT2102 工作量", 2026)
    assert hub.split_year("2026版 FIT2102 有考试吗") == ("FIT2102 有考试吗", 2026)
    assert hub.split_year("编程范式 2026年的 考试") == ("编程范式 考试", 2026)
    assert hub.split_year("明年 FIT2102 开吗") == ("FIT2102 开吗", this + 1)
    assert hub.split_year("今年FIT2102开吗") == ("FIT2102开吗", this)
    assert hub.split_year("1958年建校") == ("1958年建校", None)                   # not a Handbook year
    # Degree codes too: B2026 and m2018 were read as the year 2026 and 2018 and the degree was lost (#36).
    assert hub.split_year("B2026要学什么课") == ("B2026要学什么课", None)
    assert hub.split_year("m2018属于哪个faculty") == ("m2018属于哪个faculty", None)
    assert hub.split_year("S2020 2026年 要学什么") == ("S2020 要学什么", 2026)


def test_year_asked_in_the_question_is_the_year_answered(monkeypatch):
    answer = _run_ask(monkeypatch, {"FIT2102": [2027, 2026]}, "FIT2102 2026 工作量")
    assert "（2026 Handbook）" in answer.text and "不在" not in answer.text
    assert "📅 FIT2102 还有 2027 年的 Handbook，回复「FIT2102 2027」查看" in answer.text
    assert "/2026/units/FIT2102" in answer.text
    # A year the unit is not in: the latest year that lists it, and which year was asked for.
    answer = _run_ask(monkeypatch, {"FIT2102": [2027]}, "FIT2102 2026 工作量")
    assert "FIT2102 不在 2026 年 Handbook 中" in answer.text and "（2027 Handbook）" in answer.text
    assert "还有" not in answer.text


def test_pinned_year(monkeypatch):
    monkeypatch.setattr(config, "HUB_YEAR", 2026)
    answer = _run_ask(monkeypatch, {"FIT2102": [2027, 2026]}, "FIT2102 工作量")
    assert "（2026 Handbook）" in answer.text and "还有 2027 年" in answer.text
    summary = _run_ask(monkeypatch, {"FIT2102": [2027, 2026]}, "FIT2102学什么")
    assert "（2026 Handbook）" in summary.text and "🎯 学习目标：" in summary.text
    assert "📅 FIT2102 还有 2027 年的 Handbook" in summary.text
    # A year typed in the question beats the pinned one.
    assert "（2027 Handbook）" in _run_ask(monkeypatch, {"FIT2102": [2027, 2026]}, "FIT2102 2027 工作量").text


def test_other_years_are_offered_after_a_fallback(monkeypatch):
    answer = _run_ask(monkeypatch, {"FIT2004": [2026, 2025]}, "FIT2004 工作量")
    assert "FIT2004 不在 2027 年 Handbook 中" in answer.text
    assert "📅 FIT2004 还有 2025 年的 Handbook，回复「FIT2004 2025」查看" in answer.text
    assert hub.years_hint("FIT2102", 2027, [2027]) is None
    assert hub.years_hint("FIT2102", 2027, [2027, 2026, 2025, 2024]) == \
        "📅 FIT2102 还有 2026 / 2025 年的 Handbook，回复「FIT2102 2026」查看"


# ---- community posts as a source (issue #14) -----------------------------------------------------------

def test_community_posts_are_labelled_solved_first_and_at_most_two():
    data = {"answer_type": "handbook_workload", "unit_code": "FIT2102", "title": "FIT2102 · Workload",
            "blocks": [{"type": "text", "text": "每学期 144 小时。"}],
            "related_community": [
                {"id": 7, "title": "FIT2102 期末难吗", "answer_count": 3, "is_solved": False},
                {"id": 9, "title": "FIT2102 作业怎么分配时间", "answer_count": 2, "is_solved": True},
                {"id": 11, "title": "没人回答的帖子", "answer_count": 0, "is_solved": False},
                {"id": 12, "title": "另一个已解决的帖子", "answer_count": 1, "is_solved": True}]}
    text = format_answer(data, I18N).text
    assert "💬 社区里相关的讨论（学生经验，非官方）：" in text
    assert "· FIT2102 作业怎么分配时间（已解决）https://monashhub.secureview.tech/community/post/9" in text
    assert "/community/post/12" in text
    assert "/community/post/7" not in text and "/community/post/11" not in text
    assert text.index("144 小时") < text.index("💬")                       # after the answer, never before
    # With no solved posts, the ones with answers are shown with their count.
    data["related_community"] = data["related_community"][:1]
    assert "（3 个回答）https://monashhub.secureview.tech/community/post/7" in format_answer(data, I18N).text
    data["related_community"] = []
    assert "💬" not in format_answer(data, I18N).text


def test_community_posts_alone_are_a_weak_answer_not_a_miss():
    posts = [{"id": 7, "title": "宿舍怎么申请", "answer_count": 1, "is_solved": False}]
    answer = format_answer({"answer_type": "community_fallback", "related_community": posts}, I18N)
    assert answer.strength == "weak" and answer.text.startswith("💬 社区里相关的讨论（学生经验，非官方）：")
    assert format_answer({"answer_type": "community_fallback", "related_community": []}, I18N) is None
    assert format_answer({"answer_type": "community_fallback",
                          "related_community": [{"id": 8, "title": "没人回答", "answer_count": 0}]}, I18N) is None


# ---- degrees, units by name, page ordering, the Hub being down --------------------------------------

COURSE_C2001 = {
    "course_code": "C2001", "title": "计算机科学学士", "abbreviated_name": "BCompSci", "credit_points": 144,
    "course_type": "本科（单一专业）", "faculty": "信息技术学院", "campuses": ["Clayton 校区", "马来西亚校区"],
    "duration_years": 3, "academic_year": 2026, "not_in_year": 2027,
    "overview": "该学位课程是为希望深入研究计算机的学生设计的。" * 10,
    "areas_of_study": [{"code": "ALG", "title": "算法与软件", "aos_type": "本科专业方向"},
                       {"code": "AI", "title": "人工智能", "aos_type": "本科专业方向"},
                       {"code": "GD", "title": "游戏设计", "aos_type": "辅修"}],
    "containers": [{"title": "A 部分。基础课程", "credit_points": 42}, {"title": "E 部分。自由选修课程", "credit_points": 48}],
    "translation": {"machine": True, "reviewed": True, "stale": False},
    "source_url": "https://handbook.monash.edu/2026/courses/C2001",
}


def test_course_card():
    text = hub.format_course(COURSE_C2001, I18N).text
    order = ["🎓 C2001 · 计算机科学学士（BCompSci，2026 Handbook）", "本科（单一专业）｜144 学分｜3 年｜信息技术学院",
             "📍 校区：马来西亚校区、Clayton 校区", "不在 2027 年 Handbook 中", "📖 简介：",
             "🧭 本科专业方向：算法与软件、人工智能", "🧭 辅修：游戏设计", "🧱 课程结构：", "· A 部分。基础课程（42 学分）",
             "🔗 Handbook 官网：", "📘 Monash Hub：https://monashhub.secureview.tech/courses/C2001?year=2026"]
    positions = [text.index(x) for x in order]
    assert positions == sorted(positions)
    assert len(text.encode()) <= hub.COURSE_BUDGET


def test_codes_and_names():
    assert hub.course_codes("C2001 和 s3701 有什么区别") == ["C2001", "S3701"]
    assert hub.course_codes("FIT2004 和 2026") == []
    cases = {"编程范式有期末考试吗": "编程范式", "算法课的先修课是什么": "算法", "计算机科学学士要修多少学分": "计算机科学学士",
             "有机化学有考试吗": "有机化学", "Bachelor of Computer Science 有哪些专业方向": "Bachelor of Computer Science",
             "what is the prerequisite of algorithms": "algorithms", "数据结构那门课难吗": "数据结构", "算法课有考试吗": "算法"}
    for question, name in cases.items():
        assert hub.name_phrase(question) == name, question


def test_official_pages_put_malaysia_first_with_a_summary():
    data = {"answer_type": "official_search", "blocks": [{"type": "page_list", "items": [
        {"slug": "visa-au", "title": "延长你的停留", "applies_to": "australia", "url": "https://www.monash.edu/au",
         "summary": "澳洲的签证说明。"},
        {"slug": "pass-my", "title": "学生准证", "applies_to": "malaysia", "url": "https://www.monash.edu.my/pass",
         "summary": "马来西亚学生准证续签说明。", "translation": {"machine": True}}]}],
        "suggestions": ["学生准证怎么续签？"]}
    text = hub.format_answer(data, I18N).text
    assert text.index("学生准证（马来西亚校区）") < text.index("延长你的停留（澳洲校区）")
    assert "马来西亚学生准证续签说明。" in text and "澳洲的签证说明。" in text       # every page says what it is
    assert "📘 中文全文：https://monashhub.secureview.tech/guides/pass-my" in text
    assert "📘 中文全文：https://monashhub.secureview.tech/guides/visa-au" in text
    assert "💡 也可以问：「学生准证怎么续签？」" in text


UNITS = [{"unit_code": "FIT2102", "title": "编程范式"}, {"unit_code": "ETC5450", "title": "高级 R 编程"}]
ALGO = [{"unit_code": "FIT2115", "title": "数据结构及算法 1"}, {"unit_code": "FIT3155", "title": "高级数据结构与算法"}]


def _fake_hub2(down: bool = False):
    async def ask(request):
        if down:
            return web.json_response({}, status=502)
        body = await request.json()
        q = body["query"]
        if q.startswith("FIT2102"):
            return web.json_response({
                "answer_type": "handbook_assessment", "unit_code": "FIT2102", "title": "FIT2102 · Assessment (2027 Handbook)",
                "title_key": "answer.assessment.title", "title_params": {"code": "FIT2102", "year": 2027},
                "blocks": [{"type": "verdict", "key": "answer.assessment.noExam", "params": {"year": 2027}}]})
        if "退课" in q:
            return web.json_response({"answer_type": "official_faq", "title": "怎么退选一门课？",
                                      "blocks": [{"type": "text", "text": "在 WES 退选。"}]})
        return web.json_response({"answer_type": "official_search", "blocks": [{"type": "page_list", "items": [
            {"slug": "exams", "title": "期末考试", "applies_to": "all", "url": "https://www.monash.edu/exams"}]}]})

    async def units(request):
        q = request.query["q"]
        rows = UNITS if "编程" in q else ALGO if "算法" in q else []
        return web.json_response({"total": len(rows) if rows is not ALGO else 177, "results": rows})

    async def courses(request):
        year = int(request.query.get("year", 2027))
        if "计算机科学学士" in request.query["q"]:
            rows = [{"course_code": "C2001", "title": "计算机科学学士"}] if year == 2026 else \
                [{"course_code": "B2008", "title": "商学学士与计算机科学学士", "campuses": ["Clayton 校区"]}]
        else:
            rows = []
        return web.json_response({"total": len(rows), "academic_year": year, "results": rows})

    async def course(request):
        code = request.match_info["code"]
        if code == "B2026":             # a degree code whose digits look like a year
            return web.json_response(dict(COURSE_C2001, course_code="B2026", title="商业与贸易学士"))
        if code != "C2001":
            return web.json_response({}, status=404)
        year = request.query.get("year")
        if year:                        # the Hub answers an explicit year strictly
            return web.json_response(dict(COURSE_C2001, not_in_year=None)) if year == "2026" else \
                web.json_response({}, status=404)
        return web.json_response(COURSE_C2001)
    app = web.Application()
    app.router.add_post("/ask", ask)
    app.router.add_get("/units", units)
    app.router.add_get("/courses", courses)
    app.router.add_get("/courses/{code}", course)
    return app


def _run2(monkeypatch, question, down=False):
    async def go():
        async with TestServer(_fake_hub2(down)) as server:
            monkeypatch.setattr(config, "HUB_API", f"http://127.0.0.1:{server.port}")
            monkeypatch.setattr(hub, "_i18n", type("C", (), {"get": staticmethod(lambda: I18N)}))
            async with aiohttp.ClientSession() as session:
                return await hub.ask(session, question)
    return asyncio.run(go())


def test_unit_asked_by_name_is_answered_by_code(monkeypatch):
    answer = _run2(monkeypatch, "编程范式有期末考试吗")
    assert answer.strength == "strong" and answer.text.startswith("（按课程名找到：FIT2102 · 编程范式）")
    assert "没有列出期末考试" in answer.text


def test_ambiguous_unit_name_lists_candidates_after_pages(monkeypatch):
    answer = _run2(monkeypatch, "算法课有考试吗")
    assert answer.strength == "medium"
    assert answer.text.index("期末考试") < answer.text.index("按「算法」找到 177 门课程")
    assert "· FIT2115 数据结构及算法 1" in answer.text


def test_policy_faq_is_not_taken_for_a_unit_name(monkeypatch):
    answer = _run2(monkeypatch, "怎么退课")
    assert answer.answer_type == "official_faq"


def test_degree_by_code_and_by_name(monkeypatch):
    assert _run2(monkeypatch, "C2001 是什么学位").answer_type == "course_overview"
    by_name = _run2(monkeypatch, "计算机科学学士要修多少学分")          # found in the year before the default
    assert by_name.answer_type == "course_overview" and "144 学分" in by_name.text
    assert _run2(monkeypatch, "C9999 是什么").answer_type == "course_not_found"
    b2026 = _run2(monkeypatch, "B2026要学什么课")
    assert b2026.answer_type == "course_overview" and "B2026 · 商业与贸易学士" in b2026.text


def test_a_degree_is_read_from_the_year_asked_for(monkeypatch):
    asked = _run2(monkeypatch, "C2001 2026年要学什么")
    assert "（BCompSci，2026 Handbook）" in asked.text and "不在" not in asked.text
    # A year that does not list the degree: the Hub's default year, saying which year was asked for.
    older = _run2(monkeypatch, "C2001 2025年要学什么")
    assert "C2001 不在 2025 年 Handbook 中" in older.text and "以下是 2026 年 Handbook 的内容" in older.text
    monkeypatch.setattr(config, "HUB_YEAR", 2026)                 # WXBOT_HUB_YEAR, as on the VPS
    assert "不在" not in _run2(monkeypatch, "C2001 是什么学位").text


def test_hub_down_is_an_error_not_a_miss(monkeypatch):
    assert isinstance(_run2(monkeypatch, "学生签证怎么续签", down=True), hub.HubError)


def test_campus_suffix_is_not_doubled_and_crumbs_are_not_a_summary():
    data = {"answer_type": "official_search", "blocks": [{"type": "page_list", "items": [
        {"slug": "fees", "title": "费用和资金（马来西亚校区）", "applies_to": "malaysia", "url": "https://x/fees",
         "summary": "学位课程与课程信息 • Handbook • 团队领导 • 学院政策"},
        {"slug": "transfer", "title": "内部转学位课程", "applies_to": "all", "url": "https://x/t"}]}]}
    text = hub.format_answer(data, I18N).text
    assert "（马来西亚校区）（马来西亚校区）" not in text and "费用和资金（马来西亚校区）" in text
    assert "团队领导" not in text
    assert text.index("费用和资金") < text.index("内部转学位课程")          # Hub order kept


def test_teach_out_notice_keeps_the_faculty_wording():
    unit = {**UNIT_2102, "teach_out": {"entries": [{"change": "No longer offered", "course": "BCS, BSE",
                                                     "plan": "Replace with FIT3234 (S1 and S2)"}],
                                       "sources": {"it": {"url": "https://www.monash.edu/it/re-enrolment"}}}}
    text = hub.format_overview(unit, I18N).text
    assert "· No longer offered（BCS, BSE）：Replace with FIT3234 (S1 and S2)" in text
    assert "🔗 https://www.monash.edu/it/re-enrolment" in text
    assert len(text.encode()) <= hub.OVERVIEW_BUDGET


TEACH_OUT_SOURCES = {
    "it-au": {"url": "https://www.monash.edu/it/current-students/courses/re-enrolment/undergraduate", "applies_to": "australia"},
    "it-my": {"url": "https://www.monash.edu.my/it/current-students/Course-Offered/undergraduates/re-enrollment",
              "applies_to": "malaysia"}}


def test_teach_out_notice_is_the_malaysia_one_when_there_is_one():
    unit = {**UNIT_2102, "teach_out": {"entries": [
        {"change": "No longer offered", "course": "BCS, BSE", "plan": "Replace with FIT3234 (S1 and S2)",
         "source": "it-au", "applies_to": "australia"},
        {"change": "No longer offered", "course": "BCS, BCS in DS, BCS in AI, BSE", "plan": "Replace with FIT3234 (S1 and S2)",
         "source": "it-my", "applies_to": "malaysia"}], "sources": TEACH_OUT_SOURCES}}
    text = "\n".join(hub.teach_out_lines(I18N, unit))
    assert "（BCS, BCS in DS, BCS in AI, BSE）" in text and "（BCS, BSE）" not in text
    assert "monash.edu.my/it/" in text and "www.monash.edu/it/" not in text and "澳洲" not in text


def test_teach_out_notice_only_on_the_australian_page_says_so():
    unit = {**UNIT_2102, "teach_out": {"entries": [
        {"change": "Final offering S2 2027", "course": "ALL", "plan": "Replace with FIT2119 from 2028 (S1 and S2)",
         "source": "it-au", "applies_to": "australia"}], "sources": {"it-au": TEACH_OUT_SOURCES["it-au"]}}}
    text = "\n".join(hub.teach_out_lines(I18N, unit))
    assert "只有澳洲校区的页面写了" in text and "Replace with FIT2119" in text and "www.monash.edu/it/" in text


def test_area_of_study_card():
    assert hub.aos_codes("MMEDCHEM01介绍") == ["MMEDCHEM01"] and hub.aos_codes("FIT2102") == []
    aos = {"aos_code": "MMEDCHEM01", "title": "药物化学", "aos_type": "主修", "study_level": "本科", "credit_points": 48,
           "faculty": "马来西亚校区理学院", "academic_year": 2026, "not_in_year": 2027,
           "source_url": "https://handbook.monash.edu/2026/aos/MMEDCHEM01",
           "containers": [{"title": "核心课程", "credit_points": 42,
                           "items": [{"code": "CHM2922", "name": "Spectroscopy"}, {"code": "PHA3801", "name": "x"}]}],
           "units": {"CHM2922": {"title": "光谱学与分析化学"}}}
    text = hub.format_aos(aos, I18N).text
    assert text.startswith("🧭 MMEDCHEM01 · 药物化学（主修，2026 Handbook）")
    assert "· 核心课程（42 学分）：CHM2922 光谱学与分析化学、PHA3801 x" in text
    assert "不在 2027 年 Handbook 中" in text and "/courses/aos/MMEDCHEM01?year=2026" in text


def test_faq_links_its_guide_page_on_monash_hub_once():
    data = {"answer_type": "official_faq", "title": "怎么退选一门课？", "page_slug": "discontinue-units",
            "unit_code": "FIT2102", "blocks": [{"type": "text", "text": "在 WES 退选。"},
                                               {"type": "link", "to": "/units/FIT2102", "label": "FIT2102"}],
            "sources": [{"kind": "official", "url": "https://www.monash.edu/discontinue"}]}
    text = hub.format_answer(data, I18N).text
    assert "📘 Monash Hub 中文全文：https://monashhub.secureview.tech/guides/discontinue-units" in text
    assert text.count("https://monashhub.secureview.tech/units/FIT2102") == 1


def test_official_links_get_their_hub_page(monkeypatch):
    monkeypatch.setattr(hub.guides, "by_url", {hub._url_key("https://www.monash.edu.my/student-services"): "my-services",
                                               hub._url_key("https://www.monash.edu/exams"): "exams"})
    text = hub.with_guides("看这里\n   🔗 http://monash.edu.my/student-services/?x=1\n🔗 https://example.com/other")
    assert text == ("看这里\n   🔗 http://monash.edu.my/student-services/?x=1\n"
                    "   📘 Monash Hub 中文全文：https://monashhub.secureview.tech/guides/my-services\n"
                    "🔗 https://example.com/other")
    already = "🔗 https://www.monash.edu/exams\n📘 中文全文：https://monashhub.secureview.tech/guides/exams"
    assert hub.with_guides(already) == already

    # The printing answer links a part of its Hub page; that is the page, so no second line for it.
    part = ("每一步的图文指引：https://monashhub.secureview.tech/guides/exams#first-time-login\n"
            "🔗 https://www.monash.edu/exams")
    assert hub.with_guides(part) == part



def test_hub_lines_that_would_not_fit_one_reply_are_left_out(monkeypatch):
    monkeypatch.setattr(hub.guides, "by_url", {hub._url_key("https://www.monash.edu/a"): "page-a",
                                               hub._url_key("https://www.monash.edu/b"): "page-b"})
    text = "很长的回答" * 100 + "\n🔗 https://www.monash.edu/a\n🔗 https://www.monash.edu/b"
    both = hub.with_guides(text)
    assert "page-a" in both and "page-b" in both
    one = hub.with_guides(text, room=len(text.encode()) + 80)
    assert one.startswith(text.split("\n")[0]) and "page-a" in one and "page-b" not in one
    assert hub.with_guides(text, room=len(text.encode())) == text

def test_guide_index_reads_every_page(monkeypatch):
    pages = [{"slug": f"p{i}", "url": f"https://www.monash.edu/p{i}"} for i in range(3)]

    async def fake_call(session, method, path, budget, params=None):
        return 200, {"total": 3, "results": pages[params["offset"]:params["offset"] + 2]}
    monkeypatch.setattr(hub, "_call", fake_call)
    index = hub.GuideIndex()
    asyncio.run(index._load(None))
    assert index.link("https://monash.edu/p2/") == "https://monashhub.secureview.tech/guides/p2"


def test_missing_i18n_files_are_reported_once(tmp_path, caplog):
    from wxbot.hub_i18n import Cached
    cached = Cached(tmp_path)
    with caplog.at_level("WARNING", logger="wxbot.hub_i18n"):
        assert cached.get().t("answer.col.type") is None
        cached.get()
    assert sum("i18n files unavailable" in r.getMessage() for r in caplog.records) == 1


KEY_DATES = {
    "campus": "malaysia", "today": "2026-10-26",
    "items": [
        {"date": "2026-10-12", "end": "2026-11-27", "kind": "reenrol", "period": None, "name": None,
         "time": None, "source": "malaysia-re-enrol"},
        {"date": "2026-11-09", "end": None, "kind": "allocate_adjust_close", "period": "OCT-MY-01", "name": None,
         "time": "17:00", "source": "allocate-dates"},
        {"date": "2026-12-25", "end": None, "kind": "holiday", "period": None, "name": "Christmas Day",
         "time": None, "source": "malaysia-principal-dates"},
        {"date": "2027-01-19", "end": None, "kind": "allocate_pref_close", "period": "S1-01", "name": None,
         "time": "10:00", "source": "allocate-dates"},
    ],
    "sources": {
        "allocate-dates": {"title": "Allocate+ dates",
                           "url": "https://www.monash.edu/students/admin/timetables/allocate/dates"},
        "malaysia-re-enrol": {"title": "Re-enrolment",
                              "url": "https://www.monash.edu.my/student-services/student-admin/enrol-and-re-enrol/re-enrol"},
        "malaysia-principal-dates": {"title": "Principal dates", "url": "https://www.monash.edu.my/x"},
    },
}


@pytest.mark.parametrize("question,kinds", [
    ("allocate什么时候截止", "allocate_adjust_close"),
    ("WES什么时候开放", "reenrol"),
    ("马莫的重要日期", "holiday"),
    ("选课时间冲突怎么办", None),
    ("WES怎么选课", None),
    ("FIT2004 什么时候考试", "exams"),
    ("新学期什么时候开学", "teaching_start"),
    ("迎新周几号开始", "orientation"),
    ("期中假期什么时候", "mid_break"),
    ("补考什么时候开始", "deferred_exams"),
    ("学费什么时候截止", "fees_due"),
    ("最后加课截止日期", "add_unit"),
    ("转澳洲校区什么时候开放", "transfer_open"),
    ("毕业典礼什么时候", "graduation_ceremony"),
    ("语言班什么时候开学", "me_start"),
])
def test_which_questions_are_about_dates(question, kinds):
    got = hub.date_kinds(question)
    assert (got is None) if kinds is None else (kinds in got)


def test_me_start_question_does_not_mix_regular_semester_start():
    got = hub.date_kinds("语言班什么时候开学")
    assert got is not None
    assert "me_start" in got
    assert "teaching_start" not in got and "orientation" not in got


def test_new_key_date_milestones_format_cohort_and_round_names():
    sample = {
        "campus": "malaysia", "today": "2026-12-07",
        "items": [
            {"date": "2026-12-14", "end": None, "kind": "me_visa_close", "period": "ME", "name": "20-week Feb",
             "time": None, "source": "malaysia-me-intake"},
            {"date": "2026-12-18", "end": None, "kind": "deferred_timetable", "period": "S2-01", "name": None,
             "time": None, "source": "final-assessment-dates"},
            {"date": "2027-04-15", "end": "2027-04-16", "kind": "graduation_ceremony", "period": None, "name": "April",
             "time": None, "source": "malaysia-principal-dates"},
        ],
        "sources": {
            "malaysia-me-intake": {"title": "ME", "url": "https://www.monash.edu.my/me"},
            "final-assessment-dates": {"title": "Exams", "url": "https://www.monash.edu/exams"},
            "malaysia-principal-dates": {"title": "Principal", "url": "https://www.monash.edu.my/principal"},
        },
    }
    me = hub.format_key_dates(sample, hub.date_kinds("语言班什么时候开学"))
    assert "· 12月14日 语言班（ME）学生签证申请截止（Monash English 语言班 · 20周·2月班）" in me.text.splitlines()
    grad = hub.format_key_dates(sample, hub.date_kinds("毕业典礼什么时候"))
    assert "· 2027年4月15日–2027年4月16日 毕业典礼（4月毕业季）" in grad.text.splitlines()
    deferred = hub.format_key_dates(sample, hub.date_kinds("补考什么时候开始"))
    assert "· 12月18日 补考与延期考考表发布（第二学期）" in deferred.text.splitlines()


def test_key_dates_are_listed_with_their_official_pages():
    got = hub.format_key_dates(KEY_DATES, hub.date_kinds("allocate什么时候截止"))
    assert got.strength == "strong"
    lines = got.text.splitlines()
    assert lines[0] == "马来西亚校区接下来的日期："
    assert "· 11月9日 17:00 Allocate+ 调整课表截止（十月入学）" in lines
    assert "· 2027年1月19日 10:00 Allocate+ 填时间偏好截止（第一学期）" in lines
    # Only the pages the listed dates came from, and nothing about re-enrolment or holidays.
    assert "🔗 https://www.monash.edu/students/admin/timetables/allocate/dates" in lines
    assert "re-enrol" not in got.text and "Christmas" not in got.text


def test_a_window_already_open_says_so():
    got = hub.format_key_dates(KEY_DATES, hub.date_kinds("WES什么时候开放"))
    assert "· 10月12日–11月27日 WES 续注册（选下一学年的课）（进行中）" in got.text.splitlines()


def test_key_dates_ask_for_australia_only_when_named(monkeypatch):
    asked = []

    async def fake_call(session, method, path, budget, params=None):
        asked.append(params["campus"])
        return 200, KEY_DATES
    monkeypatch.setattr(hub, "_call", fake_call)
    asyncio.run(hub.key_dates(None, "allocate什么时候截止"))
    asyncio.run(hub.key_dates(None, "澳洲 allocate 什么时候截止"))
    assert asked == ["malaysia", "australia"]
    # A unit code is the Handbook's question, not the calendar's.
    assert asyncio.run(hub.key_dates(None, "FIT2004 什么时候考试")) is None


HOLIDAY_DATES = {
    "campus": "malaysia", "today": "2026-10-28",
    "items": [
        {"date": "2026-11-08", "end": "2026-11-09", "kind": "holiday", "period": None, "name": "Deepavali",
         "time": None, "source": "malaysia-principal-dates"},
        {"date": "2026-12-03", "end": None, "kind": "results", "period": "S2-01", "name": None,
         "time": None, "source": "final-assessment-dates"},
        {"date": "2026-12-11", "end": None, "kind": "holiday", "period": None, "name": "Birthday of the Sultan of Selangor",
         "time": None, "source": "malaysia-principal-dates"},
        {"date": "2026-12-25", "end": None, "kind": "holiday", "period": None, "name": "Christmas Day",
         "time": None, "source": "malaysia-principal-dates"},
        {"date": "2027-01-01", "end": None, "kind": "holiday", "period": None, "name": "New Year's Day",
         "time": None, "source": "malaysia-principal-dates"},
    ],
    "sources": {"malaysia-principal-dates": {"title": "Principal dates", "url": "https://www.monash.edu.my/x"}},
}


@pytest.mark.parametrize("question", [
    "圣诞节放假吗", "圣诞节有假期吗", "圣诞假期", "圣诞节上课吗", "圣诞节学校关门吗", "圣诞节放几天",
    "圣诞节什么时候放假", "is christmas a day off",
])
def test_a_named_holiday_is_a_date_question(question):
    assert hub.date_kinds(question) == ("holiday",)
    assert hub.holidays_named(question) == ("christmas",)


@pytest.mark.parametrize("question", ["接下来有哪些假期？", "有什么假期", "最近有什么假", "下一个假期是什么时候",
                                      "next holiday", "假期", "放假", "假期安排", "下次放假", "明年假期", "holidays"])
def test_a_list_of_holidays_is_a_date_question(question):
    # 假期 is the mid-semester break too, as on the Hub's page; only 公共假期 leaves it out.
    assert hub.date_kinds(question) == ("mid_break", "holiday")
    assert hub.date_kinds("公共假期") == hub.date_kinds("public holiday") == ("holiday",)


@pytest.mark.parametrize("question", ["哪些课要考试", "下个学期选课", "最近选课要注意什么", "假期去哪玩",
                                      "放假期间能打工吗", "最近请病假要什么证明", "假期有什么活动", "有什么假期工作",
                                      "圣诞节图书馆关门吗", "假期调课", "寒假有什么课", "开学要带什么", "考试周图书馆开到几点"])
def test_list_words_alone_do_not_ask_for_dates(question):
    assert hub.date_kinds(question) is None


@pytest.mark.parametrize("question", ["圣诞节去哪玩", "圣诞节礼物送什么", "国庆放假吗"])
def test_a_holiday_name_alone_is_not(question):
    # "国庆" in October is China's National Day, which is not a day off here.
    assert hub.date_kinds(question) is None


def test_a_named_holiday_lists_only_that_day_in_chinese():
    got = hub.format_key_dates(HOLIDAY_DATES, hub.date_kinds("圣诞节放假吗"), hub.holidays_named("圣诞节放假吗"))
    lines = got.text.splitlines()
    assert "· 12月25日 圣诞节 Christmas Day，学校休息" in lines
    assert "Deepavali" not in got.text and "元旦" not in got.text
    assert "🔗 https://www.monash.edu.my/x" in lines


def test_holidays_without_a_name_keep_the_next_ones():
    got = hub.format_key_dates(HOLIDAY_DATES, hub.date_kinds("什么时候放假"))
    assert "· 11月8日–11月9日 屠妖节 Deepavali，学校休息" in got.text.splitlines()
    assert "雪兰莪苏丹诞辰 Birthday of the Sultan of Selangor" in got.text
    assert "· 2027年1月1日 元旦 New Year's Day，学校休息" in got.text.splitlines()


def test_a_holiday_the_hub_does_not_list_is_not_answered():
    # Nothing to show is better than the next six holidays of other names: the question goes on to the rules.
    assert hub.format_key_dates(HOLIDAY_DATES, ("holiday",), hub.holidays_named("劳动节放假吗")) is None


def test_a_named_holiday_asks_for_more_dates(monkeypatch):
    asked = []

    async def fake_call(session, method, path, budget, params=None):
        asked.append(params["limit"])
        return 200, HOLIDAY_DATES
    monkeypatch.setattr(hub, "_call", fake_call)
    got = asyncio.run(hub.key_dates(None, "圣诞节放假吗"))
    assert "圣诞节 Christmas Day" in got.text
    asyncio.run(hub.key_dates(None, "什么时候放假"))
    assert asked == [180, 120]


def test_scoped_withdrawal_uses_the_requested_teaching_period(monkeypatch):
    dates = {"campus": "malaysia", "today": "2026-12-24", "items": [
        {"kind": "withdraw", "period": "S1-01", "date": "2027-05-11", "source": "calendar"},
        {"kind": "withdraw", "period": "S2-01", "date": "2027-10-04", "source": "calendar"},
        {"kind": "teaching_end", "period": "OCT-MY-01", "date": "2028-01-21", "source": "calendar"},
    ]}

    async def call(*args, **kwargs):
        return 200, dates

    monkeypatch.setattr(hub, "_call", call)
    reply = asyncio.run(hub.key_dates(None, "27S2 什么时候退课截止"))
    assert "10月4日" in reply.text and "5月11日" not in reply.text
    october = asyncio.run(hub.key_dates(None, "2027 October intake 退课截止"))
    assert "2028年1月21日" in october.text


def test_semester_break_question_does_not_default_to_public_holidays():
    assert hub.date_kinds("这学期什么时候放假") == ("mid_break", "exams")
    assert hub.date_kinds("这学期期中假什么时候") == ("mid_break",)
    assert hub.date_kinds("这学期考完什么时候放假") == ("exams",)
    assert hub.date_kinds("这学期有哪些公共假期") == ("holiday",)


def test_date_scope_reads_a_period_with_chinese_right_after_it():
    """\\b finds no boundary between "2" and "什", so the period was missed unless a space was typed."""
    for question, want in {
        "27S2什么时候退课截止": ("S2-01", 2027),
        "27S2 什么时候退课截止": ("S2-01", 2027),
        "2027S1期中假什么时候": ("S1-01", 2027),
        "2027年S2退课截止日期": ("S2-01", 2027),
        "27年第二学期什么时候考试": ("S2-01", 2027),
        "semester 1什么时候开学": ("S1-01", None),
        "2027十月intake什么时候开学": ("OCT-MY-01", 2027),
        "S10教室什么时候开放": (None, None),
        "什么时候开学": (None, None),
    }.items():
        assert hub.date_scope(question) == want, question


def test_the_examples_in_the_calendar_answer_are_understood():
    assert hub.date_kinds("27S1 期中假什么时候") == ("mid_break",)
    assert hub.date_kinds("27S1 什么时候考完") == ("exams",)
    assert hub.date_kinds("2027 年有哪些公共假期") == ("holiday",)
    assert "withdraw" in hub.date_kinds("27S1 退课截止什么时候")


def test_a_cut_list_for_a_named_year_says_how_many_are_left():
    data = {"campus": "malaysia", "today": "2026-12-24", "items": [
        {"kind": "holiday", "name": f"Holiday {n}", "date": f"2027-0{n}-01", "source": "calendar"} for n in range(1, 9)]}
    text = hub.format_key_dates(data, ("holiday",), year=2027).text
    assert text.startswith("马来西亚校区 2027 年的日期：") and "还有 2 个日期" in text
    assert "还有" not in hub.format_key_dates(data, ("holiday",)).text


@pytest.mark.parametrize("question,kinds", [
    ("开学", ("orientation", "teaching_start")),
    ("迎新周", ("orientation", "teaching_start")),
    ("O week", ("orientation", "teaching_start")),
    ("期中假", ("mid_break",)),
    ("sem break", ("mid_break",)),
    ("复习周", ("swot_vac",)),
    ("考试周", ("exam_timetable", "swot_vac", "exams")),
    ("出成绩", ("results",)),
    ("什么时候出成绩", ("results",)),
    ("补考成绩什么时候出", ("deferred_timetable", "deferred_exams", "deferred_results", "rescheduled_exams")),
    ("census date", ("census",)),
    ("退课截止", ("census", "withdraw", "teaching_end")),
    ("寒假", ("exams", "teaching_start")),
    ("学期安排", ("teaching_start", "teaching_end", "exams")),
    ("圣诞节", ("holiday",)),
    ("最近有什么截止日期", hub.DEADLINES),
])
def test_a_topic_alone_asks_for_its_dates(question, kinds):
    assert hub.only_asks_date(question)
    assert hub.date_kinds(question) == kinds


@pytest.mark.parametrize("question", ["退课", "选课", "补考", "考试", "毕业典礼", "语言班", "allocate", "census date是什么",
                                      "春节快乐", "census date之后还能退课吗"])
def test_a_topic_that_asks_how_is_not_a_date_question(question):
    assert hub.date_kinds(question) is None


def test_the_date_pattern_stays_fast_on_long_messages():
    import time
    start = time.monotonic()
    for text in ("下个月假期安排" * 300 + "x", "1" * 2000 + "y", " ! " * 700 + "z"):
        assert not hub.only_asks_date(text)
    assert time.monotonic() - start < 1


@pytest.mark.parametrize("question,window", [
    ("明天放假吗", ("2026-12-25", "2026-12-25")),
    ("下周一放假吗", ("2026-12-28", "2026-12-28")),
    ("周三放假吗", ("2026-12-30", "2026-12-30")),
    ("下周放假吗", ("2026-12-28", "2027-01-03")),
    ("这个月放假吗", ("2026-12-01", "2026-12-31")),
    ("下个月有假期吗", ("2027-01-01", "2027-01-31")),
    ("二月放假几天", ("2027-02-01", "2027-02-28")),
    ("十二月有什么假期", ("2026-12-01", "2026-12-31")),
    ("2028年2月有什么假期", ("2028-02-01", "2028-02-29")),
    ("2月6号放假吗", ("2027-02-06", "2027-02-06")),
    ("2月30号放假吗", None),
    ("十月入学什么时候放假", None),
    ("什么时候放假", None),
])
def test_the_days_a_holiday_question_names(question, window):
    got = hub.date_window(question, datetime.date(2026, 12, 24))      # a Thursday
    assert (got and (got[0].isoformat(), got[1].isoformat())) == window


def _ask_dates(monkeypatch, question, today="2026-12-24"):
    async def call(*args, **kwargs):
        return 200, {**HOLIDAY_DATES, "today": today}
    monkeypatch.setattr(hub, "_call", call)
    return asyncio.run(hub.key_dates(None, question))


def test_a_holiday_question_about_one_day_is_answered_for_that_day(monkeypatch):
    tomorrow = _ask_dates(monkeypatch, "明天放假吗").text
    assert "明天（12月25日）的日期" in tomorrow and "圣诞节" in tomorrow and "元旦" not in tomorrow
    none = _ask_dates(monkeypatch, "下周一放假吗").text
    assert "校历上没有写下周一（12月28日）放假，接下来的日期" in none and "元旦" in none
    # The calendar ends on 1 January here, so it cannot say there is no holiday in May.
    assert _ask_dates(monkeypatch, "5月有假期吗") is None


def test_how_long_until_the_holiday(monkeypatch):
    assert "圣诞节 Christmas Day，学校休息（还有 1 天）" in _ask_dates(monkeypatch, "还有多久放假").text
    assert "圣诞节 Christmas Day，学校休息（今天）" in _ask_dates(monkeypatch, "今天放假吗", "2026-12-25").text


def test_next_year_is_the_year_after_the_hubs_today(monkeypatch):
    text = _ask_dates(monkeypatch, "明年假期").text
    assert "2027 年的日期" in text and "元旦" in text and "圣诞节" not in text
