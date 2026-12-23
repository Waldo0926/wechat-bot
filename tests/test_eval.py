"""`python -m wxbot eval` (wxbot/evaluate.py). In CI only the rules and the retrieval run on real data: the
Q&A in qa/mamo-topics.json, indexed by word overlap. The RAG run and the judge use a fake model."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from wxbot import chunks, config, evaluate, hub
from wxbot.kb import KB

QA_FILE = Path(__file__).resolve().parent.parent / "qa" / "mamo-topics.json"


@pytest.fixture
def kb(tmp_path, monkeypatch):
    async def no_hub(http, q, **kw):
        return None

    async def nothing(http):
        return None
    monkeypatch.setattr(hub, "ask", no_hub)
    monkeypatch.setattr(hub.guides, "refresh_soon", lambda http: None)
    monkeypatch.setattr(hub.guides, "load_now", nothing)
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "kb.sqlite")
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "EMBED_MODEL", "off")
    kb = KB(config.DB_FILE)
    kb.import_qa(json.loads(QA_FILE.read_text(encoding="utf-8")))
    asyncio.run(chunks.build(kb, None, None, sources=("qa",)))
    return kb


def test_the_question_file_is_well_formed():
    qs = evaluate.load_questions()
    assert len(qs) >= 50 and len({q["id"] for q in qs}) == len(qs)
    for q in qs:
        assert q["question"] and isinstance(q["tags"], list)
        if q["answerable"]:
            assert q["expected_urls"] and q["expected_points"]
            assert all(u.startswith("https://") for u in q["expected_urls"])
        else:
            assert not q["expected_urls"]


def test_rule_run_finds_the_taught_answers_and_writes_the_report(kb, tmp_path):
    out = tmp_path / "EVAL.md"
    s = asyncio.run(evaluate.main("rule", False, None, False, out))
    rows = json.loads((tmp_path / "eval" / "results.json").read_text(encoding="utf-8"))["rule"]["rows"]
    # Questions whose answer is a taught Q&A in the repository: retrieval must keep finding them.
    taught = {hub._url_key(x["url"]) for x in json.loads(QA_FILE.read_text(encoding="utf-8")) if x.get("url")}
    qs = {q["id"]: q for q in evaluate.load_questions()}
    covered = [r for r in rows if evaluate._keys(qs[r["id"]]["expected_urls"]) & taught]
    assert len(covered) >= 20
    assert sum(r["retrieval_hit"] for r in covered) >= 0.8 * len(covered)
    assert all(r["rag"] == "-" for r in rows)
    text = out.read_text(encoding="utf-8")
    assert "| rule | " in text and s["correct"] == "未评"


class FakeModel:
    """Answers every RAG prompt with the start of passage 1, word for word, and every judge prompt with 1."""
    def app(self):
        async def completions(request):
            body = await request.json()
            system = body["messages"][0]["content"]
            if system.startswith("你是评分员"):
                content = "1"
            else:
                passage = body["messages"][1]["content"].split("\n\n[1] ", 1)[1].split("\n", 1)[1]
                content = f"[1] {passage[:20]}"
            return web.json_response({"choices": [{"message": {"content": content}}], "usage": {}})
        app = web.Application()
        app.router.add_post("/v1/chat/completions", completions)
        return app


def test_rag_run_with_the_judge_and_the_human_labels(kb, tmp_path, monkeypatch):
    out = tmp_path / "EVAL.md"

    async def go():
        async with TestServer(FakeModel().app()) as server:
            base = f"http://127.0.0.1:{server.port}/v1"
            monkeypatch.setattr(config, "LLM_BASE", base)
            monkeypatch.setattr(config, "LLM_KEY", "k")
            monkeypatch.setattr(evaluate, "JUDGE_BASE", base)
            monkeypatch.setattr(evaluate, "JUDGE_KEY", "k")
            await evaluate.main("rule", False, None, True, out, gap=5)
            return await evaluate.main("rag glm-4-flash", True, "glm-4-flash", True, out, gap=5)
    waits = []

    async def wait(seconds):
        waits.append(seconds)
    monkeypatch.setattr(evaluate, "asyncio", SimpleNamespace(sleep=wait))
    s = asyncio.run(go())
    assert s["correct"] != "未评" and s["timeout"].startswith("0%")
    results = json.loads((tmp_path / "eval" / "results.json").read_text(encoding="utf-8"))
    assert set(results) == {"rule", "rag glm-4-flash"}
    rag_rows = results["rag glm-4-flash"]["rows"]
    assert any(r["route"] == "rag" for r in rag_rows)
    # --gap waits only after the questions that called the model, never in the rule run.
    assert waits and set(waits) == {5} and len(waits) == sum(r["rag"] not in ("-", "skipped", "cached", "no chunks") for r in rag_rows)
    text = out.read_text(encoding="utf-8")
    assert "| rule | " in text and "| rag glm-4-flash | " in text

    labels = tmp_path / "labels.jsonl"
    first = next(r for r in rag_rows if r["answerable"])
    labels.write_text(json.dumps({"id": first["id"], "run": "rag glm-4-flash", "correct": first["correct"]}) + "\n")
    assert evaluate.agreement(results, labels) == "100%（1/1）"


def test_rag_status_reads_the_log_detail():
    assert evaluate.rag_status("rag", "chunks 1,2 ok 300t 1.2s") == "ok"
    assert evaluate.rag_status("miss", " | rag chunks 1 timeout 8.0s") == "timeout"
    assert evaluate.rag_status("qa", "qa#2 0.43 (weak) | rag chunks 3 uncited 200t 1.0s") == "uncited"
    assert evaluate.rag_status("hub", "official_faq") == "-"
    assert evaluate.rag_status("rag", "chunks 1,2 ok cut 1 500t 1.5s") == "cut"
    assert evaluate.rag_status("miss", " | rag chunks 1 unsupported 500t 1.5s") == "unsupported"


def test_baseline_and_reworded_runs_sit_next_to_the_rules(kb, tmp_path):
    out = tmp_path / "EVAL.md"
    rule = asyncio.run(evaluate.main("rule", False, None, False, out, variants=True))
    base = asyncio.run(evaluate.main("baseline top1", False, None, False, out, baseline=True))
    results = json.loads((tmp_path / "eval" / "results.json").read_text(encoding="utf-8"))
    assert results["baseline top1"]["mode"] == "baseline"
    rows = results["rule"]["rows"]
    originals = [r for r in rows if not r.get("variant_of")]
    assert len(originals) == len(evaluate.load_questions())
    assert any(r.get("mr") == "MR3" for r in rows) and any(r.get("mr") in ("MR1", "MR2") for r in rows)
    # The headline numbers count the original wording only, so a reworded run is comparable with an old one.
    assert rule["answered"].endswith(f"/{sum(q['answerable'] for q in evaluate.load_questions())}）")
    assert rule["reworded"] != "-" and base["reworded"] == "-"
    # Retrieval alone replies whenever it finds any page, so it leaves fewer unanswerable questions alone.
    abstained = lambda run: sum(r["reply"] is None for r in results[run]["rows"]
                                if not r["answerable"] and not r.get("variant_of"))
    assert abstained("baseline top1") <= abstained("rule")
    text = out.read_text(encoding="utf-8")
    assert "| baseline top1 | " in text and "换说法仍带对链接" in text


def test_wilson_interval_shows_how_little_seven_questions_say():
    lo, hi = evaluate.wilson(6, 7)
    assert 0.45 < lo < 0.55 and 0.95 < hi <= 1.0
    assert evaluate._pct_ci(1, 7).startswith("14%（1/7，")
    assert evaluate._pct_ci(0, 0) == "-"
    old = [{"id": "q1", "answerable": True, "reply": "x", "link_in_reply": True, "retrieval_hit": True,
            "rag": "-", "seconds": 0.1}]
    assert evaluate.consistency(old) == "-"        # runs stored before --variants have no rewordings


def test_eval_never_saves_into_the_knowledge_base(kb, tmp_path, monkeypatch):
    from wxbot import websearch
    saved = []
    monkeypatch.setattr(websearch, "record_auto_learn", lambda *a, **kw: saved.append(a))

    async def fake_answer(self, question, budget_s=None, *, allow_auto=True, context=""):
        assert allow_auto is False
        return None, "miss", ""
    monkeypatch.setattr(evaluate.Brain, "answer", fake_answer)
    asyncio.run(evaluate.main("rule", False, None, False, tmp_path / "EVAL.md"))
    assert saved == []


def test_eval_rows_keep_their_own_curated_checks(kb, tmp_path, monkeypatch):
    """The answer runs in a task of its own, and each row gets only the entries of its own question."""
    n = 0

    async def fake_answer(self, question, budget_s=None, *, allow_auto=True, context=""):
        nonlocal n
        n += 1
        this = n

        async def inner():
            if this <= 2:
                evaluate.curated_checks.get().append({"by": "low", "dropped": this})
        await asyncio.create_task(inner())
        return None, "miss", ""
    monkeypatch.setattr(evaluate.Brain, "answer", fake_answer)
    asyncio.run(evaluate.main("rule", False, None, False, tmp_path / "EVAL.md"))
    rows = json.loads((tmp_path / "eval" / "results.json").read_text(encoding="utf-8"))["rule"]["rows"]
    assert [r["curated"] for r in rows[:3]] == [[{"by": "low", "dropped": 1}], [{"by": "low", "dropped": 2}], None]


def test_eval_leaves_the_web_layers_out_unless_asked(kb, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TAVILY_KEY", "tvly-x")
    monkeypatch.setattr(config, "AI_LIFE", True)
    asyncio.run(evaluate.main("rule", False, None, False, tmp_path / "EVAL.md"))
    assert config.TAVILY_KEY == "" and config.AI_LIFE is False
    results = json.loads((tmp_path / "eval" / "results.json").read_text(encoding="utf-8"))
    assert results["rule"]["mode"] == "rule"


# -- long runs on a free tier -----------------------------------------------------------------------------

def test_a_stopped_run_goes_on_where_it_stopped(kb, tmp_path, monkeypatch):
    asked = []

    async def answer(self, question, budget_s=None, *, allow_auto=True, context=""):
        if len(asked) == 10:
            raise KeyboardInterrupt                    # the run is stopped after ten questions
        asked.append(question)
        return None, "miss", ""
    monkeypatch.setattr(evaluate.Brain, "answer", answer)
    out = tmp_path / "EVAL.md"
    with pytest.raises(KeyboardInterrupt):
        asyncio.run(evaluate.main("rule", False, None, False, out))
    progress = tmp_path / "eval" / "progress" / "rule.jsonl"
    assert len(progress.read_text(encoding="utf-8").splitlines()) == 10

    asked.clear()
    monkeypatch.setattr(evaluate.Brain, "answer", lambda *a, **kw: _miss())
    asyncio.run(evaluate.main("rule", False, None, False, out))
    rows = json.loads((tmp_path / "eval" / "results.json").read_text(encoding="utf-8"))["rule"]["rows"]
    assert len(rows) == len(evaluate.load_questions()) and len({r["id"] for r in rows}) == len(rows)
    # Kept: the same run with a bigger --sample only asks the new questions; --fresh starts over.
    assert len(progress.read_text(encoding="utf-8").splitlines()) == len(rows)
    counted = []

    async def count(self, question, budget_s=None, *, allow_auto=True, context=""):
        counted.append(question)
        return None, "miss", ""
    monkeypatch.setattr(evaluate.Brain, "answer", count)
    asyncio.run(evaluate.main("rule", False, None, False, out))
    assert counted == []                               # all done already: nothing is asked twice
    asyncio.run(evaluate.main("rule", False, None, False, out, fresh=True))
    assert len(counted) == len(rows)


async def _miss():
    return None, "miss", ""


def test_a_rate_limit_is_waited_out_and_not_counted_as_an_answer(kb, tmp_path, monkeypatch):
    from wxbot import llm
    tries: dict[str, int] = {}

    async def answer(self, question, budget_s=None, *, allow_auto=True, context=""):
        tries[question] = tries.get(question, 0) + 1
        if tries[question] == 1:
            llm.RATE_LIMITED += 1                      # what llm.chat does on a 429
            llm.LAST_RETRY_AFTER = 7.0
            return None, "miss", "| rag error HTTP 429"
        return "答案 https://example.com", "rag", "ok"
    monkeypatch.setattr(evaluate.Brain, "answer", answer)
    waits = []

    async def wait(seconds):
        waits.append(seconds)
    monkeypatch.setattr(evaluate, "asyncio", SimpleNamespace(sleep=wait))
    asyncio.run(evaluate.main("rule", False, None, False, tmp_path / "EVAL.md"))
    rows = json.loads((tmp_path / "eval" / "results.json").read_text(encoding="utf-8"))["rule"]["rows"]
    assert all(r["route"] == "rag" for r in rows)
    assert waits and set(waits) == {7.0}


def test_eval_leaves_the_live_bot_its_share_of_the_quota(monkeypatch):
    from wxbot import llm
    waits = []

    async def wait(seconds):
        waits.append(seconds)
    monkeypatch.setattr(evaluate, "asyncio", SimpleNamespace(sleep=wait))
    monkeypatch.setattr(config, "LLM_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setattr(llm, "QUOTA", {"qwen/qwen3.8-27b": {"requests": 250, "tokens": 8000},
                                       "openai/gpt-oss-20b": {"requests": 250, "tokens": 1000}})
    asyncio.run(evaluate._mind_quota(["openai/gpt-oss-20b"]))
    assert waits == []                                 # nobody else uses that one
    asyncio.run(evaluate._mind_quota(["qwen/qwen3.8-27b"]))
    assert waits == [evaluate.QUOTA_WAIT_S]            # 250 left, 300 kept for students
    llm.QUOTA["qwen/qwen3.8-27b"] = {"requests": 900, "tokens": 3000}
    asyncio.run(evaluate._mind_quota(["qwen/qwen3.8-27b"]))
    assert waits[-1] == 30                             # half a minute's tokens kept as well


def test_the_model_client_reports_a_rate_limit_and_the_quota_left(monkeypatch):
    from wxbot import llm

    async def completions(request):
        return web.Response(status=429, text="rate limit", headers={
            "retry-after": "12", "x-ratelimit-remaining-requests": "42", "x-ratelimit-remaining-tokens": "100",
            "x-ratelimit-reset-requests": "2m59.56s"})
    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)
    monkeypatch.setattr(llm, "QUOTA", {})
    before = llm.RATE_LIMITED

    async def go():
        async with TestServer(app) as server:
            import aiohttp
            async with aiohttp.ClientSession() as http:
                await llm.chat(http, [{"role": "user", "content": "x"}], timeout=5, model="m",
                               base=f"http://127.0.0.1:{server.port}/v1", key="k", extra={})
    with pytest.raises(llm.RateLimited) as exc:
        asyncio.run(go())
    assert isinstance(exc.value, llm.LLMError) and exc.value.retry_after == 12
    assert llm.RATE_LIMITED == before + 1
    assert llm.QUOTA["m"] == {"requests": 42, "tokens": 100, "reset_requests": 179.56}


def test_eval_stays_under_its_share_of_the_daily_tokens(tmp_path, monkeypatch):
    from wxbot import llm
    waits = []

    async def wait(seconds):
        waits.append(seconds)
        # half a day later, the old use has left the 24 hour window
        log.write_text(json.dumps({"at": 1, "model": "qwen/qwen3.8-27b", "tokens": 119000}) + "\n")
    monkeypatch.setattr(evaluate, "asyncio", SimpleNamespace(sleep=wait))
    monkeypatch.setattr(config, "LLM_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setattr(llm, "QUOTA", {})
    log = tmp_path / "tokens.jsonl"
    monkeypatch.setattr(llm, "USAGE_LOG", log)
    llm.note_usage("qwen/qwen3.8-27b", 70000)
    llm.note_usage("qwen/qwen3.8-27b", 50000)          # 120000: all eval may take of the live bot's model
    llm.note_usage("openai/gpt-oss-20b", 150000)
    assert llm.used_today("qwen/qwen3.8-27b") == 120000
    asyncio.run(evaluate._mind_quota(["openai/gpt-oss-20b"]))
    assert waits == []                                 # 150000 of 190000 on a model the bot does not use
    asyncio.run(evaluate._mind_quota(["qwen/qwen3.8-27b"]))
    assert waits == [evaluate.QUOTA_WAIT_S]


def test_the_sample_is_fixed_and_a_bigger_one_holds_the_smaller():
    qs = evaluate.load_questions()
    small, big = evaluate.pick(qs, 10), evaluate.pick(qs, 25)
    assert len(small) == 10 and len(big) == 25
    assert {q["id"] for q in small} <= {q["id"] for q in big}
    assert evaluate.pick(qs, 10) == small and evaluate.pick(qs, None) == qs


def test_the_report_names_the_question_file_it_was_run_on(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    big = tmp_path / "data" / "eval" / "questions-big.jsonl"
    assert evaluate.question_label(big) == "data/eval/questions-big.jsonl"
    assert evaluate.question_label(evaluate.QUESTIONS) == "eval/questions.jsonl"
    assert evaluate.question_label(Path("/somewhere/else/mine.jsonl")) == "mine.jsonl"
    text = evaluate.report({}, 1208, "data/eval/questions-big.jsonl")
    assert "Questions: `data/eval/questions-big.jsonl`" in text and "1208 questions" in text
    assert "Questions: `eval/questions.jsonl`" in evaluate.report({}, 50)
