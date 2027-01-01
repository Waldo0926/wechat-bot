"""The optional RAG answer (wxbot/rag.py, llm.py, Brain.answer) against a fake chat-model server: the model
is never called for real, and the ways it can go wrong are covered (slow, failing, quoting nothing, quoting
what the passages do not say)."""
import asyncio
import time

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from wxbot import config, evaluate, hub, llm, rag, rerank, retrieve
from wxbot.brain import Brain
from wxbot.chunks import Chunks, Doc
from wxbot.kb import KB
from wxbot.rag import NOTE, Rag, ground
from wxbot.retrieve import Hit, Retriever

ADMIN, USER, MP_USER = "admin@im.wechat", "stranger@im.wechat", "mp:openid123"
VISA_URL = "https://www.monash.edu.my/visa-renewal"


def hit(i, source="hub_faq", url=None, title="t", text=None):
    return Hit(i, source, str(i), url, title, text or f"第 {i} 段资料的原文。", 0.0)


def test_ground_sends_quotes_found_word_for_word_with_their_pages_renumbered():
    hits = [hit(1, "hub_guide", url="https://a", text="续签要在签证到期前三个月提交。"),
            hit(2, "qa", None, "宿舍怎么申请", "答：去 Monash Residence 官网申请住宿。"),
            hit(3, "article", "https://mp.weixin.qq.com/s/x", text="先在 EMGS 网站\n交申请，再等邮件通知。")]
    text, why = ground("[3] 先在 EMGS 网站交申请\n[1] 「续签要在签证到期前三个月提交」\n[9] 还有别的", hits)
    assert why == "ok cut 1"                    # [9] names no passage given
    body, sources = text.split("\n\n参考：\n")
    # Each quote is sent as the whole sentence it is in.
    assert body == "资料原文：\n「先在 EMGS 网站交申请，再等邮件通知。」[1]\n「续签要在签证到期前三个月提交。」[2]"
    assert sources.splitlines()[:4] == ["[1] 马莫百科：t", "https://mp.weixin.qq.com/s/x", "[2] 官网：t", "https://a"]
    assert sources.endswith(NOTE)
    assert ground("[2] 去 Monash Residence 官网申请住宿", hits)[0].endswith(
        "「去 Monash Residence 官网申请住宿。」[1]\n\n参考：\n[1] 问答 #2：宿舍怎么申请\n" + NOTE)


def test_ground_lists_two_chunks_of_one_page_once():
    url = "https://mp.weixin.qq.com/s/visa"
    hits = [hit(1, "article", url, "续签指南", "最早提前约3个月提交。"), hit(2, "article", url, "续签指南", "一学期 18-24 学分。")]
    text, why = ground("[1] 最早提前约3个月提交\n[2] 一学期 18-24 学分", hits)
    assert why == "ok" and text.startswith("资料原文：\n「最早提前约3个月提交。」[1]\n「一学期 18-24 学分。」[1]\n\n参考：\n"
                                           "[1] 马莫百科：续签指南\n" + url + "\n")


def test_a_sentence_found_on_several_pages_is_sent_once_under_the_taught_answer():
    line = "如果你之前连接过 eduroam，你需要先在 Wi-Fi 设置中选择它并选择忘记网络。"
    hits = [hit(1, "hub_guide", "https://a", "连接 eduroam", line), hit(2, "hub_guide", "https://b", "eduroam", line),
            hit(3, "qa", None, "eduroam 连不上", "答：" + line)]
    text, why = ground("[1] " + line + "\n[2] " + line + "\n[3] " + line, hits)
    assert why == "ok" and text.count("eduroam，你需要") == 1
    assert text.startswith("资料原文：\n「" + line + "」[1]\n\n参考：\n[1] 问答 #3：eduroam 连不上\n")
    text, why = ground("[1] " + line + "\n[2] " + line, hits[:2])
    assert why == "ok" and text.startswith("资料原文：\n「" + line + "」[1]\n\n参考：\n[1] 官网：连接 eduroam\nhttps://a\n")


def test_a_quote_that_is_not_in_its_passage_is_never_sent():
    hits = [hit(1, url="https://a", text="请在 Moodle 上传作业，并在三个工作日内提交医生证明。"),
            hit(2, url="https://b", text="ISP 会在贴纸剩 14 天或更少时收护照。")]
    # A paraphrase, an added step, and a quote put on the wrong passage.
    assert ground("[1] 老师收到证明后会替你申请特殊考虑\n[2] 过期后有 14 天宽限期", hits) == (None, "unsupported")
    assert ground("[2] 请在 Moodle 上传作业", hits) == (None, "unsupported")
    text, why = ground("[1] 请在 Moodle 上传作业，并在三个工作日内提交医生证明。\n[1] 老师会替你申请特殊考虑", hits)
    assert why == "ok cut 1" and "老师" not in text
    assert ground("[1] 上传", hits) == (None, "unsupported")       # too short to say anything


def test_ground_reads_the_formats_models_write_and_keeps_four_quotes():
    hits = [hit(1, text="满分是 4.0，按学分加权平均。第二句话在这里。第三句话在这里。第四句话在这里。第五句话在这里。")]
    assert ground("【1†L9-L12】 满分是 4.0", hits)[1] == "ok"
    assert ground("- [1]：“满分是 4.0”[1]", hits)[0].startswith("资料原文：\n「满分是 4.0，按学分加权平均。」[1]\n")
    text, why = ground("[1] 满分是 4.0\n[1] 第二句话在这里\n[1] 第三句话在这里\n[1] 第四句话在这里\n[1] 第五句话在这里\n[1] 满分是 4.0", hits)
    assert why == "ok cut 1" and text.count("「") == 4 and "第五" not in text


def test_a_sentence_that_needs_what_is_around_it_is_not_sent():
    renew = hit(1, url="https://a", title="续签", text=(
        "续签\n最早可在到期前约 3 个月提交续签申请。\n如果你没有满足上述任何一项要求：\n"
        "· 你必须在你学生签证（Student Pass）和/或i-Kad到期前四个月提交续签申请；并且\n· 你必须联系 ISP。"))
    faq = hit(2, "hub_guide", url="https://b", title="补考", text="补考\n常见问题\n· 不，你必须使用补考申请表进行申请。")
    cancel = hit(3, url="https://c", title="取消签证", text="取消签证\n此流程也适用于你前往休学的情况。\n续签需要同时满足以下要求：\n· 成绩要求 WAM 至少 50。")
    hits = [renew, faq, cancel]
    # The deadline without the condition above it told everyone to apply four months ahead.
    text, why = ground("[1] 最早可在到期前约 3 个月提交续签申请\n[1] 你必须在你学生签证（Student Pass）和/或i-Kad到期前四个月提交续签申请", hits)
    assert why == "ok cut 1" and "四个月" not in text
    assert ground("[1] 你必须联系 ISP", hits) == (None, "fragment")              # a list item under a condition
    assert ground("[2] 你必须使用补考申请表进行申请", hits) == (None, "fragment")   # "不，" answers a question not shown
    assert ground("[3] 也适用于你前往休学的情况", hits) == (None, "fragment")
    # A list item goes with the line above it and the rest of its list (here the list is that one item).
    text, why = ground("[3] 也适用于你前往休学的情况\n[3] 成绩要求 WAM 至少 50", hits)
    assert why == "ok cut 1" and "「续签需要同时满足以下要求：\n· 成绩要求 WAM 至少 50。」[1]" in text
    assert ground("[1] 如果你没有满足上述任何一项要求", hits) == (None, "fragment")
    # "可以，" right after "答：" answers the question in the title of a taught Q&A or an FAQ.
    pause = hit(4, "hub_faq", url="https://www.monash.edu/x", title="可以休学吗", text="可以休学吗\n答：可以，这叫 intermission（休学）。")
    assert ground("[1] 可以，这叫 intermission（休学）", [pause])[0].startswith("资料原文：\n「可以，这叫 intermission（休学）。」[1]")
    # A question from the passage is not an answer.
    table = hit(5, "article", url="https://mp.weixin.qq.com/s/t", title="交换", text="交换\n多数项目按一学期规划\n最后一学期可以交换吗？")
    assert ground("[1] 多数项目按一学期规划", [table]) == (None, "fragment")


def test_taught_answers_and_the_faq_are_not_mixed_with_guide_pages():
    qa = hit(1, "qa", "https://www.monash.edu/exams/supplementary", "挂了一门有补考吗",
             "问：挂了一门有补考吗\n答：45 到 49 分自动有补考，不用申请也不能申请。")
    old = hit(2, "hub_guide", "https://www.monash.edu.my/business/faq", "商学院 FAQ",
              "商学院 FAQ\n如果你符合补考的资格要求，你必须选择参加考核。")
    assert not rag.australian(qa)
    text, why = ground("[1] 45 到 49 分自动有补考，不用申请也不能申请\n[2] 如果你符合补考的资格要求，你必须选择参加考核", [qa, old])
    assert why == "ok cut 1" and "必须选择" not in text
    assert ground("[2] 如果你符合补考的资格要求，你必须选择参加考核", [qa, old])[1] == "ok"


