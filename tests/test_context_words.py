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


def test_bare_context_words_do_not_match_topic_pairs(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    where_id = kb.add_qa("马来西亚校区在哪", "在双威城")
    kb.add_phrase(where_id, "学校在哪里")
    mpu_id = kb.add_qa("MPU是什么", "通识课")
    kb.add_phrase(mpu_id, "研究生要修MPU吗")
    kb.add_phrase(mpu_id, "研究生要修通识课吗")
    kb.add_qa("本地生MPU", "本地生要修的MPU")
    kb.add_qa("国际生有没有保险", "有团体险")
    kb.add_qa("留学生能打工吗", "每周20小时")
    kb.add_qa("新生要做什么", "按顺序报到")
    kb.add_qa("国际大一是什么", "衔接课程")
    kb.add_qa("学长有群吗", "加 MonashGuide")
    kb.add_qa("转到澳洲校区", "去澳洲")
    kb.add_qa("怎么打印", "在图书馆打印")
    kb.add_qa("怎么选课", "在 WES 选课")
    kb.add_qa("什么时候要到马来西亚", "迎新周前")

    for bare in ("研究生", "我是研究生", "硕士", "博士", "本科生", "本地生", "国际生",
                 "留学生", "新生", "大一", "学长", "澳洲校区"):
        assert kb.match_qa(bare) == [], bare

    assert kb.match_qa("马来西亚")[0].id == where_id
    assert all(m.phrase != "什么时候要到马来西亚" for m in kb.match_qa("马来西亚"))

    assert kb.match_qa("研究生要修MPU吗")[0].id == mpu_id
    for q, expected_id in (("研究生要修MPU吗", mpu_id), ("研究生要修通识课吗", mpu_id), ("硕士要修通识课吗", mpu_id)):
        found = kb.match_qa(q)
        assert found and found[0].id == expected_id and found[0].score >= config.QA_STRONG and clear_lead(found, config.QA_MARGIN), (q, found)

    for q, bad_phrase in (("研究生怎么打印", "研究生要修MPU吗"),
                          ("研究生怎么选课", "研究生要修MPU吗"),
                          ("1.5年研究生需要更新ikad吗", "研究生要修MPU吗")):
        found = kb.match_qa(q)
        assert all(m.phrase != bad_phrase for m in found), (q, found)

    where_hits = kb.match_qa("马来西亚校区在哪里")
    assert where_hits and where_hits[0].id == where_id and where_hits[0].score >= config.QA_STRONG
    assert kb.match_qa("马来西亚校区")[0].id == where_id

    assert contexts("研究生院") == set()
    assert without_context("研究生院").strip() == "研究生院"
    assert contexts("mastercard能交学费吗") == set()
