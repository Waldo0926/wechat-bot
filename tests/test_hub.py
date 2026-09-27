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
  'answer.caveat.moodle': '请以 Moodle 为准。',
  'translation.label.mixed': '机器翻译，部分已人工校对。',
  'it\\'s': 'escaped',
}
"""
TERMS_TS = """
const zhAssessmentType: Dictionary = {
  'Portfolio': '作品集',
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