def test_a_malaysia_page_is_kept_next_to_the_hub_faq_but_not_next_to_a_taught_answer():
    my = hit(1, "hub_guide", "https://www.monash.edu.my/student-services/international-students/during-your-studies", "During Your Studies",
             "During Your Studies\n非医疗原因休学的，休学期间必须注销 Student Pass 并离开马来西亚。")
    faq = hit(2, "hub_faq", "https://www.monash.edu/students/admin/enrolments/change/intermission", "可以休学一个学期吗？",
              "可以休学一个学期吗？\n答：可以，这叫 intermission（休学）。")
    qa = hit(3, "qa", None, "休学会影响学生签证吗", "问：休学会影响学生签证吗\n答：先联系 ISP Helpdesk 再申请休学。")
    text, why = ground("[2] 可以，这叫 intermission（休学）\n[1] 非医疗原因休学的，休学期间必须注销 Student Pass 并离开马来西亚", [my, faq])
    assert why == "ok" and "注销 Student Pass" in text
    text, why = ground("[3] 先联系 ISP Helpdesk 再申请休学\n[1] 非医疗原因休学的，休学期间必须注销 Student Pass 并离开马来西亚", [my, faq, qa])
    assert why == "ok cut 1" and "注销" not in text


def test_a_table_row_or_a_past_year_is_not_sent(monkeypatch):
    finals = hit(1, "hub_guide", "https://www.monash.edu/students/admin/assessments/dates-timetables/finals", "期末考核日期",
                 "期末考核日期\n10 月入学（马来西亚） | OCT-MY-01 | 2025年1月6日 | 2025年2月3日至14日\n"
                 "期末考核期一般在每学期末。\n自 2022 年起改为线上考试。\n2027 年起考试周提前一周。\n"
                 "2025 年 3 月 1 日起实行新规，过渡期到 2026 年 12 月 31 日。")
    monkeypatch.setattr(rag.time, "localtime", lambda *a: time.struct_time((2026, 10, 24, 0, 0, 0, 5, 297, 0)))
    assert ground("[1] 10 月入学（马来西亚） | OCT-MY-01 | 2025年1月6日", [finals]) == (None, "fragment")
    assert ground("[1] 自 2022 年起改为线上考试", [finals]) == (None, "fragment")
    assert ground("[1] 2027 年起考试周提前一周", [finals])[1] == "ok"
    assert ground("[1] 期末考核期一般在每学期末", [finals])[1] == "ok"
    # A rule that started in a past year and still runs is kept.
    assert ground("[1] 2025 年 3 月 1 日起实行新规，过渡期到 2026 年 12 月 31 日", [finals])[1] == "ok"


def test_a_sentence_sending_students_to_ask_mira_is_not_sent():
    page = hit(1, "hub_guide", "https://www.monash.edu.my/sass/faqs", "SASS 常见问题",
               "SASS 常见问题\n通过 AskMira 联系学位课程顾问。\n线上 Ask Mira 提交工单。\n学位课程顾问可以帮你规划选课。")
    assert ground("[1] 通过 AskMira 联系学位课程顾问", [page]) == (None, "fragment")
    assert ground("[1] 线上 Ask Mira 提交工单", [page]) == (None, "fragment")
    assert ground("[1] 学位课程顾问可以帮你规划选课", [page])[1] == "ok"


def test_an_article_sentence_stops_at_a_checklist_mark_or_a_section_number():
    art = hit(1, "article", "https://mp.weixin.qq.com/s/v", "续签", "续签\n可以继续看《交换指南》\n10｜最后把重点压缩成一张清单\n"
              "✓ 最早可提前约 3 个月提交续签\n✓ Coursework：WAM 至少 50")
    text, why = ground("[1] 最早可提前约 3 个月提交续签", [art])
    assert why == "ok" and text.startswith("资料原文：\n「最早可提前约 3 个月提交续签」[1]\n")


def test_an_article_sentence_broken_over_lines_is_sent_whole():
    art = hit(1, "article", "https://mp.weixin.qq.com/s/x", "交换", "交换\n多数项目按一学期\n算。一学期通常对应\n18–24\n个\nMonash\n学分。\n下一段")
    text, why = ground("[1] 一学期通常对应", [art])
    assert why == "ok" and text.startswith("资料原文：\n「一学期通常对应18–24个Monash学分。」[1]\n")
    assert ground("[1] 多数项目按一学期", [art])[0].startswith("资料原文：\n「多数项目按一学期算。」[1]\n")


def test_what_is_about_australia_comes_last_under_its_own_heading():
    au = hit(1, "hub_guide", url="https://www.monash.edu/students/admin/change-documents", title="医疗证明",
             text="医疗证明\n如果你在校园内，你可以在大学健康服务处预约医疗证明。")
    oshc = hit(2, "hub_guide", url="https://www.monash.edu/oshc", title="保险", text="保险\n对于不持学生签证的海外访客，我们强烈建议自行购买在澳期间的个人医疗保险。")
    my = hit(3, "hub_guide", url="https://www.monash.edu.my/health", title="健康", text="健康\n校内诊所可以开具医疗证明。")
    policy = hit(4, "hub_guide", url="https://www.monash.edu/policy-bank/x", title="政策", text="政策\n特殊考虑要在截止后两个工作日内申请。")
    assert rag.australian(au) and not rag.australian(my) and not rag.australian(policy)
    au_heading = rag.HEADINGS["au"]
    # Only Australia: the heading says so, and so does the source line.
    text, why = ground("[1] 如果你在校园内，你可以在大学健康服务处预约医疗证明", [au, oshc, my, policy])
    assert why == "ok" and text.startswith(f"资料原文：\n{au_heading}\n「如果你在校园内") and "（澳洲校区页面，马来西亚校区可能不同）" in text
    # Both: Malaysia first, then Australia under its heading, whatever order the model wrote them in.
    text, why = ground("[1] 如果你在校园内，你可以在大学健康服务处预约医疗证明\n[3] 校内诊所可以开具医疗证明\n[4] 特殊考虑要在截止后两个工作日内申请",
                       [au, oshc, my, policy])
    assert why == "ok"
    assert text.index(rag.HEADINGS["my"]) < text.index("校内诊所") < text.index(rag.HEADINGS["all"]) < text.index("特殊考虑") \
        < text.index(au_heading) < text.index("大学健康服务处")
    # A sentence about Australia on any page goes under the Australian heading.
    text, why = ground("[2] 我们强烈建议自行购买在澳期间的个人医疗保险", [au, oshc, my])
    assert why == "ok" and au_heading in text
    assert "澳洲校区" in rag.messages("q", [au, my])[1]["content"]
    # No heading when nothing is about Australia.
    text, why = ground("[4] 特殊考虑要在截止后两个工作日内申请", [au, oshc, my, policy])
    assert why == "ok" and "：\n「" in text and not any(h in text for h in rag.HEADINGS.values())
    # "在澳洲以外的校区" is about this campus.
    abroad = hit(5, "hub_guide", url="https://www.monash.edu.my/hurdles", title="Hurdle",
                 text="Hurdle\n在澳洲以外的校区（比如马来西亚），hurdle 规则相同。\nStudents outside Australia follow the same rule.")
    for quote in ("在澳洲以外的校区（比如马来西亚），hurdle 规则相同", "Students outside Australia follow the same rule"):
        text, why = ground(f"[1] {quote}", [abroad])
        assert why == "ok" and au_heading not in text
    # Words only the Australian campuses use count as Australian, even in the Hub's FAQ.
    faq = hit(6, "hub_faq", url="https://www.monash.edu/students/admin/enrolments/change/intermission", title="可以休学一个学期吗？",
              text="可以休学一个学期吗？\n答：可以，这叫 intermission（休学）。\n持学生签证的国际学生要在申请前先确认对签证的影响，因为休学会改变你的 CoE。\n"
                   "OSHC 要一直有效。\nCOE 和 coe 不是这个词。")
    text, why = ground("[1] 可以，这叫 intermission（休学）\n[1] 持学生签证的国际学生要在申请前先确认对签证的影响，因为休学会改变你的 CoE", [faq])
    assert why == "ok" and text.index("intermission") < text.index(au_heading) < text.index("CoE")
    assert au_heading in ground("[1] OSHC 要一直有效", [faq])[0]
    assert au_heading not in ground("[1] COE 和 coe 不是这个词", [faq])[0]

def test_ground_drops_a_reply_with_no_quote_or_no_answer():
    hits = [hit(1)]
    assert ground("签证可以在网上续签。", hits) == (None, "uncited")
    assert ground("这个我不确定。", hits) == (None, "unsure")
    assert ground("这个我不确定[1]。", hits) == (None, "unsure")
    assert ground("", hits) == (None, "unsure")


class FakeLLM:
    def __init__(self):
        self.reply = "[1] 签证到期前三个月在 EMGS 网站提交续签申请"
        self.delay = 0.0
        self.status = 200
        self.requests = []

    def app(self):
        async def completions(request):
            body = await request.json()
            self.requests.append((request.headers.get("Authorization"), body))
            await asyncio.sleep(self.delay)
            if self.status != 200:
                return web.json_response({"error": {"message": "rate limited"}}, status=self.status)
            return web.json_response({"choices": [{"message": {"content": self.reply}}],
                                      "usage": {"prompt_tokens": 300, "completion_tokens": 40}})
        app = web.Application()
        app.router.add_post("/v1/chat/completions", completions)
        return app


