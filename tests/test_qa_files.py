import json
import re
from pathlib import Path

import pytest

from wxbot import config
from wxbot.kb import KB, clear_lead

QA_DIR = Path(__file__).resolve().parent.parent / "qa"


@pytest.fixture
def kb(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    items = json.loads((QA_DIR / "mamo-topics.json").read_text(encoding="utf-8"))
    assert kb.import_qa(items) == (len(items), 0, 0) and kb.import_qa(items) == (0, 0, 0)
    return kb


def _answer(kb, q):
    m = kb.match_qa(q)
    sure = m and m[0].score >= config.QA_STRONG and clear_lead(m, config.QA_MARGIN)
    return kb.get_qa(m[0].id)["answer"] if sure else None


def test_mpass_replacement_links_to_fees_and_qualifies_sst(kb):
    answer = _answer(kb, "学生卡丢了怎么办")
    assert "补办费 RM100" in answer
    assert "非马来西亚公民可能另需缴纳 6% SST" in answer
    assert "https://www.monash.edu.my/finance/fees/miscellaneous" in answer


def test_a_rule_for_australia_is_labelled_as_such():
    # The owner (2026-10-25): visa, insurance and the like differ by country, so an answer that gives the
    # Australian rule says so, next to the Malaysia one.
    for item in json.loads((QA_DIR / "mamo-topics.json").read_text(encoding="utf-8")):
        if re.search(r"(?<![A-Za-z])(?:CoE|OSHC|ESOS|subclass 500|Allianz)(?![A-Za-z])", item["answer"]):
            assert "【澳洲校区" in item["answer"] and "马来西亚校区" in item["answer"], item["phrases"][0]


def test_no_answer_sends_students_to_ask_mira(kb):
    # Ask Mira was switched off in October 2026; MoVA and Monash Connect replaced it.
    for item in json.loads((QA_DIR / "mamo-topics.json").read_text(encoding="utf-8")):
        answer = item["answer"].lower().replace(" ", "")
        assert "askmira.monash" not in answer and "student hub 或" not in answer, item["phrases"][0]


def test_every_link_is_a_source(kb):
    # An answer Waldo gave from his own experience (where the printers are) can have no link.
    for item in json.loads((QA_DIR / "mamo-topics.json").read_text(encoding="utf-8")):
        assert item.get("url", "https://www.monash.edu/").startswith((
            "https://mp.weixin.qq.com/s/", "https://www.monash.edu.my/", "https://www.monash.edu/",
            "https://sors.monash.edu.my", "https://monashhub.secureview.tech/")), item["phrases"][0]



def test_every_answer_fits_one_wechat_reply(monkeypatch):
    # WeChat cuts a reply at its byte cap, so the last steps of a long answer were lost (the new-student
    # overview with its two Monash Hub lines came to 2143 bytes, 「怎么转专业」 to 2020). Counted as sent at its
    # longest: asked with a weak match (「你问的是不是…」), its link, and every official link on its own long Hub
    # page. The answer and its link go out whole; Hub lines that do not fit are left out.
    import hashlib

    from wxbot import hub
    from wxbot.brain import Brain

    def link(url):
        if "monash.edu" not in url:
            return None
        return f"{config.HUB_SITE}/guides/" + hashlib.sha1(url.split("#")[0].encode()).hexdigest()[:52]
    monkeypatch.setattr(hub.guides, "link", link)
    over = []
    for item in json.loads((QA_DIR / "mamo-topics.json").read_text(encoding="utf-8")):
        longest = max(item["phrases"], key=len)
        text = f"你问的是不是「{longest}」？\n{item['answer']}" + (f"\n🔗 {item['url']}" if item.get("url") else "")
        reply = Brain._with_hub(text, longest)
        kept = "\n".join(line for line in reply.split("\n") if "📘 Monash Hub" not in line)
        assert kept == text, item["phrases"][0]
        if len(reply.encode()) > config.REPLY_BYTES:
            over.append((item["phrases"][0], len(reply.encode())))
    assert over == []


@pytest.mark.parametrize("question, expected", [
    ("怎么选课", "my.monash.edu/wes"), ("WES怎么提交", "my.monash.edu/wes"), ("怎么退课", "my.monash.edu/wes"),
    ("学费怎么交", "fee-payment-methods"), ("支付宝交学费", "留学缴费"),
    ("Moodle怎么用", "learning.monash.edu"), ("怎么交作业", "确认提交"), ("作业提交", "确认提交"),
    ("怎么报到", "Lepak Place"), ("怎么选上课时间", "timetables/allocate/login"), ("tutorial满了怎么办", "EMO"),
    ("交换", "WAM 至少 60%"), ("交换生", "WAM 至少 60%"), ("入台证", "coa.immigration.gov.tw"),
    ("去台湾", "coa.immigration.gov.tw"), ("续签", "Student Pass Renewal"), ("签证快到期了", "Student Pass Renewal"),
    ("签到", "Attendance Code"), ("怎么毕业", "按月自动授予学位"), ("学生邮箱", "mail.google.com"),
    ("MPU是什么", "MPU3172"), ("通识课", "MPU3172"), ("general studies", "MPU3172"), ("研究生要修通识课吗", "研究生不用修"),
    ("26S2入学要修哪些MPU", "MPU3172"), ("2025年入学要修哪些MPU", "MPU3193"),
    ("本地生要修哪些通识课", "MPU3182"), ("本地生MPU", "MPU3182"), ("MPU3212是什么", "SPM"),
    ("MPU有什么变化", "从 4 门变成 6 门"), ("通识课有变化吗", "从 4 门变成 6 门"),
    ("马来西亚学生要修哪些通识课", "MPU3182"), ("MPU3172是什么", "MPU3172"), ("26S1入学MPU", "Monash Malaysia Connect"),
    ("学校地址", "Jalan Lagoon Selatan"), ("从机场怎么去学校", "SunU-Monash"), ("校车几点", "22:15"),
    ("教室在哪", "Monash Study app"), ("学校地图", "Monash Study app"),
    ("GPA怎么算", "Σ(等级分 × 学分)"), ("WAM怎么算", "wam/calculator"), ("绩点", "HD 4.0"), ("MPU算WAM吗", "不算进"),
    ("巴士", "22:15"), ("公交", "SunU-Monash"), ("LT在哪", "Monash Study app"), ("GS是什么", "MPU3172"),
    ("马来语课要修吗", "MPU3143"),
    ("什么是hurdle", "2026 年 12 月 31 日"), ("hurdle改了什么", "additional assessment"),
    ("hurdle有啥变化", "additional assessment"), ("hurdle没过", "NH"), ("成绩是NH", "NH"),
    ("hurdle啥意思", "2026 年 12 月 31 日"), ("还有45分门槛吗", "2026 年 12 月 31 日"),
    ("我的课有没有hurdle", "Handbook"), ("期末要过45分吗", "45%"),
    ("额外考核是什么", "additional assessment"), ("hurdle有几次机会", "additional assessment"),
    ("NGO是什么", "NGO"), ("NH影响GPA吗", "0.3"), ("总分够了为什么还挂", "NH"),
    ("hurdle没过还能supp吗", "NS"),
    ("挂科了怎么办", "45 到 49"), ("补考怎么申请", "不能申请"), ("补考过了给几分", "50 分"),
    ("孩子成绩显示NH是什么意思", "Hurdle Fail"), ("孩子挂科了怎么办", "45 到 49"),
    ("学生卡丢了怎么办", "RM100"), ("M-Pass怎么申请", "Let's Begin"), ("学生证怎么办", "M-Pass"),
    # How parents ask: polite openers and "孩子" do not get in the way.
    ("您好，请问孩子怎么交学费", "fee-payment-methods"), ("我家孩子刚到马来西亚，需要怎么报到", "Lepak Place"),
    ("老师好，孩子想申请交换", "WAM 至少 60%"), ("孩子要修通识课吗", "MPU3172"),
    # Taught 2026-10-24 from questions the bot could not answer.
    ("提交之后只显示一门成功", "Monash Connect"), ("课满了怎么办", "Monash Connect"),
    ("补课课撞了咋办", "同一门课其他时间"), ("下周一放假吗", "雪兰莪州"), ("公共假期要上课吗", "雪兰莪州"),
    ("minor和elective有什么区别", "Free Elective"), ("可供elective的课有哪些", "Free Elective"),
    ("学校打印机怎么用", "图书馆一楼"), ("打印充值没到账", "CMM_Monash@cmm.canon.com.my"),
    ("打印机登录不了", "mumsspr.monash.edu.my"), ("network账号默认密码", "Welcome2026!"),
    ("电脑密码忘了", "Forgot your password?"), ("面对面咨询服务", "取号"), ("作业会发到哪里", "learning.monash.edu"),
    ("问问学生mdac那个离开时间怎么填呀", "自行上网查找"), ("老生入境要填MDAC吗", "只需填健康声明"), ("家长来马来西亚要填MDAC吗", "两部分都填"), ("maybank开户", "International Student Letter"), ("银行卡怎么办", "International Student Letter"),
    ("plenary在哪里", "Monash Study app"), ("马莫plenary在哪", "Monash Study app"), ("Handbook2027有啥变化", "monashhub.secureview.tech/units"),
    ("期末考试什么时候", "Assessment"), ("期末考试时间", "Assessment"), ("期末考试在哪考", "时间和地点"), ("考场在哪", "时间和地点"),
    ("签证过期了怎么办", "ISP 柜台"), ("签证过期了还能留在马来西亚吗", "ISP 柜台"), ("学生签证过期了", "ISP 柜台"),
    ("Student Pass过期了", "ISP 柜台"),
    ("转专业是符合转的要求就可以还是择优录取啊", "internal-course-transfer"), ("马莫怎么转专业", "Internal Course Transfer"),
    ("换专业", "Internal Course Transfer"), ("转专业会影响签证吗", "Student Pass"), ("怎么换课", "my.monash.edu/wes"),
    ("AskMira用不了", "MoVA"), ("MoVA是什么", "MoVA"), ("面对面咨询服务", "Building 3"),
    ("Monash Connect在哪", "Building 3"), ("Allocate显示Full", "MoVA"), ("签到码漏填了", "MoVA"),
    ("期末考试那天有事能推迟考吗", "deferred-and-rescheduled-assessments"), ("期末考试挂了怎么办", "45 到 49"),
    ("国际生有没有保险", "Generali"), ("看病保险怎么报销", "MiCare"), ("这学期什么时候放假", "Principal Dates"),
    ("什么时候放假", "Principal Dates"), ("不想上这门课了怎么退", "census date"), ("census date之后还能退课吗", "WD-LATE"),
    ("考试能带什么进考场", "M-Pass"), ("期末考试要带什么", "M-Pass"),
    ("休学会影响学生签证吗", "注销 Student Pass"), ("休学会影响学生签证吗", "compassionate or compelling"),
    ("能打工吗", "每周不超过 20 小时"), ("一周能打工多少小时", "48 小时"), ("转学去别的大学", "release"),
    ("转去其他大学", "注销 Student Pass"), ("签证怎么续签", "subclass 500"), ("国际生有没有保险", "OSHC"),
    ("不想上这门课了怎么退", "18 学分"),
    ("毕业可以推迟吗", "最长到课程完成后 12 个月"), ("毕业典礼要钱吗", "2027 年起参加毕业典礼免费"), ("毕业典礼怎么报名", "GFP Portal"), ("毕业典礼什么时候", "2027 年 4 月 10 日至 11 日"), ("毕业证什么时候拿到", "My eQuals"), ("国际学生减课会影响签证吗", "18 学分"), ("underload怎么申请", "SORS"), ("underload在哪申请", "underload-application"), ("可以只修三门课吗", "mum.student.visa@monash.edu"), ("overload怎么申请", "overload-semester-enrolment"), ("一学期能修五门课吗", "60%"), ("一学期修几门课", "4 门课、24 学分"), ("选课是一学期一学期选吗", "一整年"), ("莫纳什的选课是一学期一学期的选吗", "优先确定 S1"), ("可以只选一个学期的课吗", "一整年"), ("交换需要消签吗", "保留马来西亚学生签证"), ("交换要注销学生签证吗", "赶不上开学"), ("去交换学生签证怎么办", "目的地国家"), ("毕业要销签吗", "Course Completion / Discontinuation Form"), ("毕业了学生签证要注销吗", "Course Completion / Discontinuation Form"), ("毕业怎么销签", "回国机票"), ("学生签证要注销吗", "要看是哪种情况"), ("销签", "要看是哪种情况"), ("要不要销签", "转学签证怎么办"), ("毕业要申请吗", "按月自动授予学位"), ("全日制要修多少学分", "overload怎么申请"), ("选几门课", "underload怎么申请"), ("GIP是什么", "Semester in Australia"), ("SIA", "GIP"), ("毕业延期", "最多 3 个月"), ("学生签证过期了怎么办", "【澳洲校区】"), ("休学要回国吗", "eVAL"), ("学生签证过期了", "ISP 柜台"), ("eExam要带什么", "HB/2B"), ("学费交晚了成绩会被扣住吗", "encumbrance"),
    ("学费没交会怎么样", "encumbrance"), ("学校有校车吗", "Sunway Shuttle Bus"), ("shuttle bus", "Sunway Shuttle Bus"),
    ("PTPTN是什么", "马来西亚公民"), ("作业交完要注意什么", "确认提交"), ("student pass什么时候可以续", "Student Pass Renewal"),
    ("学校在哪里", "Jalan Lagoon Selatan"), ("公共假期要上课吗", "雪兰莪州"),
    # New-student flow from Monash Malaysia's Let's Begin pages (2026-10-26).
    ("新生报到流程", "按顺序做"), ("新生入学要做什么", "按顺序做"), ("拿到offer之后做什么", "按顺序做"),
    ("新生先干嘛再干嘛", "按顺序做"), ("孩子刚拿到offer要做什么", "按顺序做"),
    ("到学校先做什么", "Lepak Place"), ("在哪交护照", "Lepak Place"),
    ("新生签证怎么申请", "NON-DIRECT"), ("什么时候要到马来西亚", "最晚报到时间"), ("开学后到可以吗", "最晚报到时间"), ("eVAL怎么下载", "searchForm"), ("签证要提前多久申请", "4 个月"),
    ("入境体检要带什么", "Letter of Undertaking"), ("护照什么时候拿回来", "4 到 6 周"),
    ("学校有接机吗", "登机前 5 天"), ("接机", "登机前 5 天"),
    ("Monash IT账号怎么注册", "account-registration"), ("Monash ID在哪", "offer 信"),
    ("network账号初始密码", "mumsspr"), ("机房电脑怎么登录", "mumsspr"),
    ("academic integrity模块", "compulsoryunits"), ("必修模块没做会怎样", "encumbrance"),
    # Waldo's answers to questions the bot missed (2026-10-26).
    ("马莫附近有驾校可以学驾照吗？学驾照需要贴签之后才可以去报名吗？", "自行查询资料"),
    ("马莫level 2 的课最多能拿多少个", "没有数量上限"), ("学校附近到底有没有早餐吃", "档口"),
    ("学长有互助群的新二维码吗😭旧的过期了", "满 200 人"), ("添加好友过于频繁，加不上了，还有别的办法进群吗", "MonashGuide"),
    ("进群", "MonashGuide"),
    # Printing, step by step from ITS's printing page and its PDF guides (2026-10-26).
    ("图书馆打印机怎么用", "Secure Print"), ("打印机怎么登录", "Network 账号"), ("第一次打印", "注册学生卡"),
    ("打印怎么充值", "printcredittopup.monash.edu.my"), ("打印多少钱", "RM0.08"), ("彩色打印多少钱", "RM1.10"),
    ("手机怎么打印", "uniFLOW Online Print & Scan"), ("自己电脑怎么打印", "mumstudent.sg.uniflowonline.com"),
    ("打印怎么取", "Print + Delete"), ("学校打印机怎么用", "#first-time-login"),
])
def test_topics_get_their_answer(kb, question, expected):
    assert expected in (_answer(kb, question) or ""), question


@pytest.mark.parametrize("question", ["食堂哪家好吃", "图书馆几点关门", "租房", "我是学生", "GWP是什么",
                                      # "level 2" is one word, so level 1 does not get the level 2 answer.
                                      "level 1 的课最多几门",
                                      "FIT2004考试难吗", "怎么申请奖学金", "银行卡丢了怎么办",
                                      # 期末考试 decides these scores, so no single answer is sure.
                                      "期末考试考什么",
                                      "多少分及格",
                                      "2026下半年入学要准备什么"])
def test_other_questions_are_left_alone(kb, question):
    assert _answer(kb, question) is None


def test_the_new_student_overview_fits_one_wechat_reply():
    # Waldo (2026-10-26): the overview also links the account's own arrival guide. With the link line and the
    # two Monash Hub lines the bot adds under the official links, it must stay under the reply cap, or WeChat
    # shows it with the last steps cut off.
    from wxbot.mp import MAX_REPLY_BYTES

    item = next(i for i in json.loads((QA_DIR / "mamo-topics.json").read_text(encoding="utf-8"))
                if i["phrases"][0] == "新生报到流程")
    assert "https://mp.weixin.qq.com/s/8TqQOmR9EMHwwtfFiHX-Dw" in item["answer"]
    hub = "\n📘 Monash Hub 中文全文：" + config.HUB_SITE + "/guides/"
    reply = (item["answer"] + hub + "enrolments-first-time" + f"\n🔗 {item['url']}"
             + hub + "malaysia-new-to-monash-lets-begin")
    assert len(reply.encode()) <= MAX_REPLY_BYTES


@pytest.mark.parametrize("question", ["level 1 的课最多几门", "level 3的课有上限吗", "MPU3999是什么"])
def test_a_question_about_one_level_or_unit_is_not_offered_another(kb, question):
    # Live (2026-10-26): 「level 1 的课最多几门」 got 「你问的是不是 level 2…没有数量上限」, which reads as true for level 1.
    for m in kb.match_qa(question):
        assert not re.search(r"level\s*2|MPU3\d{3}", m.phrase, re.I), (question, m.phrase, m.score)


def test_a_pair_about_level_2_is_not_offered_for_level_1_by_a_phrasing_without_the_level(kb):
    # Live (2026-10-26, after #80): qa#66 also has 「二年级的课最多选几门」, which names no level, and
    # 「level 1 的课最多几门」 got it as 「你问的是不是…」 at 0.42.
    level2 = next(m.id for m in kb.match_qa("level 2的课最多能修几门"))
    assert kb.add_phrase(level2, "二年级的课最多选几门")
    assert level2 in {m.id for m in kb.match_qa("二年级的课最多选几门")}
    assert level2 not in {m.id for m in kb.match_qa("level 1 的课最多几门")}


@pytest.mark.parametrize("user", ["mp:student", "student@im.wechat", "pc:room@chatroom|student"])
def test_maybank_answer_has_a_short_hub_link(kb, monkeypatch, user):
    import asyncio

    from wxbot import hub
    from wxbot.brain import Brain

    async def no_hub(http, question):
        return None

    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub, "key_dates", no_hub)
    monkeypatch.setattr(hub.guides, "by_url", {})
    brain = Brain(kb, http=None, admins=set())
    outs = asyncio.run(brain.handle(user, "去 maybank 办银行卡需要带什么材料？"))
    reply = next(out.text for out in outs if out.to == user)
    assert "International Student Letter" in reply
    assert "https://sors.monash.edu.my" in reply
    assert reply.endswith("📘 Monash Hub 上查看更多：" + config.HUB_SITE)
    assert "/search?q=" not in reply and "%" not in reply
    assert len(reply.encode()) <= config.REPLY_BYTES
