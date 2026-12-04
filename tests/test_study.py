"""wxbot/study.py: hand labels for the judge, the failed questions, and two runs side by side."""
import csv
import json

from wxbot import study
from wxbot.kb import KB


def _row(i, reply, link, correct=None, route="rag", answerable=True, **kw):
    return {"id": i, "question": f"问题{i}", "answerable": answerable, "route": route, "detail": "", "reply": reply,
            "seconds": 0.1, "retrieval_hit": True, "link_in_reply": link, "rag": "-", "correct": correct, **kw}


QS = [{"id": "q1", "expected_points": ["在 WES 里选课"]}, {"id": "q2", "expected_points": ["a", "b"]}]


def test_labels_go_out_as_a_spreadsheet_and_come_back_as_jsonl(tmp_path):
    results = {"rag x": {"rows": [_row("q1", "资料原文：在 WES 里选课", True, 1), _row("q2", None, False, 0),
                                  _row("q1~1", "x", True, variant_of="q1", mr="MR1"),
                                  _row("q3", None, False, answerable=False)]}}
    out = tmp_path / "labels.csv"
    assert study.export_labels(results, "rag x", out, QS) == 2           # answerable originals only
    rows = list(csv.reader(out.open(encoding="utf-8-sig")))
    assert rows[0] == study.LABEL_COLS
    assert rows[1][:6] == ["q1", "rag x", "问题q1", "在 WES 里选课", "资料原文：在 WES 里选课", "1"]
    assert rows[2][4] == "（没有回答，转给作者）" and rows[2][3] == "a；b"

    rows[1][6], rows[2][6] = "1", ""                                    # one marked, one left blank
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    labels = tmp_path / "labels.jsonl"
    assert study.import_labels(out, labels) == (1, 1)
    assert json.loads(labels.read_text(encoding="utf-8")) == {"id": "q1", "run": "rag x", "correct": 1}
    assert study.import_labels(out, labels) == (0, 1)                    # importing again changes nothing


def test_kappa_says_how_much_agreement_is_beyond_chance():
    assert study.kappa([(1, 1), (0, 0), (1, 1), (0, 0)]) == 1.0
    # 9 of 10 agree, but nearly everything is 1: much of that agreement is chance.
    k = study.kappa([(1, 1)] * 8 + [(0, 0), (1, 0)])
    assert 0.5 < k < 0.7
    assert study.kappa([(1, 1), (1, 1)]) is None
    assert study.kappa([]) is None


def test_missed_questions_are_grouped_without_user_ids_and_guessed_at(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    kb.log("mp:secret_openid", "我的sp快expire了怎么办", "miss")
    kb.log("mp:other", "我的sp快expire了怎么办", "miss")
    kb.log("mp:a", "FIT2004 的 hurdle 是多少", "qa", "qa#3 0.40 (weak)")
    kb.log("mp:a", "哈哈哈", "screened", "chat")
    kb.log("mp:a", "推荐一部电影", "ai_life", "ai_life 1.0s")
    kb.log("mp:a", "选课在哪", "qa", "qa#1 0.90")                       # answered: not a failure
    out = tmp_path / "misses.csv"
    assert study.export_misses(kb, 90, out) == 4
    text = out.read_text(encoding="utf-8-sig")
    assert "openid" not in text and "mp:" not in text
    rows = {r["问题"]: r for r in csv.DictReader(out.open(encoding="utf-8-sig"))}
    assert rows["我的sp快expire了怎么办"]["次数"] == "2" and rows["我的sp快expire了怎么办"]["结果"] == "转给作者"
    assert rows["FIT2004 的 hurdle 是多少"]["自动归类"] == "课程或学位代码"
    assert rows["哈哈哈"]["自动归类"] == "不是问题"
    assert rows["推荐一部电影"]["自动归类"] == "超出范围"
    # A visa question first; that it mixes Chinese and English is only checked when nothing else fits.
    assert rows["我的sp快expire了怎么办"]["自动归类"] == "政策类，知识库没有"


def test_the_summary_prefers_the_human_column(tmp_path):
    out = tmp_path / "m.csv"
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(study.MISS_COLS)
        w.writerow(["2026-12-01", "3", "问1", "转给作者", "中英混写", "", ""])
        w.writerow(["2026-12-01", "1", "问2", "被拦下没转（chat）", "不是问题", "超出范围", ""])
    s = study.summarise_misses(out)
    assert "| 中英混写 |" in s and "| 超出范围 |" in s and "不是问题" not in s
    assert "共 4 次提问" in s and "75%" in s


def test_eval_diff_lists_where_two_runs_behave_differently():
    results = {
        "a": {"rows": [_row("q1", "「在 WES 里选课。」[1]", True), _row("q2", "「交费。」", True),
                       _row("q3", None, False, route="miss")]},
        "b": {"rows": [_row("q1", "「在 WES 里选课。」[1] 「另一句。」", True), _row("q2", None, False, route="miss"),
                       _row("q3", "「乱答。」", False)]},
    }
    text = study.diff_runs(results, "a", "b")
    assert "| 只有 a 带对链接 | 1 |" in text and "| a 答了，b 转人工 | 1 |" in text
    assert "| b 答了，a 转人工 | 1 |" in text
    assert "50%（1/2）" in text                                          # q1 shares one of two quotes
    assert "### q2" in text and "### q3" in text and "### q1" not in text


def test_the_first_guess_at_why_reads_the_question_the_way_a_person_would():
    # Each of these got a wrong guess in the first export of real misses (2026-12).
    cases = {
        "好嘟感谢学长": "道谢、打招呼或结束语",
        "所以到底计吗？": "太短或只说了一半",
        "但是我是排在两个sem了": "接着上一句说的，单看看不懂",
        "我这个sem学的1001 明年学2001的话可以吗": "选课和单元规则",      # 2001 is a unit, not a year
        "图书馆在几号Building": "问地点或地图",                        # 几号 is a building here, not a date
        "市场部在哪层": "问地点或地图",
        "怎么登陆Panopto": "账号或系统操作",
        "请问寒假从2月几号到几号呀": "问日期或年份",
        "马莫学校地图": "问地点或地图",                                # not policy because it says 学校
        "签证费意外缴纳 需要退款怎么办": "政策类，知识库没有",
        "很多人并不是都能尊重和珍惜 无偿的帮助": "闲聊，不是问题",
        "谁是世界上最美的女人": "超出范围",
    }
    for q, want in cases.items():
        assert study.cause(q, "miss", "") == want, q
    assert study.cause("怎么开学生证明", "miss", "") != "问日期或年份"   # 开学 is inside 开学生证明

