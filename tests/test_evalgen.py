"""Generated eval questions (wxbot/evalgen.py), with a fake model in place of the one that writes them."""
import asyncio
import json

from wxbot import evalgen, evaluate, llm
from wxbot.chunks import Chunks, Doc
from wxbot.kb import KB

VISA_URL = "https://www.monash.edu.my/visa"
FAQ_URL = "https://www.monash.edu/census"


def _kb(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    qa = kb.add_qa("学生签证怎么续签", f"在 EMGS 网站提交续签申请，详见 {VISA_URL}")
    Chunks(kb).sync("qa", [Doc("qa", str(qa), 0, VISA_URL, "学生签证怎么续签", "在 EMGS 网站提交续签申请。")])
    Chunks(kb).sync("hub_faq", [Doc("hub_faq", "census", 0, FAQ_URL, "census date 是什么",
                                    "census date 之前退课不收学费。" * 3)])
    long = "交换项目每年两次申请，截止日期在官网公布，需要 WAM 60 以上。" * 8
    Chunks(kb).sync("hub_guide", [
        Doc("hub_guide", f"my-{i}", 0, f"https://www.monash.edu.my/page{i}", f"马来西亚页面{i}", long) for i in range(5)]
        + [Doc("hub_guide", f"au-{i}", 0, f"https://www.monash.edu/page{i}", f"通用页面{i}", long) for i in range(5)])
    return kb, qa


def test_documents_take_taught_pairs_faq_and_a_sample_of_the_pages(tmp_path):
    kb, qa = _kb(tmp_path)
    docs = evalgen.documents(kb, guides_my=2, guides_global=1)
    kinds = [d["kind"] for d in docs]
    assert kinds.count("qa") == 1 and kinds.count("hub_faq") == 1 and kinds.count("hub_guide") == 3
    assert next(d for d in docs if d["kind"] == "qa")["qa_id"] == qa
    # The same seed picks the same pages, so a run can stop and go on.
    assert [d["key"] for d in evalgen.documents(kb, 2, 1)] == [d["key"] for d in docs]


UNIQUE = ["续签要提前多久弄呀", "退课不想交钱最晚哪天", "交换要求 WAM 多少", "孩子想去交换什么时候报名",
          "图书馆周末开不开", "宿舍押金退不退", "雅思不够能读预科吗"]


POINTS = ["交换项目每年两次申请", "在 EMGS 网站提交续签申请"]


class FakeWriter:
    """Answers the question-writing prompt with fixed questions, some of which the filters must drop."""
    def __init__(self):
        self.calls = 0
        self.asked = []

    async def chat(self, http, messages, **kw):
        self.calls += 1
        prompt = messages[1]["content"]
        if "转给真人" in prompt:
            return llm.Reply(json.dumps({"questions": ["我的签证批了没", "泰莱的宿舍多少钱"]}, ensure_ascii=False), 0, 0, 0)
        out = {}
        for k in range(1, prompt.count("【") + 1):
            second = "学生签证怎么续签" if "标题：学生签证怎么续签" in prompt.split("【")[k] else "嗯"
            # The first point is copied from the document (spaces and punctuation may differ); the second is
            # made up and must be dropped.
            doc = prompt.split("【")[k]
            copied = [p for p in POINTS if p.replace(" ", "") in doc.replace(" ", "")]
            out[str(k)] = [{"q": UNIQUE[len(self.asked)], "points": copied[:1] + ["需要先交押金 RM 500"]},
                           {"q": second, "points": ["EMGS"]}]          # copies a taught phrasing, or too short
            self.asked.append(k)
        return llm.Reply(json.dumps(out, ensure_ascii=False), 0, 0, 0)


def test_questions_are_written_filtered_and_resumed(tmp_path, monkeypatch):
    kb, qa = _kb(tmp_path)
    fake = FakeWriter()
    monkeypatch.setattr(llm, "chat", fake.chat)
    progress = tmp_path / "progress.jsonl"
    docs = evalgen.documents(kb, guides_my=2, guides_global=1)

    asyncio.run(evalgen.generate(kb, None, progress, docs=docs, unanswerable=12))
    first = fake.calls
    assert first == -(-len(docs) // evalgen.PER_CALL) + len(evalgen.THEMES)
    # Everything is in the progress file: a second run asks nothing again.
    asyncio.run(evalgen.generate(kb, None, progress, docs=docs, unanswerable=12))
    assert fake.calls == first

    hand = tmp_path / "hand.jsonl"
    hand.write_text(json.dumps({"id": "q01", "question": "选课在哪个系统弄", "answerable": True,
                                "expected_urls": ["https://x"], "expected_points": ["WES"], "tags": []},
                               ensure_ascii=False) + "\n", encoding="utf-8")
    out = tmp_path / "questions.jsonl"
    count = evalgen.finish(kb, progress, out, hand=hand)
    qs = evaluate.load_questions(out)
    assert qs[0]["id"] == "q01"                                     # the hand-written ones first, as they were
    gen = qs[1:]
    assert [q["id"] for q in gen] == [f"g{n:04d}" for n in range(1, len(gen) + 1)]
    assert count["kept"] == len(gen) and count["bad length"] == len(docs) - 1
    assert count["copies title"] + count["copies a taught phrasing"] == 1
    assert all(q["question"] != "学生签证怎么续签" for q in gen)
    answerable = [q for q in gen if q["answerable"]]
    assert len(answerable) == len(docs) - 1 and all(q["expected_urls"] and q["expected_points"] for q in answerable)
    assert count["no points"] == 1                  # the FAQ document has neither point in it
    assert all("RM 500" not in p for q in answerable for p in q["expected_points"])
    assert {q["expected_urls"][0] for q in answerable if q["from"] == f"qa:{qa}"} == {VISA_URL}
    none = [q for q in gen if not q["answerable"]]
    # The same two forward-only questions come back for every theme: only the first pair is kept.
    assert [q["question"] for q in none] == ["我的签证批了没", "泰莱的宿舍多少钱"] and count["duplicate"] >= 2
    assert all(not q["expected_urls"] for q in none)
