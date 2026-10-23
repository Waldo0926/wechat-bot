import json
from pathlib import Path

import pytest

from wxbot import config
from wxbot.kb import KB

QA_DIR = Path(__file__).resolve().parent.parent / "qa"


@pytest.fixture
def kb(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    items = json.loads((QA_DIR / "mamo-topics.json").read_text(encoding="utf-8"))
    assert kb.import_qa(items) == len(items) and kb.import_qa(items) == 0
    return kb


def _answer(kb, q):
    m = kb.match_qa(q)
    return kb.get_qa(m[0].id)["answer"] if m and m[0].score >= config.QA_STRONG else None


def test_every_pair_links_an_article(kb):
    for item in json.loads((QA_DIR / "mamo-topics.json").read_text(encoding="utf-8")):
        assert item["url"].startswith(("https://mp.weixin.qq.com/s/", "https://www.monash.edu.my/", "https://www.monash.edu/")), item["phrases"][0]


@pytest.mark.parametrize("question, expected", [
    ("怎么选课", "my.monash.edu/wes"), ("WES怎么提交", "my.monash.edu/wes"), ("怎么退课", "my.monash.edu/wes"),
    ("学费怎么交", "fee-payment-methods"), ("支付宝交学费", "留学缴费"),
    ("Moodle怎么用", "learning.monash.edu"), ("怎么交作业", "确认提交"), ("作业提交", "确认提交"),
    ("怎么报到", "Lepak Place"), ("怎么选上课时间", "my-timetable"), ("tutorial满了怎么办", "EMO"),
    ("交换", "WAM 至少 60%"), ("交换生", "WAM 至少 60%"), ("入台证", "coa.immigration.gov.tw"),
    ("去台湾", "coa.immigration.gov.tw"), ("续签", "Student Pass Renewal"), ("签证快到期了", "Student Pass Renewal"),
    ("签到", "Attendance Code"), ("怎么毕业", "按月自动授予学位"), ("学生邮箱", "mail.google.com"),
    ("MPU是什么", "MPU3172"), ("通识课", "MPU3172"), ("general studies", "MPU3172"), ("研究生要修通识课吗", "研究生不用修"),
    ("学校地址", "Jalan Lagoon Selatan"), ("从机场怎么去学校", "SunU-Monash"), ("校车几点", "22:15"),
    ("教室在哪", "Monash Study app"), ("学校地图", "Monash Study app"),
    ("什么是hurdle", "2026 年 12 月 31 日"), ("hurdle改了什么", "additional assessment"),
    ("hurdle有啥变化", "additional assessment"), ("hurdle没过", "NH"), ("成绩是NH", "NH"),
    ("学生卡丢了怎么办", "RM100"), ("M-Pass怎么申请", "Let's Begin"), ("学生证怎么办", "M-Pass"),
    # How parents ask: polite openers and "孩子" do not get in the way.
    ("您好，请问孩子怎么交学费", "fee-payment-methods"), ("我家孩子刚到马来西亚，需要怎么报到", "Lepak Place"),
    ("老师好，孩子想申请交换", "WAM 至少 60%"), ("孩子要修通识课吗", "MPU3172"),
])
def test_topics_get_their_answer(kb, question, expected):
    assert expected in (_answer(kb, question) or ""), question


@pytest.mark.parametrize("question", ["食堂哪家好吃", "图书馆几点关门", "租房", "我是学生",
                                      "FIT2004考试难吗", "怎么申请奖学金", "银行卡怎么办", "期末考试什么时候"])
def test_other_questions_are_left_alone(kb, question):
    assert _answer(kb, question) is None
