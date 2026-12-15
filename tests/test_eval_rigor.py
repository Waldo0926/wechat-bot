"""Offline tests for blind evaluation, judge bias controls, selective metrics, and ablations."""
from __future__ import annotations

import asyncio
import csv
import json

from aiohttp import web
from aiohttp.test_utils import TestServer

from wxbot import chunks, config, evaluate, hub, study
from wxbot.kb import KB


def _row(
    qid: str,
    reply: str | None,
    link: bool,
    correct: int | None = None,
    *,
    answerable: bool = True,
    route: str = "rag",
    question: str = "",
    judges: dict[str, int] | None = None,
) -> dict:
    row = {
        "id": qid,
        "question": question or f"问题{qid}",
        "answerable": answerable,
        "route": route,
        "detail": "",
        "reply": reply,
        "seconds": 0.2,
        "retrieval_hit": True,
        "link_in_reply": link,
        "rag": "ok" if reply else "unsure",
        "correct": correct,
    }
    if judges is not None:
        row["judges"] = judges
    return row


def test_blind_export_strips_leaky_columns_and_roundtrips_bias_audit(tmp_path):
    qs = [
        {"id": "q1", "expected_points": ["要点一"]},
        {"id": "q2", "expected_points": ["要点二"]},
        {"id": "q3", "expected_points": ["要点三"]},
        {"id": "q4", "expected_points": ["要点四"]},
    ]
    results = {
        "rag a": {
            "model": "gemma4:26b",
            "judge": "gemma4:26b",
            "rows": [
                _row("q1", "「在 WES 选课。」[1]", True, 1),
                _row("q2", "「错误回答。」[1]", False, 1),  # judge FP
                _row("q3", "「其实是对的。」[1]", True, 0),  # judge FN
                _row("q4", None, False, 0),
                _row("q5", None, False, None, answerable=False),
            ],
        },
        "rule": {
            "model": None,
            "judge": "gemma4:26b",
            "rows": [
                _row("q1", "「在 WES 选课。」[1]", True, 1),
                _row("q2", None, False, 0),
                _row("q3", "「其实是对的。」[1]", True, 1),
                _row("q4", None, False, 0),
                _row("q5", "「胡乱回答。」", False, None, answerable=False),
            ],
        },
    }
    csv_path = tmp_path / "blind.csv"
    key_path = tmp_path / "blind.key.json"
    n = study.export_blind(results, ["rag a", "rule"], csv_path, key_path, questions=qs, seed=42)
    assert n == 8

    text = csv_path.read_text(encoding="utf-8-sig")
    assert "rag a" not in text and "裁判打分" not in text
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8-sig")))
    assert list(rows[0].keys()) == study.BLIND_COLS

    key_items = json.loads(key_path.read_text(encoding="utf-8"))["items"]
    gold = {
        ("q1", "rag a"): ("1", ""),
        ("q2", "rag a"): ("0", "幻觉"),
        ("q3", "rag a"): ("1", ""),
        ("q4", "rag a"): ("0", "漏要点"),
        ("q1", "rule"): ("1", ""),
        ("q2", "rule"): ("0", "漏要点"),
        ("q3", "rule"): ("1", ""),
        ("q4", "rule"): ("0", "漏要点"),
    }
    for row in rows:
        meta = key_items[row["blind_id"]]
        mark, err = gold[(meta["id"], meta["run"])]
        row[study.BLIND_COLS[4]] = mark
        row[study.BLIND_COLS[5]] = err
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=study.BLIND_COLS)
        w.writeheader()
        w.writerows(rows)

    labels_path = tmp_path / "labels.jsonl"
    imp = study.import_blind(csv_path, key_path, labels_path, rater="owner")
    assert imp["added_or_changed"] == 8 and imp["skipped"] == 0
    assert imp["error_types"] == {"幻觉": 1, "漏要点": 3}

    bias = study.judge_bias_report(results, labels_path, run="rag a")
    assert bias is not None
    assert (bias["tp"], bias["tn"], bias["fp"], bias["fn"]) == (1, 1, 1, 1)
    assert bias["agreement"] == 0.5
    assert bias["bias_delta"] == 0.0
    assert bias["error_types"]["幻觉"] == 1