@pytest.fixture
def kb(tmp_path, monkeypatch):
    async def no_hub(http, q, **kw):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub.guides, "refresh_soon", lambda http: None)
    monkeypatch.setattr(config, "LLM_KEY", "test-key")
    kb = KB(tmp_path / "kb.sqlite")
    kb.add_qa("宿舍怎么申请", "去 Monash Residence 官网申请住宿。")
    Chunks(kb).sync("hub_faq", [Doc("hub_faq", "visa", 0, VISA_URL, "学生签证怎么续签",
                                    "答：签证到期前三个月在 EMGS 网站提交续签申请，带护照。")])
    return kb


def run(kb, llm_server, steps, monkeypatch):
    """Run `steps(brain)` with a Brain whose RAG answer talks to the fake model."""
    async def go():
        async with TestServer(llm_server.app()) as server:
            monkeypatch.setattr(config, "LLM_BASE", f"http://127.0.0.1:{server.port}/v1")
            async with aiohttp.ClientSession() as http:
                brain = Brain(kb, http, {ADMIN}, Rag(kb, http, Retriever(kb)))
                return await steps(brain)
    return asyncio.run(go())


def test_the_passage_search_runs_while_the_rules_are_still_looking(kb, monkeypatch):
    # With a reranker the search takes most of a second; after the rules it left the model too little of the
    # 4 s budget, so it starts first and the rules' Hub lookup hides it.
    order = []
    search, rules = Retriever.search, Brain._rules

    def slow_search(self, question, *a, **kw):
        order.append("search")
        return search(self, question, *a, **kw)

    async def slow_rules(self, question):
        await asyncio.sleep(0.2)
        order.append("rules done")
        return await rules(self, question)
    monkeypatch.setattr(Retriever, "search", slow_search)
    monkeypatch.setattr(Brain, "_rules", slow_rules)

    async def steps(b):
        return await b.handle(USER, "学生签证怎么续签")
    outs = run(kb, FakeLLM(), steps, monkeypatch)
    assert order == ["search", "rules done"]          # one search, started before the rules finished
    assert "EMGS" in outs[0].text


def test_a_question_the_rules_miss_is_answered_from_the_passages_with_sources(kb, monkeypatch):
    fake = FakeLLM()

    async def steps(b):
        return await b.handle(USER, "学生签证怎么续签"), b.kb.db.execute("SELECT route, detail FROM log").fetchone()
    outs, (route, detail) = run(kb, fake, steps, monkeypatch)
    assert [o.to for o in outs] == [USER]           # nothing forwarded to the owner
    text = outs[0].text
    assert text.startswith("资料原文：\n「签证到期前三个月在 EMGS 网站提交续签申请，带护照。」[1]\n\n参考：\n"
                           "[1] 官方 FAQ：学生签证怎么续签\n" + VISA_URL)
    assert NOTE in text and config.HUB_SITE in text
    assert route == "rag" and detail.startswith("chunks ") and " ok 340t " in detail
    auth, body = fake.requests[0]
    assert auth == "Bearer test-key" and body["model"] == "glm-4-flash" and body["temperature"] == 0
    assert "[1] 官方 FAQ《学生签证怎么续签》" in body["messages"][1]["content"]


def test_the_hub_links_go_under_the_sources_even_when_a_quote_has_a_link(kb, monkeypatch):
    Chunks(kb).sync("hub_faq", [Doc("hub_faq", "fees", 0, "https://www.monash.edu.my/fees", "学费怎么交",
                                    "答：学费在 https://www.monash.edu.my/pay 网上缴纳。")])
    fake = FakeLLM()
    fake.reply = "[1] 学费在 https://www.monash.edu.my/pay 网上缴纳"
    monkeypatch.setattr(hub.guides, "link", lambda url: f"{config.HUB_SITE}/guides/x?u={url[-3:]}")

    async def steps(b):
        return await b.answer("学费怎么交")
    reply, route, _ = run(kb, fake, steps, monkeypatch)
    quoted, sources = reply.split("\n\n参考：\n")
    assert route == "rag" and "📘" not in quoted and "📘" in sources


def test_the_same_question_again_comes_from_the_cache(kb, monkeypatch):
    fake = FakeLLM()

    async def steps(b):
        first = await b.answer("学生签证怎么续签？")
        second = await b.answer("学生签证 怎么续签")
        return first, second
    first, second = run(kb, fake, steps, monkeypatch)
    assert len(fake.requests) == 1
    # Only the Hub search link at the end differs: it is built from the question as typed.
    assert second[0].split("📘")[0] == first[0].split("📘")[0] and second[2].endswith(" cached")


def test_cached_quote_keeps_the_unit_source_when_the_code_is_only_in_passage_metadata(kb, monkeypatch):
    source = hit(1, url="https://example.test/assessment-a", title="作业说明",
                 text="课程代码为 FIT2004。项目有两份，需通过学校平台提交。")
    unrelated = hit(2, url="https://example.test/FIT1008", title="作业说明",
                    text="作业需要通过学校平台上传。")
    question = "FIT2004 作业如何提交"
    calls = []

    async def chat(*args, **kwargs):
        calls.append(True)
        return llm.Reply("[1] 项目有两份，需通过学校平台提交。", 0, 0, 0)

    async def ask(http, question):
        return hub.HubAnswer("strong", "FIT2004｜6 学分", "handbook_overview")

    monkeypatch.setattr(llm, "chat", chat)
    monkeypatch.setattr(hub, "ask", ask)
    monkeypatch.setattr(Retriever, "search", lambda *args: [source, unrelated])
    # Simulate the previous release's table before starting the bot.
    kb.db.execute("CREATE TABLE rag_cache (key TEXT PRIMARY KEY, answer TEXT, detail TEXT, created_at REAL)")
    instance = Rag(kb, None, Retriever(kb, None), retry=False)
    brain = Brain(kb, http=None, admins=set(), rag=instance)

    async def check():
        first = await brain.answer(question)
        cached = await instance.answer(question, timeout=1)
        second = await brain.answer(question)
        return first, cached, second

    first, cached, second = asyncio.run(check())
    assert first[1] == second[1] == "rag"
    assert cached.cited_hits == [source]
    assert "FIT2004" not in first[0]
    assert first[0] == second[0] and second[2].endswith(" cached")
    assert len(calls) == 1


def test_passage_search_failure_does_not_override_a_rule_answer(kb, monkeypatch):
    def broken_search(*args):
        raise RuntimeError("retriever unavailable")

    async def ask(http, question):
        return hub.HubAnswer("medium", "续签需要护照", "official_faq")

    monkeypatch.setattr(Retriever, "search", broken_search)
    monkeypatch.setattr(hub, "ask", ask)
    instance = Rag(kb, None, Retriever(kb, None), retry=False)
    brain = Brain(kb, http=None, admins=set(), rag=instance)
    reply, route, detail = asyncio.run(brain.answer("签证续签需要哪些材料"))
    assert route == "hub" and "续签需要护照" in reply and "search error" in detail


def test_an_answer_cached_before_the_prompt_changed_is_not_reused(kb, monkeypatch):
    fake = FakeLLM()

    async def steps(b):
        await b.answer("学生签证怎么续签")
        monkeypatch.setattr(rag, "SYSTEM", rag.SYSTEM + "\n6. 新规则。")
        return await b.answer("学生签证怎么续签")
    reply, route, detail = run(kb, fake, steps, monkeypatch)
    assert len(fake.requests) == 2 and not detail.endswith("cached")


def test_a_slow_model_falls_back_to_the_rules_and_fills_the_cache_for_next_time(kb, monkeypatch):
    fake = FakeLLM()
    fake.delay = 0.6
    monkeypatch.setattr(config, "LLM_TIMEOUT", 0.2)

    async def steps(b):
        outs = await b.handle(USER, "学生签证怎么续签")
        await asyncio.sleep(0.8)            # the call goes on in the background
        later = await b.answer("学生签证怎么续签")
        return outs, later
    outs, later = run(kb, fake, steps, monkeypatch)
    assert {o.to for o in outs} == {USER} and kb.open_pending()      # the usual 待答 forward
    assert "答不上来" in outs[0].text
    detail = kb.db.execute("SELECT detail FROM log WHERE route='miss'").fetchone()[0]
    assert "rag chunks" in detail and "timeout" in detail
    assert later[1] == "rag" and later[2].endswith("cached") and len(fake.requests) == 1


def test_a_reply_in_its_own_words_is_not_shown(kb, monkeypatch):
    fake = FakeLLM()
    fake.reply = "签证一般可以在网上续签，记得早点办。"

    async def steps(b):
        return await b.answer("学生签证怎么续签")
    reply, route, detail = run(kb, fake, steps, monkeypatch)
    assert reply is None and route == "miss" and "uncited" in detail


def test_a_failing_model_is_not_cached(kb, monkeypatch):
    fake = FakeLLM()
    fake.status = 429

    async def steps(b):
        first = await b.answer("学生签证怎么续签")
        fake.status = 200
        second = await b.answer("学生签证怎么续签")
        return first, second
    first, second = run(kb, fake, steps, monkeypatch)
    assert first[0] is None and "error" in first[2]
    assert second[1] == "rag" and len(fake.requests) == 2


def test_a_strong_taught_answer_and_a_unit_question_never_call_the_model(kb, monkeypatch):
    fake = FakeLLM()

    async def steps(b):
        return await b.answer("宿舍怎么申请"), await b.answer("FIT2004 学生签证怎么续签")
    (qa_reply, qa_route, _), (_, unit_route, _) = run(kb, fake, steps, monkeypatch)
    assert qa_route == "qa" and "Monash Residence" in qa_reply
    assert unit_route == "miss" and fake.requests == []


