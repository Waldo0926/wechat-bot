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
        assert item["url"].startswith("https://mp.weixin.qq.com/s/"), item["phrases"][0]


@pytest.mark.parametrize("question, expected", [
    ("怎么选课", "my.monash.edu/wes"), ("WES怎么提交", "my.monash.edu/wes"), ("怎么退课", "my.monash.edu/wes"),
    ("学费怎么交", "fee-payment-methods"), ("支付宝交学费", "留学缴费"),
    ("Moodle怎么用", "learning.monash.edu"), ("怎么交作业", "确认提交"), ("作业提交", "确认提交"),
    ("怎么报到", "Lepak Place"), ("怎么选上课时间", "my-timetable"), ("tutorial满了怎么办", "EMO"),
    ("交换", "WAM 至少 60%"), ("交换生", "WAM 至少 60%"), ("入台证", "coa.immigration.gov.tw"),
    ("去台湾", "coa.immigration.gov.tw"), ("续签", "Student Pass Renewal"), ("签证快到期了", "Student Pass Renewal"),
    ("签到", "Attendance Code"), ("怎么毕业", "按月自动授予学位"), ("学生邮箱", "mail.google.com"),
])
def test_topics_get_their_answer(kb, question, expected):
    assert expected in (_answer(kb, question) or ""), question


@pytest.mark.parametrize("question", ["食堂哪家好吃", "图书馆几点关门", "租房", "学生卡怎么办", "我是学生",
                                      "FIT2004考试难吗", "怎么申请奖学金", "银行卡怎么办", "期末考试什么时候"])
def test_other_questions_are_left_alone(kb, question):
    assert _answer(kb, question) is None