def test_rogan_gladen_and_inter_rater_kappa(tmp_path):
    results = {
        "r1": {
            "model": "qwen/qwen3.8-27b",
            "judge": "qwen/qwen3.8-27b",
            "rows": [
                _row("q1", "a", True, 1),
                _row("q2", "b", True, 1),
                _row("q3", "c", True, 1),
                _row("q4", "d", False, 0),
            ],
        }
    }
    labels = tmp_path / "labels.jsonl"
    records = [
        {"id": "q1", "run": "r1", "correct": 1, "rater": "owner"},
        {"id": "q2", "run": "r1", "correct": 1, "rater": "owner"},
        {"id": "q3", "run": "r1", "correct": 0, "rater": "owner"},
        {"id": "q4", "run": "r1", "correct": 0, "rater": "owner"},
        {"id": "q1", "run": "r1", "correct": 1, "rater": "peer"},
        {"id": "q2", "run": "r1", "correct": 1, "rater": "peer"},
        {"id": "q3", "run": "r1", "correct": 0, "rater": "peer"},
        {"id": "q4", "run": "r1", "correct": 0, "rater": "peer"},
    ]
    labels.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    bias = study.judge_bias_report(results, labels, run="r1")
    assert bias is not None
    assert bias["inter_rater_n"] == 4 and bias["inter_rater_kappa"] == 1.0
    assert bias["sensitivity"] == 1.0 and bias["specificity"] == 0.5
    assert round(bias["rogan_gladen"], 2) == 0.5


def test_same_model_family_fleiss_kappa_and_mcnemar_exact():
    assert study.same_model_family("gemma4:26b", "gemma4:26b")
    assert study.same_model_family("groq/qwen/qwen3.8-27b", "qwen3.5-plus")
    assert not study.same_model_family("gemma4:26b", "glm-4-flash")
    assert not study.same_model_family(None, "glm-4-flash")

    assert study.fleiss_kappa([[1, 1, 1], [0, 0, 0], [1, 1, 1], [0, 0, 0]]) == 1.0
    assert study.fleiss_kappa([[1, 1, 1], [1, 1, 1]]) is None
    fk = study.fleiss_kappa([[1, 1, 0], [0, 0, 1], [1, 1, 1], [0, 0, 0]])
    assert fk is not None and 0.0 < fk < 1.0

    assert study.mcnemar_p(0, 0) == 1.0
    assert study.mcnemar_p(5, 5) == 1.0
    assert abs(study.mcnemar_p(10, 0) - (2.0 * (0.5 ** 10))) < 1e-12
    assert 0.0 < study.mcnemar_p(600, 500) < 0.01


def test_selective_metrics_campus_leakage_and_ablation_report():
    base_rows = [
        _row("q1", "「马来西亚校区按此办理。」", True, 1, question="续签怎么办"),
        _row("q2", "「你的 CoE 会被取消。」", True, 0, question="休学有什么影响"),  # AU leak!
        _row("q3", None, False, 0, question="转专业条件"),
        _row("u1", None, False, None, answerable=False, question="谁教 FIT2102"),
        _row("u2", "「澳洲校区（澳大利亚的规定，马来西亚校区不一定一样）：\nCoE 问题请看链接。」", False, None, answerable=False, question="明天食堂吃什么"),
    ]
    comp_rows = [
        _row("q1", "「马来西亚校区按此办理。」", True, 1, question="续签怎么办"),
        _row("q2", "「休学前需先提交申请。」", True, 1, question="休学有什么影响"),
        _row("q3", "「转专业需满足 WAM 要求。」", True, 1, question="转专业条件"),
        _row("u1", None, False, None, answerable=False, question="谁教 FIT2102"),
        _row("u2", None, False, None, answerable=False, question="明天食堂吃什么"),
    ]
    sel = study.selective_metrics(comp_rows)
    assert sel["coverage"] == 1.0
    assert sel["selective_accuracy"] == 1.0
    assert sel["false_answer_risk"] == 0.0
    assert sel["abstention_f1"] == 1.0

    leak = study.audit_campus_leakage(base_rows)
    assert leak["leaked"] == 1 and leak["ids"] == ["q2"]
    assert study.audit_campus_leakage(comp_rows)["leaked"] == 0

    results = {
        "base": {"rows": base_rows, "model": "gemma4:26b", "judge": "glm-4-flash"},
        "opt": {"rows": comp_rows, "model": "gemma4:26b", "judge": "glm-4-flash"},
    }
    md = study.ablation_report(results, "base", ["opt"])
    assert "消融实验对比" in md
    assert "+33.3pp" in md and "1/3" in md and "0/3" in md
    diff_md = study.diff_runs(results, "base", "opt")
    assert "McNemar 精确 p 值" in diff_md


