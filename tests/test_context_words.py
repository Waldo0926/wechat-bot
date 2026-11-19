"""Words that say who asks or where (马来西亚校区, 国际生, 新生, 学长) must not decide what a question is about.

"马来西亚校区怎么打印" on Monash Hub's Ask panel got the Student Pass answer: 马来西亚 is five tokens against one
for 打印, so the campus pulled the question to the pairs that mention it most.
"""
import pytest

from wxbot import config
from wxbot.kb import KB, clear_lead, contexts, without_context


@pytest.fixture
def kb(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    pairs = {
        "print": ["怎么打印", "图书馆打印机怎么用"],
        "where": ["马来西亚校区在哪", "学校在哪里"],
        "visa": ["马来西亚学生签证怎么申请", "什么时候要到马来西亚"],
        "fees": ["学费怎么交"],
        "mpu": ["MPU是什么", "通识课是什么", "通识课要修吗"],
        "mpu_local": ["本地生要修哪些MPU", "本地学生通识课", "马来西亚学生MPU", "本地生MPU"],
        "visa_au": ["澳洲校区学生签证怎么续签", "澳洲校区签证"],
        "visa_renew": ["学生签证怎么续签"],
        "group": ["进群", "学长有群吗"],
        "exam": ["期末考试在哪考"],
    }
    ids = {}
    for name, phrases in pairs.items():
        ids[name] = kb.add_qa(phrases[0], name)
        for p in phrases[1:]:
            kb.add_phrase(ids[name], p)
    kb.ids = ids
    return kb


def sure(kb, question):
    found = kb.match_qa(question)
    assert found and found[0].score >= config.QA_STRONG and clear_lead(found, config.QA_MARGIN), (question, found)
    return next(name for name, i in kb.ids.items() if i == found[0].id)


@pytest.mark.parametrize("question", ["马来西亚校区怎么打印", "Monash马来西亚怎么打印", "马校怎么打印",
                                      "在马来西亚怎么打印", "Monash Malaysia 怎么打印", "我是新生，怎么打印"])
def test_a_campus_or_newcomer_does_not_change_the_topic(kb, question):
    assert sure(kb, question) == "print"


def test_a_question_that_is_only_the_campus_still_finds_it(kb):
    assert sure(kb, "马来西亚校区在哪里") == "where"


def test_a_trailing_xuezhang_or_particle_is_not_the_group(kb):
    assert sure(kb, "学费怎么交呀学长") == "fees"
    assert sure(kb, "期末考试在哪考急") == "exam"
    assert sure(kb, "学长有群吗") == "group"


def test_a_local_student_gets_the_local_pair_and_others_the_general_one(kb):
    assert sure(kb, "马来西亚校区本地生MPU") == "mpu_local"
    assert sure(kb, "马来西亚学生要修哪些MPU") == "mpu_local"
    assert sure(kb, "马来西亚校区通识课是什么") == "mpu"
    assert sure(kb, "我是国际生，通识课要修吗") == "mpu"


def test_a_pair_for_the_other_campus_is_not_offered(kb):
    assert sure(kb, "马来西亚校区学生签证怎么续签") == "visa_renew"


def test_malaysian_student_is_a_kind_of_student_except_before_what_a_student_has():
    assert contexts("马来西亚学生MPU") == {("student", "local")}
    assert contexts("马来西亚学生签证") == {("campus", "my")}
    assert contexts("马来语怎么考") == set()
    assert without_context("Monash马来西亚怎么选课").strip() == "怎么选课"