def test_a_weak_rule_answer_on_the_public_account_only_waits_for_the_reply_budget(kb, monkeypatch):
    from wxbot import brain as brain_mod
    kb.add_qa("签证续签要等多久才能拿到新签证", "大约两到四周。")
    fake = FakeLLM()
    fake.delay = 1.0
    monkeypatch.setattr(brain_mod, "MP_BUDGET_S", 0.7)

    async def steps(b):
        return await b.answer("签证续签", brain_mod.MP_BUDGET_S), await b.answer("签证续签")
    (mp_reply, mp_route, mp_detail), (reply, route, _) = run(kb, fake, steps, monkeypatch)
    # The model had no time to check the guess, so the owner gets the question instead of "你问的是不是…".
    assert mp_route == "miss" and mp_reply is None and "(weak)" in mp_detail and "timeout" in mp_detail
    assert route == "rag"                   # elsewhere it may wait for the model (and the cache has it now)


def test_a_weak_rule_answer_is_withheld_when_the_model_finds_no_answer_in_the_passages(kb, monkeypatch):
    kb.add_qa("签证续签要等多久才能拿到新签证", "大约两到四周。")
    fake = FakeLLM()
    fake.reply = "这个我不确定。"

    async def steps(b):
        outs = await b.handle(USER, "签证续签")
        again = await b.answer("签证续签")          # from the cache: still withheld
        fake.status = 500
        failing = await b.answer("签证续签 要多久")    # a failing model checked nothing: still withheld
        return outs, again, failing
    outs, again, failing = run(kb, fake, steps, monkeypatch)
    assert {o.to for o in outs} == {USER} and kb.open_pending() and "答不上来" in outs[0].text   # the usual 待答
    route, detail = kb.db.execute("SELECT route, detail FROM log").fetchone()
    assert route == "miss" and "(weak)" in detail and "unsure" in detail
    assert again[0] is None and again[2].endswith("cached")
    assert failing[0] is None and failing[1] == "miss" and "error" in failing[2]


def test_a_rate_limited_model_sends_no_guess_but_a_fair_rule_answer_still_goes_out(kb, monkeypatch):
    site = config.HUB_SITE
    answers = {
        "马莫和诺丁汉哪个好": hub.HubAnswer("weak", f"Monash Hub 里找到这些相关的官方页面：\n📘 {site}/guides/a",
                                     "official_search"),
        "签证材料有哪些": hub.HubAnswer("medium", "签证要护照、录取信和体检报告。", "official_faq"),
    }

    async def fake_hub(http, q, **kw):
        return answers.get(q)
    monkeypatch.setattr(hub, "ask", fake_hub)
    kb.add_qa("签证续签要等多久才能拿到新签证", "大约两到四周。")
    fake = FakeLLM()
    fake.status = 429

    async def steps(b):
        return [await b.answer(q) for q in ("签证续签", "马莫和诺丁汉哪个好", "签证材料有哪些")]
    weak_qa, pages, faq = run(kb, fake, steps, monkeypatch)
    assert weak_qa[:2] == (None, "miss") and "(weak)" in weak_qa[2] and "error" in weak_qa[2]
    assert pages[:2] == (None, "miss") and "official_search" in pages[2]
    assert faq[1] == "hub" and "录取信" in faq[0] and "error" in faq[2]


def test_a_reply_with_no_quote_from_the_passages_goes_to_the_owner(kb, monkeypatch):
    kb.add_qa("签证续签要等多久才能拿到新签证", "大约两到四周。")
    fake = FakeLLM()
    fake.reply = "[1] 签证到期后还有 14 天宽限期"

    async def steps(b):
        return await b.handle(USER, "签证续签"), await b.answer("签证续签")
    outs, again = run(kb, fake, steps, monkeypatch)
    assert {o.to for o in outs} == {USER} and kb.open_pending()       # the weak rule answer is withheld too
    assert again[0] is None and " unsupported 340t " in again[2] and again[2].endswith("cached")


def test_llm_chat_strips_thinking_and_sends_extra_fields(monkeypatch):
    fake = FakeLLM()
    fake.reply = "<think>let me see</think>\n[1] 答案"
    monkeypatch.setattr(config, "LLM_KEY", "k")
    monkeypatch.setattr(config, "LLM_EXTRA", '{"reasoning_effort": "none"}')

    async def go():
        async with TestServer(fake.app()) as server:
            monkeypatch.setattr(config, "LLM_BASE", f"http://127.0.0.1:{server.port}/v1")
            async with aiohttp.ClientSession() as http:
                return await llm.chat(http, [{"role": "user", "content": "hi"}], timeout=2)
    reply = asyncio.run(go())
    assert reply.text == "[1] 答案" and reply.prompt_tokens == 300
    assert fake.requests[0][1]["reasoning_effort"] == "none"


def test_make_needs_the_switch_a_key_and_an_index(tmp_path, monkeypatch):
    kb = KB(tmp_path / "kb.sqlite")
    monkeypatch.setattr(config, "RAG", False)
    monkeypatch.setattr(config, "LLM_KEY", "k")
    assert rag.make(kb, None) is None
    assert rag.make(kb, None, force=True) is None            # no index yet
    Chunks(kb).sync("qa", [Doc("qa", "1", 0, None, "q", "问：q\n答：a")])
    monkeypatch.setattr("wxbot.embed.load", lambda name=None: None)
    assert isinstance(rag.make(kb, None, force=True), Rag)
    monkeypatch.setattr(config, "LLM_KEY", "")
    assert rag.make(kb, None, force=True) is None


def test_quotes_that_would_not_fit_one_wechat_reply_are_left_out_not_cut():
    # Four quotes of 180 characters, each from its own page, are well over one reply with the links and
    # the Hub lines under them; WeChat would get the last one cut in the middle of a sentence.
    long = "这是一句很长的官网原文" * 16 + "。"
    hits = [hit(i, "hub_guide", url=f"https://www.monash.edu.my/page-{i}", text=long) for i in range(1, 5)]
    text = rag.render([(i, long) for i in range(1, 5)], hits)
    assert len(text.encode()) + rag.HUB_LINE_BYTES * text.count("\nhttp") <= config.REPLY_BYTES
    assert text.count(f"「{long}」") == text.count("\nhttp") >= 1
    assert "page-1" in text and "page-4" not in text


class TwoReplies(FakeLLM):
    """Answers the first request with `first` and every later one with `self.reply`."""
    def __init__(self, first):
        super().__init__()
        self.first = first

    def app(self):
        async def completions(request):
            body = await request.json()
            self.requests.append((request.headers.get("Authorization"), body))
            content = self.first if len(self.requests) == 1 else self.reply
            return web.json_response({"choices": [{"message": {"content": content}}],
                                      "usage": {"prompt_tokens": 300, "completion_tokens": 40}})
        app = web.Application()
        app.router.add_post("/v1/chat/completions", completions)
        return app


async def _settle():
    from wxbot import tasks
    while tasks._running:
        await asyncio.gather(*list(tasks._running), return_exceptions=True)


def test_dropped_quotes_go_back_to_the_model_once_and_a_good_retry_is_cached(kb, monkeypatch):
    monkeypatch.setattr(config, "RAG_RETRY", True)
    fake = TwoReplies("[1] 签证可以在网上续签，记得早点办")     # not in the passage

    async def steps(b):
        first = await b.answer("学生签证怎么续签")
        await _settle()
        second = await b.answer("学生签证怎么续签")
        return first, second
    first, second = run(kb, fake, steps, monkeypatch)
    # The student who asked first is not kept waiting: the question goes to the owner as before.
    assert first[0] is None and first[1] == "miss" and "unsupported" in first[2]
    # The retry was told what was wrong, and its quotes passed the same check.
    retry = fake.requests[1][1]["messages"]
    assert retry[-2] == {"role": "assistant", "content": "[1] 签证可以在网上续签，记得早点办"}
    assert "资料里找不到这句原文" in retry[-1]["content"]
    assert second[1] == "rag" and second[2].endswith("cached") and "retry after unsupported" in second[2]
    assert len(fake.requests) == 2


def test_a_retry_that_still_fails_changes_nothing(kb, monkeypatch):
    monkeypatch.setattr(config, "RAG_RETRY", True)
    fake = TwoReplies("签证一般可以在网上续签。")              # no quote lines at all
    fake.reply = "[1] 续签要找中介办"

    async def steps(b):
        first = await b.answer("学生签证怎么续签")
        await _settle()
        return first, await b.answer("学生签证怎么续签")
    first, second = run(kb, fake, steps, monkeypatch)
    assert "没有按格式写" in fake.requests[1][1]["messages"][-1]["content"]
    assert second[0] is None and second[2].endswith("cached") and "retry" not in second[2]
    assert len(fake.requests) == 2                          # one retry, not a loop


def test_no_retry_without_a_cache_or_when_switched_off(kb, monkeypatch):
    assert Rag(kb, None, Retriever(kb), cache=False).retry is False
    monkeypatch.setattr(config, "RAG_RETRY", False)
    assert Rag(kb, None, Retriever(kb)).retry is False


def test_rejected_gives_the_reason_for_each_quote():
    hits = [hit(1, text="此流程需要三个工作日。"), hit(2, text="请在 Moodle 上传作业。")]
    got = rag.rejected("[1] 此流程需要三个工作日\n[2] 请在 Moodle 上传作业\n[2] 老师会替你交", hits)
    assert got == [(1, "此流程需要三个工作日", "needs context"), (2, "老师会替你交", "not found")]