def test_rejudge_run_and_judge_audit_with_cross_family_fake_judge(tmp_path, monkeypatch):
    async def completions(request):
        body = await request.json()
        prompt = body["messages"][1]["content"]
        ans = "1" if "WES" in prompt else "0"
        return web.json_response({"choices": [{"message": {"content": ans}}], "usage": {}})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)

    results = {
        "r1": {
            "model": "gemma4:26b",
            "judge": "gemma4:26b",
            "rows": [
                _row("q1", "在 WES 选课", True, 1, judges={"gemma4:26b": 1}),
                _row("q2", "错误回复", False, 1, judges={"gemma4:26b": 1}),
            ],
        }
    }
    qs = [
        {"id": "q1", "question": "怎么选课", "expected_points": ["WES"]},
        {"id": "q2", "question": "怎么退课", "expected_points": ["截止日期"]},
    ]

    async def go():
        import aiohttp
        async with TestServer(app) as srv:
            base = f"http://127.0.0.1:{srv.port}/v1"
            async with aiohttp.ClientSession() as http:
                res1 = await evaluate.rejudge_run(
                    results, "r1", http, qs, judge_model="deepseek-chat", judge_base=base, judge_key="k"
                )
                res2 = await evaluate.rejudge_run(
                    results, "r1", http, qs, judge_model="glm-4-flash", judge_base=base, judge_key="k",
                    aggregate="majority"
                )
                return res1, res2

    r1, r2 = asyncio.run(go())
    assert r1["scored"] == 2 and r2["scored"] == 2
    assert results["r1"]["rows"][1]["correct"] == 0
    md = study.judge_audit_markdown(results, "r1", tmp_path / "no-labels.jsonl")
    assert "⚠ 同源裁判" in md and "跨家族" in md and "Fleiss' kappa" in md


def test_eval_ablation_presets_isolated_and_reversible(tmp_path, monkeypatch):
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
    monkeypatch.setattr(config, "RAG_PICK", "quote")

    kb = KB(config.DB_FILE)
    kb.add_qa("交学费方式", "在 WES 在线缴纳学费，请注意截止日期。", "https://example.com/fees")
    asyncio.run(chunks.build(kb, None, None, sources=("qa",)))

    qs_path = tmp_path / "qs.jsonl"
    qs_path.write_text(
        json.dumps(
            {
                "id": "t1",
                "question": "交学费超过截止日期还可以补缴吗",
                "answerable": True,
                "expected_urls": ["https://example.com/fees"],
                "expected_points": ["WES"],
                "tags": ["test"],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    async def completions(request):
        body = await request.json()
        sys_p = body["messages"][0]["content"]
        # Respond with verbatim quote when verify_quotes=True vs unquoted hallucinated summary when verify_quotes=False.
        txt = "[1] 在 WES 在线缴纳学费，请注意截止日期。" if "编号" not in sys_p else "[1.1]"
        return web.json_response({"choices": [{"message": {"content": txt}}], "usage": {}})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)

    async def run_all():
        async with TestServer(app) as srv:
            base = f"http://127.0.0.1:{srv.port}/v1"
            monkeypatch.setattr(config, "LLM_BASE", base)
            monkeypatch.setattr(config, "LLM_KEY", "k")
            out = tmp_path / "EVAL.md"
            await evaluate.main("no-rules-ids", True, "gemma4:26b", False, out, qs_path, ablation="no-rules")
            await evaluate.main("pick-ids", True, "gemma4:26b", False, out, qs_path, ablation="pick-ids")
            await evaluate.main("no-qg", True, "gemma4:26b", False, out, qs_path, ablation="no-quotegate")
            return out.read_text(encoding="utf-8")

    report_md = asyncio.run(run_all())
    assert config.RAG_PICK == "quote"  # restored after pick-ids!
    stored = json.loads((tmp_path / "eval" / "results.json").read_text(encoding="utf-8"))
    assert stored["no-rules-ids"]["ablation"] == "no-rules"
    assert stored["no-rules-ids"]["rows"][0]["route"] == "rag"
    assert stored["no-qg"]["rows"][0]["detail"].find("raw") >= 0
    assert "ablation `no-rules`" in report_md