def test_rules_from_last_year_survive_new_year(monkeypatch):
    """On 1 January 2027 every quote with 2026 in it was dropped as "past year", the current MPU rule included."""
    monkeypatch.setattr(rag.time, "localtime", lambda *a: time.struct_time((2027, 1, 1, 0, 0, 0, 4, 1, 0)))
    kept = ("2026 年第 2 学期入学起，通识课（MPU）从 4 门变成 6 门。",
            "2026 年 12 月起不用再申请毕业，学校按月自动授予学位。",
            "2026 年第 2 学期入学的国际学生要修 MPU3143 和 MPU3172。",
            "学生证总费用约 RM2,515（2026-12-14 核对）。",
            "雅思总分最低 6.5（2026-11-17 按官网核对）。",
            "班车大约 45 分钟一班，时刻表见 https://example.edu/2024-10/bus.pdf 。")
    dropped = ("2026 年第 2 学期期末考试从 10 月 26 日开始。", "2026 年实际行情是每月 RM900。",
               "2026 年 3 月一起参加迎新的同学请签到。")
    for line in kept + dropped:
        why = ground(f"[1] {line}", [hit(1, "qa", None, "规定", f"规定\n{line}")])[1]
        assert why == ("ok" if line in kept else "fragment"), line


def test_a_list_goes_whole_with_the_line_above_it():
    mpu = hit(1, "qa", None, "MPU 要修哪些", "问：MPU 要修哪些\n答：2026 年第 2 学期入学起，通识课（MPU）从 4 门变成 6 门：\n"
              "· 本地学生：MPU3182、MPU3192、MPU3222。\n· 国际学生：MPU3143、MPU3172、MPU3222。\n另外还要修一门选修。")
    whole = "「2026 年第 2 学期入学起，通识课（MPU）从 4 门变成 6 门：\n· 本地学生：MPU3182、MPU3192、MPU3222。\n· 国际学生：MPU3143、MPU3172、MPU3222。」[1]"
    # The line above the list, an item, or both: the same quote, sent once.
    for reply in ("[1] 2026 年第 2 学期入学起，通识课（MPU）从 4 门变成 6 门：",
                  "[1] 国际学生：MPU3143、MPU3172、MPU3222",
                  "[1] 2026 年第 2 学期入学起，通识课（MPU）从 4 门变成 6 门\n[1] 本地学生：MPU3182、MPU3192、MPU3222\n[1] 国际学生：MPU3143、MPU3172、MPU3222"):
        text, why = ground(reply, [mpu])
        assert why == "ok" and text.startswith("资料原文：\n" + whole + "\n\n参考：") and text.count("「") == 1


def test_a_list_that_may_go_on_in_the_next_chunk_is_not_sent():
    items = "\n".join(f"· 第 {i} 份文件：护照原件和复印件，以及本人签名的申请表格。" for i in range(1, 7))
    long_page = hit(1, "hub_guide", "https://www.monash.edu.my/bank", "开银行账户",
                    "开银行账户\n" + "开户前请先确认你的学生证已经生效，并带齐所有文件。" * 12 + "\n你必须携带以下文件去开设银行账户：\n" + items)
    assert len(long_page.text) - len("开银行账户") - 1 > rag.CHUNK_CHARS - 100
    assert ground("[1] 你必须携带以下文件去开设银行账户：", [long_page]) == (None, "fragment")
    assert ground("[1] 第 2 份文件：护照原件和复印件，以及本人签名的申请表格", [long_page]) == (None, "fragment")
    # A list too long for one reply is not sent either.
    many = hit(2, "qa", None, "要带什么", "问：要带什么\n答：开学报到时要带这些东西：\n" + "\n".join(f"· 文件{i}" for i in range(1, 12)))
    assert ground("[1] 开学报到时要带这些东西：", [many]) == (None, "fragment")


def test_a_table_row_goes_under_the_first_row_of_its_table():
    fees = hit(1, "hub_guide", "https://www.monash.edu.my/fees", "学费",
               "学费\n学位 | 马来西亚学生 | 国际学生\n人类营养学学士 | RM52,800 | RM60,500\n药物科学学士 | RM48,000 | RM55,000")
    text, why = ground("[1] 人类营养学学士 | RM52,800 | RM60,500", [fees])
    assert why == "ok" and "「学位 | 马来西亚学生 | 国际学生\n人类营养学学士 | RM52,800 | RM60,500」[1]" in text
    text, why = ground("[1] 人类营养学学士 | RM52,800 | RM60,500\n[1] 药物科学学士 | RM48,000 | RM55,000", [fees])
    assert why == "ok" and text.count("「") == 1 and "学位 | 马来西亚学生 | 国际学生\n人类营养学学士" in text and "药物科学学士 | RM48,000" in text
    # The first row alone says nothing.
    assert ground("[1] 学位 | 马来西亚学生 | 国际学生", [fees]) == (None, "fragment")


def test_a_hub_card_that_does_not_answer_lets_the_passages_go_first(kb, monkeypatch):
    card = hub.HubAnswer("strong", "🎓 签证指南（2026）\n📖 简介：马来西亚学生签证的总览。", "course_overview")
    unit = hub.HubAnswer("strong", "FIT2004 · 算法与数据结构（2026 Handbook）\n6 学分｜第 2 级", "handbook_overview")

    async def fake_hub(http, q, **kw):
        return unit if "FIT2004" in q else card
    monkeypatch.setattr(hub, "ask", fake_hub)
    fake = FakeLLM()

    async def steps(b):
        return [await b.answer(q) for q in ("学生签证续签在哪里申请", "学生签证续签", "FIT2004 在哪里续签证")]
    where, plain, other_unit = run(kb, fake, steps, monkeypatch)
    # "在哪里" is not on the card: the passages answer.
    assert where[1] == "rag" and "EMGS" in where[0]
    # Nothing beyond the card: the card is the answer and the model is not asked.
    assert plain[1] == "hub" and plain[0].startswith("🎓 签证指南")
    # A unit's card goes out when the passages are about something else.
    assert other_unit[1] == "hub" and other_unit[0].startswith("FIT2004") and "other unit" in other_unit[2]
    assert len(fake.requests) == 2


def test_a_hub_card_is_still_sent_when_the_passages_have_nothing(kb, monkeypatch):
    async def fake_hub(http, q, **kw):
        return hub.HubAnswer("strong", "🎓 签证指南（2026）\n📖 简介：马来西亚学生签证的总览。", "course_overview")
    monkeypatch.setattr(hub, "ask", fake_hub)
    fake = FakeLLM()
    fake.reply = "这个我不确定。"

    async def steps(b):
        return await b.answer("学生签证续签在哪里申请")
    reply, route, detail = run(kb, fake, steps, monkeypatch)
    assert route == "hub" and reply.startswith("🎓 签证指南") and "unsure" in detail


def test_with_pick_by_id_the_model_sees_numbered_sentences_and_its_numbers_become_the_quotes(monkeypatch):
    monkeypatch.setattr(config, "RAG_PICK", "ids")
    hits = [hit(1, "hub_guide", "https://a", "续签", "续签\n续签要在签证到期前三个月提交。审批大约两周。\n"
                                                    "续签需要同时满足以下要求：\n· 成绩要求 WAM 至少 50。\n· 出勤率 80%。"),
            hit(2, "hub_guide", "https://b", "考试", "考试\n入学 | 代码 | 截止\n10 月入学 | OCT-MY-01 | 1 月 6 日")]
    user = rag.messages("签证怎么续签", hits)[1]["content"]
    assert "[1.1] 续签要在签证到期前三个月提交。\n[1.2] 审批大约两周。\n[1.3] 续签需要同时满足以下要求：" in user
    assert "[2.2] 10 月入学 | OCT-MY-01 | 1 月 6 日" in user and rag.messages("x", hits)[0]["content"] == rag.SYSTEM_IDS
    # A list item goes with its header and the other items, a table row with the first row, as for quotes.
    text, why = ground("[1.1]\n[1.4]\n[2.2]", hits)
    assert why == "ok" and text.startswith(
        "资料原文：\n「续签要在签证到期前三个月提交。」[1]\n「续签需要同时满足以下要求：\n· 成绩要求 WAM 至少 50。\n· 出勤率 80%。」[1]\n"
        "「入学 | 代码 | 截止\n10 月入学 | OCT-MY-01 | 1 月 6 日」[2]\n")
    # A number that names no sentence is not found; the model's own words around the numbers are not sent.
    assert ground("[1.9]\n[3.1]", hits) == (None, "unsupported")
    text, why = ground("答案是 [1.2]，另外 [1.7]", hits)
    assert why == "ok cut 1" and "「审批大约两周。」[1]" in text and "答案是" not in text
    assert ground("这个我不确定。", hits) == (None, "unsure")


def test_the_cache_key_changes_with_the_way_sentences_are_picked(kb, monkeypatch):
    r = Rag(kb, None, None, model="m", cache=False)
    hits = [hit(1)]
    quote_key = r._key("签证", hits)
    monkeypatch.setattr(config, "RAG_PICK", "ids")
    assert r._key("签证", hits) != quote_key
    assert "[资料编号.句子编号]" in rag.retry_messages("签证", hits, "[1.5]", "unsupported")[-1]["content"]


def test_a_sentence_that_leans_back_goes_with_the_whole_sentence_before_it():
    grad = hit(1, "hub_guide", "https://a", "毕业常见问题", (
        "毕业常见问题\n3. 毕业证书上会显示哪些信息？\n毕业证书上显示以下信息：\n· 你的官方姓名\n· 大学印章。\n"
        "4. 我需要申请毕业吗？\n是的，你确实需要申请毕业。"))
    mail = hit(2, "hub_guide", "https://b", "学业进度", (
        "学业进度\n如果你有不达标的风险，你将收到一封发送至你 Monash 账户的电子邮件。该电子邮件会告知你被分配风险级别的原因。"))
    hits = [grad, mail]
    text, why = ground("[1] 是的，你确实需要申请毕业。\n[2] 该电子邮件会告知你被分配风险级别的原因。", hits)
    assert why == "ok"
    # The question it answers goes with it, but not the list above the question.
    assert "「我需要申请毕业吗？是的，你确实需要申请毕业。」[1]" in text and "官方姓名" not in text
    assert "「如果你有不达标的风险，你将收到一封发送至你 Monash 账户的电子邮件。该电子邮件会告知你被分配风险级别的原因。」[2]" in text
    # Nothing before it in the passage, or only a heading: still left out.
    lone = hit(3, "hub_guide", "https://c", "说明", "说明\n此流程也适用于休学。")
    assert ground("[1] 此流程也适用于休学。", [lone]) == (None, "fragment")


def test_non_year_numbers_statutes_and_historical_questions_are_not_dropped_as_past_year(monkeypatch):
    monkeypatch.setattr(rag.time, "localtime", lambda *a: time.struct_time((2026, 12, 6, 0, 0, 0, 6, 340, 0)))
    h = hit(1, "article", "https://mp.weixin.qq.com/s/sors", "SORS 上传指南",
            "SORS 上传指南\n文件大小需小于 2000 KB。\n每月提供 RM2000 的生活津贴。\nFIT2004 是二年级核心算法课。\n"
            "根据《2003年高等教育支持法》，符合条件的澳洲公民可申请 CSP。\n"
            "2012年，该教授获得了青年科学家奖。")
    assert ground("[1] 文件大小需小于 2000 KB", [h])[1] == "ok"
    assert ground("[1] 每月提供 RM2000 的生活津贴", [h])[1] == "ok"
    assert ground("[1] FIT2004 是二年级核心算法课", [h])[1] == "ok"
    assert ground("[1] 根据《2003年高等教育支持法》，符合条件的澳洲公民可申请 CSP", [h])[1] == "ok"
    # Past event without historical question is still dropped; asked directly, it is kept.
    assert ground("[1] 2012年，该教授获得了青年科学家奖", [h]) == (None, "fragment")
    assert ground("[1] 2012年，该教授获得了青年科学家奖", [h], question="该教授2012年获得了什么奖？")[1] == "ok"


def test_url_question_mark_semicolon_items_kv_table_and_specific_heading():
    u = hit(1, "qa", None, "无考试课程",
            "问：有没有只有quiz没有final的课？\n答：没考试但有小测的课在这里：https://monashhub.secureview.tech/electives?exam=none")
    text, why = ground("[1] 没考试但有小测的课在这里：https://monashhub.secureview.tech/electives?exam=none", [u])
    assert why == "ok" and "electives?exam=none" in text

    semi = hit(2, "hub_guide", "https://a", "材料清单",
               "材料清单\n请准备以下材料：\n· 护照个人信息页扫描件；\n· 成绩单复印件。")
    text, why = ground("[1] 护照个人信息页扫描件；", [semi])
    assert why == "ok" and "请准备以下材料：" in text and "成绩单复印件" in text

    kv = hit(3, "hub_guide", "https://b", "联系我们",
             "联系我们\n荣誉学位咨询、录取和管理 | 通过 Monash Connect 联系我们")
    text, why = ground("[1] 荣誉学位咨询、录取和管理 | 通过 Monash Connect 联系我们", [kv])
    assert why == "ok" and "Monash Connect" in text

    award = hit(4, "hub_guide", "https://c", "奖项",
                "奖项\nDaniel Dorall 美术奖\n该奖项每年向表现最佳的学生颁发 $3000 奖金。")
    text, why = ground("[1] 该奖项每年向表现最佳的学生颁发 $3000 奖金。", [award])
    assert why == "ok" and "Daniel Dorall 美术奖：该奖项每年向表现最佳的学生颁发 $3000 奖金。" in text


def test_qa_missing_specific_latin_term_defers_to_rag_check(kb, monkeypatch):
    kb.add_qa("可以申请奖学金吗", "学校有多种学术奖学金可以申请。")
    Chunks(kb).sync("hub_guide", [Doc("hub_guide", "sch", 0, "https://www.monash.edu.my/scholarships", "奖学金要求",
                                      "奖学金要求\n申请本科奖学金的最低 CGPA 要求为 3.5。")])
    fake = FakeLLM()
    fake.reply = "[1] 申请本科奖学金的最低 CGPA 要求为 3.5"

    async def steps(b):
        return await b.answer("申请奖学金最低CGPA要求？")
    reply, route, _ = run(kb, fake, steps, monkeypatch)
    assert route == "rag" and "CGPA 要求为 3.5" in reply


def test_wrapped_table_header_and_long_qa_chunk_and_cited_hit_unit_code(kb, monkeypatch):
    tbl = hit(1, "hub_guide", "https://www.monash.edu.my/pharm", "认证",
              "认证\n认证机构 | 授予机构 | 授予日期 | 有效期 | 注册号 /\n认证代码\n"
              "马来西亚资格局 (MQA) | 马来西亚政府 | 2023年2月7日 | 2028年2月6日 | MQA/PSA16429")
    text, why = ground("[1] 马来西亚资格局 (MQA) | 马来西亚政府 | 2023年2月7日 | 2028年2月6日 | MQA/PSA16429", [tbl])
    assert why == "ok" and "认证机构 | 授予机构" in text and "MQA/PSA16429" in text

    long_qa = hit(2, "qa", None, "MPU", "问：" + "本地生MPU / " * 80 + "\n答：2026年第2学期入学需修MPU3182与MPU3192。")
    assert "MPU3182与MPU3192" in rag.messages("本地生MPU", [long_qa])[1]["content"]

    Chunks(kb).sync("hub_guide", [Doc("hub_guide", "law", 0, "https://www.monash.edu/law/honours", "荣誉学位论文",
                                      "荣誉学位论文\nLAW4327 - 荣誉学位论文。\n在荣誉学位论文研究课程中，需撰写一篇8000-10000字的学位论文。")])
    unit_card = hub.HubAnswer("strong", "LAW4327 · 荣誉学位论文（2026 Handbook）\n12 学分", "handbook_overview")

    async def fake_hub(http, q, **kw):
        return unit_card
    monkeypatch.setattr(hub, "ask", fake_hub)
    fake = FakeLLM()
    fake.reply = "[1] 在荣誉学位论文研究课程中，需撰写一篇8000-10000字的学位论文"

    async def steps(b):
        return await b.answer("LAW4327论文要写多少字？")
    reply, route, _ = run(kb, fake, steps, monkeypatch)
    assert route == "rag" and "8000-10000字" in reply


def test_low_ranked_qa_does_not_drop_top_ranked_official_guide_quote():
    guide = hit(1, "hub_guide", "https://www.monash.edu.my/it/authcate", "激活账号", "激活账号\n请访问账户激活门户激活 authcate 账号。")
    guide.rerank = 0.96
    qa = hit(2, "qa", None, "选课系统在哪", "问：选课系统在哪\n答：选课在 WES 系统操作。")
    qa.rerank = 0.12
    text, why = ground("[1] 请访问账户激活门户激活 authcate 账号\n[2] 选课在 WES 系统操作", [guide, qa])
    assert why == "ok" and "激活 authcate 账号" in text


def test_qa_missing_specific_cn_topic_word_defers_to_rag_check(kb, monkeypatch):
    kb.add_qa("毕业典礼怎么报名", "请通过毕业典礼门户网站在线报名参加。")
    Chunks(kb).sync("hub_guide", [Doc("hub_guide", "grad-hotel", 0, "https://www.monash.edu.my/grad/hotel", "毕业典礼住宿",
                                      "毕业典礼住宿\n毕业生预订双威合作酒店可享受 20% 住宿折扣。")])
    fake = FakeLLM()
    fake.reply = "[1] 毕业生预订双威合作酒店可享受 20% 住宿折扣"

    async def steps(b):
        return await b.answer("毕业典礼住宿折扣是多少？")
    reply, route, _ = run(kb, fake, steps, monkeypatch)
    assert route == "rag" and "20% 住宿折扣" in reply


def test_round4_filters_long_list_other_prefix_effective_dates_and_close_rerank(monkeypatch):
    monkeypatch.setattr(rag.time, "localtime", lambda *a: time.struct_time((2026, 12, 7, 0, 0, 0, 0, 341, 0)))
    # 1. A ~620-char taught Q&A list passes MAX_BLOCK=900.
    long_items = "\n".join(
        f"· 第{i}项要求：请在开课前提交完整的选课表格、官方成绩单、护照复印件与学院导师签字确认文件，并妥善保留回执凭证。"
        for i in range(1, 10)
    )
    long_list = hit(1, "qa", None, "MPU", f"问：MPU\n答：2026 年第 2 学期入学起，通识课要求如下：\n{long_items}")
    assert 500 < len(long_items) < 900
    assert ground("[1] 2026 年第 2 学期入学起，通识课要求如下：", [long_list])[1] == "ok"

    # 2. "其他..." does not trigger _LEANS_BACK, while bare "其..." still does.
    other = hit(2, "hub_guide", "https://www.monash.edu.my/nh", "NH",
                "NH\n其他考核加起来 45 分以上：记 NH（Hurdle Fail），分数定为 45。")
    lone_qi = hit(2, "hub_guide", "https://www.monash.edu.my/nh", "说明", "说明\n其具体流程如下。")
    assert ground("[1] 其他考核加起来 45 分以上：记 NH（Hurdle Fail），分数定为 45。", [other])[1] == "ok"
    assert ground("[1] 其具体流程如下。", [lone_qi]) == (None, "fragment")

    # 3. Full effective dates, cohort rules, and "哪一年" questions are not dropped as past year.
    dates = hit(3, "hub_guide", "https://www.monash.edu.my/rules", "政策",
                "政策\n从2025年3月1日起，新课程中将不再使用分数及格门槛。\n"
                "B2027（2023年入学起）需要修满 192 学分。\n"
                "*本科入学要求是为2024年开始攻读MUFY课程的学生发布的。")
    assert ground("[1] 从2025年3月1日起，新课程中将不再使用分数及格门槛。", [dates])[1] == "ok"
    assert ground("[1] B2027（2023年入学起）需要修满 192 学分。", [dates])[1] == "ok"
    assert ground("[1] *本科入学要求是为2024年开始攻读MUFY课程的学生发布的。", [dates],
                  question="MUFY 课程的入学要求是给哪一年开始的学生的？")[1] == "ok"

    # 4. Close rerank scores keep Malaysia guide alongside QA, while still suppressing AU guide unless asked.
    qa = hit(4, "qa", None, "学费怎么交", "问：学费怎么交\n答：线上支持 Visa / Mastercard 支付。")
    qa.rerank = 0.98
    my_guide = hit(5, "hub_guide", "https://www.monash.edu.my/fees/pay", "缴费步骤",
                   "缴费步骤\n在 WES 点击 Online Payment 后选择信用卡支付。")
    my_guide.rerank = 0.95
    au_guide = hit(6, "hub_guide", "https://www.monash.edu/fees/pay", "AU Fees",
                   "AU Fees\n澳洲校区可通过 BPAY 缴纳学费。")
    au_guide.rerank = 0.95
    text, why = ground("[1] 线上支持 Visa / Mastercard 支付\n[2] 在 WES 点击 Online Payment 后选择信用卡支付", [qa, my_guide])
    assert why == "ok" and "Online Payment" in text
    text_au, why_au = ground("[1] 线上支持 Visa / Mastercard 支付\n[2] 澳洲校区可通过 BPAY 缴纳学费", [qa, au_guide],
                             question="学费怎么交？")
    assert why_au == "ok cut 1" and "BPAY" not in text_au
    text_au_q, why_au_q = ground("[1] 线上支持 Visa / Mastercard 支付\n[2] 澳洲校区可通过 BPAY 缴纳学费", [qa, au_guide],
                                 question="澳洲校区学费怎么交？")
    assert why_au_q == "ok" and "BPAY" in text_au_q


def test_official_search_with_unit_code_and_honours_card_defer_to_rag(kb, monkeypatch):
    Chunks(kb).sync("hub_guide", [Doc("hub_guide", "mpu", 0, "https://www.monash.edu.my/mpu", "MPU 选课",
                                      "MPU 选课\n马来西亚本地学生修 MPU2183 时需选修指定通识课。")])

    async def fake_hub(http, q, **kw):
        return hub.HubAnswer("medium", "Monash Hub 里找到这些相关的官方页面：\n1. 新生选课", "official_search")
    monkeypatch.setattr(hub, "ask", fake_hub)
    fake = FakeLLM()
    fake.reply = "[1] 马来西亚本地学生修 MPU2183 时需选修指定通识课"

    async def steps(b):
        return await b.answer("马来西亚本地学生修 MPU2183 要选哪门课？")
    reply, route, _ = run(kb, fake, steps, monkeypatch)
    assert route == "rag" and "MPU2183" in reply


def test_colon_table_block_wide_curated_margin_and_sync_retry(kb, monkeypatch):
    # 1. Colon intro immediately followed by table rows passes as one block.
    tbl = hit(1, "hub_guide", "https://www.monash.edu.my/exam", "考试快捷键",
              "考试快捷键\n右键复制文本不生效，请改用以下键盘快捷键：\n复制 | Ctrl + C | 命令 + C\n粘贴 | Ctrl + V | 命令 + V")
    text, why = ground("[1] 右键复制文本不生效，请改用以下键盘快捷键：", [tbl])
    assert why == "ok" and "Ctrl + C" in text and "Ctrl + V" in text

    # 2. High-relevance Malaysia guide (>=0.50 and within 0.35 of QA) is kept alongside QA; noisy (<0.50) dropped.
    qa = hit(2, "qa", None, "病假证明", "问：病假证明\n答：在马来西亚看病要找当地注册医生开证明。")
    qa.rerank = 0.97
    good_guide = hit(3, "hub_guide", "https://www.monash.edu.my/health", "医疗证明",
                     "医疗证明\n可使用 Monash Health Professional Report 表格。")
    good_guide.rerank = 0.85
    noisy_guide = hit(4, "hub_guide", "https://www.monash.edu.my/other", "其他说明",
                      "其他说明\n校园咖啡厅周一至周五开放。")
    noisy_guide.rerank = 0.35
    text_g, why_g = ground("[1] 在马来西亚看病要找当地注册医生开证明\n[2] 可使用 Monash Health Professional Report 表格",
                           [qa, good_guide])
    assert why_g == "ok" and "Health Professional Report" in text_g
    text_n, why_n = ground("[1] 在马来西亚看病要找当地注册医生开证明\n[2] 校园咖啡厅周一至周五开放", [qa, noisy_guide])
    assert why_n == "ok cut 1" and "咖啡厅" not in text_n

    # 3. In-budget sync retry recovers on the very first ask when WXBOT_RAG_SYNC_RETRY=1.
    monkeypatch.setattr(config, "RAG_SYNC_RETRY", True)
    fake = TwoReplies("[1] 签证可以在网上续签，记得早点办")
    fake.reply = "[1] 在 EMGS 网站提交续签申请"

    async def steps(b):
        return await b.answer("学生签证怎么续签")
    reply, route, detail = run(kb, fake, steps, monkeypatch)
    assert route == "rag" and "EMGS" in reply and "sync-retry after unsupported" in detail
    assert len(fake.requests) == 2


def test_default_synonyms_keep_campuses_apart():
    from wxbot.retrieve import DEFAULT_SYNONYMS
    words = {w.lower() for group in DEFAULT_SYNONYMS for w in group}
    # Australia-only names must not become synonyms of general words (AGENTS.md: keep campuses separate).
    assert not words & {"oshc", "coe", "esos", "centrelink", "hecs-help", "fee-help", "os-help"}


def test_rag_pack_hits_deduplicates_and_enforces_prompt_budget_safety_margin(kb, monkeypatch):
    # 1. Duplicate passages are dropped and budget_chars enforces a 10% safety margin atomically.
    h1 = hit(1, "qa", None, "续签材料", "答：续签需要提供有效护照和成绩单。")
    h_dup = hit(2, "hub_guide", "https://www.monash.edu.my/visa", "续签材料", "答：续签需要提供 有效护照和成绩单。")
    h3 = hit(3, "hub_guide", "https://www.monash.edu.my/fees", "续签费用", "续签费用需在 EMGS 门户在线缴纳，" + "详细说明。" * 40)
    base_len = len(rag.system()) + len("问题：续签要准备什么\n\n资料：") + len("[1] 问答 #1：续签材料\n答：续签需要提供有效护照和成绩单。") + 60
    budget = int(base_len / 0.9) + 10
    kept, omitted = rag.pack_hits("续签要准备什么", [h1, h_dup, h3], budget_chars=budget)
    assert [h.id for h in kept] == [1]
    assert omitted == [(2, "duplicate"), (3, "budget_exceeded")]

    # Tight budget still preserves at least the top-ranked unique passage.
    kept_min, omitted_min = rag.pack_hits("续签要准备什么", [h1, h3], budget_chars=100)
    assert [h.id for h in kept_min] == [1]
    assert omitted_min == [(3, "budget_exceeded")]

    # 2. End-to-end Rag._generate uses kept passage indices and records omitted reasons in detail.
    Chunks(kb).sync("hub_guide", [
        Doc("hub_guide", "g1", 0, "https://www.monash.edu.my/a", "签证续签",
            "签证续签\n什么时候申请续签：提前三个月在 EMGS 提交续签申请。"),
        Doc("hub_guide", "g2", 0, "https://www.monash.edu.my/b", "续签申请补充",
            "续签申请补充\n什么时候申请续签补充材料：" + "补充条款说明内容。" * 25),
    ])
    monkeypatch.setattr(config, "RAG_PROMPT_BUDGET", budget)
    fake = FakeLLM()
    fake.reply = "[1] 什么时候申请续签：提前三个月在 EMGS 提交续签申请"

    async def steps(b):
        return await b.answer("什么时候申请续签")

    reply, route, detail = run(kb, fake, steps, monkeypatch)
    assert route == "rag" and "EMGS" in reply
    assert "omitted=" in detail and "(budget_exceeded)" in detail
    assert len(fake.requests) == 1
    assert "补充条款说明内容" not in fake.requests[0][1]["messages"][1]["content"]


def test_rag_sentence_and_parse_delegate_to_quotegate():
    assert rag._parse("[1] 「先在 EMGS 提交申请。」[1]\n[2] 见详情") == [(1, "先在 EMGS 提交申请。"), (2, "见详情")]
    h = hit(1, "qa", "https://www.monash.edu.my/visa", "签证怎么续", "签证怎么续\n答：可以，提前三个月在 EMGS 申请。")
    span = rag.sentence("提前三个月", h)
    assert span is not None and h.text[span[0]:span[1]] == "答：可以，提前三个月在 EMGS 申请。"


def test_intact_list_on_long_guide_chunk_passes_when_next_chunk_does_not_continue(kb):
    items = "\n".join(f"· 第 {i} 份文件：护照原件和复印件，以及本人签名的申请表格。" for i in range(1, 7))
    body = "开银行账户\n" + "开户前请先确认你的学生证已经生效，并带齐所有文件。" * 12 + "\n你必须携带以下文件去开设银行账户：\n" + items
    assert len(body) - len("开银行账户") - 1 > rag.CHUNK_CHARS - 100

    # When next_text is empty (end of page) or starts a new section / numbered heading / footnote, keep the list.
    for nxt in (
        "",
        "开银行账户\n责任：\n委员会将：\n· 确保符合规定。",
        "开银行账户\n2. 费用说明\n一般免收开户手续费。",
        "开银行账户\n* 注释：以上材料需提供英文版。",
    ):
        h = hit(1, "hub_guide", "https://www.monash.edu.my/bank", "开银行账户", body)
        h.next_text = nxt
        text, why = ground("[1] 你必须携带以下文件去开设银行账户：", [h])
        assert why == "ok" and "第 6 份文件" in text

    # When the next chunk repeats the intro (split_guide) or continues with list items / overlap, still drop.
    for cont in (
        "开银行账户\n办理流程\n你必须携带以下文件去开设银行账户：\n· 第 7 份文件：住址证明。",
        "开银行账户\n· 第 7 份文件：住址证明。",
        "开银行账户\n以及本人签名的申请表格。\n· 第 7 份文件：住址证明。",
    ):
        h = hit(1, "hub_guide", "https://www.monash.edu.my/bank", "开银行账户", body)
        h.next_text = cont
        assert ground("[1] 你必须携带以下文件去开设银行账户：", [h]) == (None, "fragment")

    # Retriever populates Hit.next_text with part+1's text and "" for the final part.
    part1 = "开银行账户\n办理流程\n一般需要三个工作日。"
    Chunks(kb).sync("hub_guide", [
        Doc("hub_guide", "bank", 0, "https://www.monash.edu.my/bank", "开银行账户", body),
        Doc("hub_guide", "bank", 1, "https://www.monash.edu.my/bank", "开银行账户", part1),
    ])
    hits = Retriever(kb).search("开银行账户 办理流程 文件", limit=5)
    by_part = {0 if h.text == body else 1: h for h in hits if h.ref_id == "bank"}
    assert by_part[0].next_text == part1
    assert by_part[1].next_text == ""


def test_rag_prompts_include_out_of_scope_abstention_guidance():
    for prompt in (rag.SYSTEM, rag.SYSTEM_IDS):
        assert "以下情况资料里没有答案，必须直接回答「这个我不确定」" in prompt
        assert "查个人实时进度" in prompt
        assert "缺少上下文的追问" in prompt


def test_curated_suppression_normalizes_uncalibrated_raw_logits():
    qa = hit(1, "qa", None, "病假证明", "问：病假证明\n答：在马来西亚看病要找当地注册医生开证明。")
    qa.rerank = -2.0
    qa.rerank_prob = False
    good_guide = hit(2, "hub_guide", "https://www.monash.edu.my/health", "医疗证明",
                     "医疗证明\n可使用 Monash Health Professional Report 表格。")
    good_guide.rerank = 4.0
    good_guide.rerank_prob = False
    text, why = ground("[1] 在马来西亚看病要找当地注册医生开证明\n[2] 可使用 Monash Health Professional Report 表格",
                       [qa, good_guide])
    assert why == "ok" and "Health Professional Report" in text

    qa_strong = hit(3, "qa", None, "病假证明", "问：病假证明\n答：在马来西亚看病要找当地注册医生开证明。")
    qa_strong.rerank = 3.0
    qa_strong.rerank_prob = False
    noisy_guide = hit(4, "hub_guide", "https://www.monash.edu.my/other", "其他说明",
                      "其他说明\n校园咖啡厅周一至周五开放。")
    noisy_guide.rerank = -1.0
    noisy_guide.rerank_prob = False
    text_n, why_n = ground("[1] 在马来西亚看病要找当地注册医生开证明\n[2] 校园咖啡厅周一至周五开放",
                           [qa_strong, noisy_guide])
    assert why_n == "ok cut 1" and "咖啡厅" not in text_n


def test_curated_checks_record_which_condition_decided():
    reply = "[1] 在马来西亚看病要找当地注册医生开证明\n[2] 可使用 Monash Health Professional Report 表格"

    def run(curated, other):
        qa = hit(1, "qa", None, "病假证明", "问：病假证明\n答：在马来西亚看病要找当地注册医生开证明。")
        guide = hit(2, "hub_guide", "https://www.monash.edu.my/health", "医疗证明",
                    "医疗证明\n可使用 Monash Health Professional Report 表格。")
        for h, s in ((qa, curated), (guide, other)):
            h.rerank, h.rerank_prob = s, True
        checks = []
        token = rag.curated_checks.set(checks)
        try:
            ground(reply, [qa, guide])
        finally:
            rag.curated_checks.reset(token)
        return checks

    # Same order, scores squashed by a new reranker: only the 0.50 cutoff changes the outcome.
    assert run(0.70, 0.80) == [{"curated": 0.7, "other": 0.8, "by": "none", "dropped": 0}]
    assert run(0.15, 0.20) == [{"curated": 0.15, "other": 0.2, "by": "low", "dropped": 1}]
    assert run(0.90, 0.20)[0]["by"] == "low+margin"
    assert run(0.95, 0.55)[0]["by"] == "margin"
    assert run(None, 0.20)[0]["by"] == "no_score"


def test_curated_checks_off_by_default():
    assert rag.curated_checks.get() is None


def test_list_block_handles_trailing_colon_without_items():
    h = hit(1, "hub_guide", "https://www.monash.edu.my/x", "标题", "以下是所需材料：")
    h.next_text = "下一页内容"
    assert rag._list_block(h, 0) is None
    assert rag.ground("[1] 以下是所需材料：", [h]) == (None, "fragment")


def test_the_log_keeps_the_best_rerank_score(kb, monkeypatch):
    """A threshold cannot be checked afterwards without the score, least of all for the questions it turned away."""
    monkeypatch.setattr(config, "RERANK_MIN", 0.02)
    Chunks(kb).sync("hub_guide", [Doc("hub_guide", "pass", 0, VISA_URL, "学生签证", "学生签证续签要带护照原件。")])
    remote = rerank.RemoteReranker("http://gpu/v1/rerank", "m", 1.0)
    best = {"score": 0.7731}
    monkeypatch.setattr(remote, "scores", lambda q, texts: [best["score"]] + [0.001] * (len(texts) - 1))
    fake = FakeLLM()

    async def go():
        async with TestServer(fake.app()) as server:
            monkeypatch.setattr(config, "LLM_BASE", f"http://127.0.0.1:{server.port}/v1")
            async with aiohttp.ClientSession() as http:
                r = Rag(kb, http, Retriever(kb, reranker=remote))
                first, again = await r.answer("学生签证怎么续签", 5), await r.answer("学生签证怎么续签", 5)
                best["score"] = 0.0113
                return first, again, await r.answer("学生签证怎么续签", 5)
    first, again, low = asyncio.run(go())
    assert " top=0.7731 " in first.detail and first.detail.startswith("chunks ")
    assert " top=0.7731 " in again.detail and again.detail.endswith(" cached")
    assert low.text is None and low.detail == "no chunks top=0.0113"
    assert kb.db.execute("SELECT COUNT(*) FROM rag_cache WHERE detail LIKE '%top=%'").fetchone()[0] == 0


def test_rerank_scores_in_a_detail_do_not_change_how_it_is_read():
    hits = retrieve.Hits([hit(1, "qa", None, "t", "t")])
    assert rag.with_top("chunks 1 ok 3t 0.1s", hits) == "chunks 1 ok 3t 0.1s"       # no reranker
    hits.top = 0.5
    for route, detail in (("rag", "chunks 1,2 ok cut 1 3t 0.1s"), ("rag", "chunks 1,2 ok 3t 0.1s cached"),
                          ("miss", "chunks 1,2 unsure 3t 0.1s"), ("miss", "chunks 1 timeout 3.5s"), ("miss", "no chunks")):
        new = rag.with_top(detail, hits)
        assert "top=0.5000" in new and rag.top_note(new) == " top=0.5000"
        before = "" if route == "rag" else " | rag "
        assert evaluate.rag_status(route, before + new) == evaluate.rag_status(route, before + detail)
    hits.top, hits.top_prob = 2.314, False
    assert rag.with_top("no chunks", hits) == "no chunks top=2.31raw"
