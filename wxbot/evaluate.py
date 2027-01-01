"""`python -m wxbot eval`: the rules against the RAG answer on a fixed question set (eval/questions.jsonl).

Each run is stored under a name in data/eval/results.json, and docs/EVAL.md is written again from every
stored run, so models tried on different days end up in one table. What is measured:

- retrieval hit@5: one of the question's expected links is among the top 5 chunks (the same for every run);
- link in reply: the reply contains an expected link;
- answered / correct: a reply at all, and one a judge model marks as covering the expected points
  (`--judge`; the judge is fixed by WXBOT_JUDGE_* so that runs with different models are comparable);
- for questions nothing answers: the share left unanswered (a miss is the right outcome there);
- for the RAG answer: replies dropped for citing nothing or saying "不确定", timeouts, errors;
- time per question P50 / P95, and the share over 4 s (a 公众号 reply over 4 s arrives with the next message).

Optional human labels in eval/labels.jsonl ({"id", "run", "correct"}) give the judge's agreement with them.

Two additions that make the numbers easier to trust (after Tian et al., "Revisiting the Evaluation of Deep
Learning-Based Compiler Testing", IJCAI 2023, where a plain baseline beat the methods it was meant to lose to):

- `--baseline`: no rules and no model, only the link of the top retrieved chunk. What the bot does on top of
  plain retrieval is the gap between this row and the others. It replies whenever retrieval finds any page,
  so it rarely leaves an unanswerable question alone.
- `--variants`: every answerable question is also asked reworded (wxbot/metamorphic.py: synonyms, English
  words, an unrelated remark in front). The column is the share of rewordings that still get the expected
  link, counted only for questions whose original wording got it.

The rates over a few questions (7 with no answer, about 43 judged) carry a 95% Wilson interval, so that
"14% against 86%" is read as 1 of 7 against 6 of 7.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import statistics
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import asyncio

import aiohttp

from . import config, embed, hub, llm, metamorphic, rerank
from .brain import MP_BUDGET_S, Brain
from .kb import KB
from .rag import Rag, curated_checks
from .retrieve import Retriever

QUESTIONS = Path(__file__).resolve().parent.parent / "eval" / "questions.jsonl"
LABELS = QUESTIONS.parent / "labels.jsonl"
OVER_S = 4.0
# Requests a day kept free on the live bot's own model (WXBOT_LLM_MODEL) while eval runs on it. Groq's free
# tier gives each model 1000 a day and adds them back a little at a time, so a long run waits for them
# instead of taking the students' share.
RESERVE = int(os.environ.get("WXBOT_EVAL_RESERVE", "300"))
OTHER_RESERVE = 20
# And tokens a minute on that model: the free tier allows 8000, and a student asking while eval has just used
# them all would get a 429 and be forwarded instead of answered. Eval waits until this many are back.
TOKEN_RESERVE = int(os.environ.get("WXBOT_EVAL_TOKEN_RESERVE", "4000"))
# And tokens a day, which Groq also caps at 200000 per model. The live bot used about 10000 on an ordinary day
# and 57740 on its busiest (orientation, 2026-11-01), so eval takes at most 120000 a day of its model and
# leaves it 80000. Other models are the eval's own and may be used up to just under the cap.
LIVE_DAILY_TOKENS = int(os.environ.get("WXBOT_EVAL_LIVE_DAILY_TOKENS", "120000"))
DAILY_TOKENS = int(os.environ.get("WXBOT_EVAL_DAILY_TOKENS", "190000"))
USAGE = "tokens.jsonl"
QUOTA_WAIT_S = 1800
MAX_TRIES = 30
log = logging.getLogger(__name__)

JUDGE_BASE = os.environ.get("WXBOT_JUDGE_BASE", "") or config.LLM_BASE
JUDGE_KEY = os.environ.get("WXBOT_JUDGE_KEY", "") or config.LLM_KEY
JUDGE_MODEL = os.environ.get("WXBOT_JUDGE_MODEL", "glm-4-flash")
# A reasoning model (Groq's openai/gpt-oss-*) spends its output tokens thinking before it says 1 or 0, so it
# needs more than the 5 tokens glm-4-flash does, and maybe {"reasoning_effort": "low"} in WXBOT_JUDGE_EXTRA.
JUDGE_MAX_TOKENS = int(os.environ.get("WXBOT_JUDGE_MAX_TOKENS", "5"))
JUDGE_EXTRA = json.loads(os.environ.get("WXBOT_JUDGE_EXTRA", "") or "{}")
# The bot answers with sentences copied out of its sources. Told only "只给链接…算不正确", gemma4:26b marked 11% of
# the replies that quote every expected point word for word as wrong, saying they "only copy the source" (2026-12-06,
# 127 of 1143); judged again with this prompt, 120 of those were right and none of 39 right ones turned wrong.
JUDGE_SYSTEM = (
    "你是评分员，判断一个问答机器人的回答对不对。给你问题、参考要点和机器人的回答。"
    "这个机器人的回答方式是原样摘录资料里的句子并附上来源链接，这是正常格式，不要因为它是摘录、没有用自己的话回答就判错。"
    "只看摘出的内容：说出了每一条参考要点的意思，并且没有和要点矛盾的内容，就算正确；问题里参考要点没有涉及的部分不用管。"
    "只给链接、摘出的句子没有说出要点，算不正确。只输出一个数字：1 表示正确，0 表示不正确。"
)


@dataclass
class Row:
    id: str
    question: str
    answerable: bool
    route: str
    detail: str
    reply: str | None
    seconds: float
    retrieval_hit: bool
    link_in_reply: bool
    rag: str                    # ok | cut | uncited | unsure | unsupported | fragment | timeout | error | no chunks | cached | skipped | - (not asked)
    correct: int | None = None  # the judge's 0/1, None when not judged
    variant_of: str | None = None   # with --variants: the id of the question this one rewords
    mr: str | None = None           # and the relation used (metamorphic.py)
    curated: list[dict] | None = None   # each curated-or-other decision made for this question (rag.curated_checks)
    top: float | None = None        # the reranker's best score, also when RERANK_MIN dropped every passage; None
                                    # without a reranker or with a local one, whose raw logits are on another scale


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _keys(urls: list[str]) -> set[str]:
    return {hub._url_key(u) for u in urls}


def links_in(text: str | None) -> set[str]:
    return {hub._url_key(u) for u in hub._URL.findall(text or "")}


def rag_status(route: str, detail: str) -> str:
    if route == "rag":
        return "cached" if detail.endswith("cached") else "cut" if " ok cut " in detail else "ok"
    m = re.search(r"\| rag (.*)$", detail)
    if not m:
        return "-"
    for word in ("timeout", "uncited", "unsure", "unsupported", "fragment", "error", "no chunks", "skipped"):
        if word in m.group(1):
            return word
    return m.group(1)


def _judge_with(
    http: aiohttp.ClientSession,
    q: dict,
    reply: str,
    *,
    judge_model: str | None = None,
    judge_base: str | None = None,
    judge_key: str | None = None,
    judge_max_tokens: int | None = None,
    judge_extra: dict | None = None,
) -> Any:
    points = "\n".join(f"- {p}" for p in q["expected_points"])

    async def _call() -> int | None:
        try:
            got = await llm.chat(
                http,
                [
                    {"role": "system", "content": JUDGE_SYSTEM},
                    {
                        "role": "user",
                        "content": f"问题：{q['question']}\n参考要点：\n{points}\n\n机器人的回答：\n{reply[:1500]}",
                    },
                ],
                timeout=30,
                model=judge_model or JUDGE_MODEL,
                max_tokens=JUDGE_MAX_TOKENS if judge_max_tokens is None else judge_max_tokens,
                base=JUDGE_BASE if judge_base is None else judge_base,
                key=JUDGE_KEY if judge_key is None else judge_key,
                extra=JUDGE_EXTRA if judge_extra is None else judge_extra,
            )
        except (llm.LLMError, TimeoutError):
            return None
        m = re.search(r"[01]", got.text)
        return int(m.group(0)) if m else None

    return _call()


async def judge(http: aiohttp.ClientSession, q: dict, reply: str) -> int | None:
    return await _judge_with(http, q, reply)


ABLATIONS = (
    "full",
    "no-rules",
    "lexical-only",
    "no-rerank",
    "no-abstain-guard",
    "pick-quotes",
    "pick-ids",
    "no-quotegate",
)


def _asks(questions: list[dict], variants: bool) -> list[tuple[dict, str, str | None, str]]:
    """(question, id, relation, text): every question, then with variants its rewordings."""
    out = []
    for q in questions:
        out.append((q, q["id"], None, q["question"]))
        if variants and q["answerable"]:
            for k, (mr, text) in enumerate(metamorphic.variants(q["question"]), 1):
                out.append((q, f"{q['id']}~{k}", mr, text))
    return out


async def _mind_quota(models: list[str]) -> None:
    """Wait while a model has no more requests or tokens left today than it must keep."""
    for m in models:
        cap = LIVE_DAILY_TOKENS if m == config.LLM_MODEL else DAILY_TOKENS
        while (used := llm.used_today(m)) >= cap:
            log.info("eval: %s used %d of the %d tokens eval may take in 24 hours; waiting %d min", m, used, cap,
                     QUOTA_WAIT_S // 60)
            await asyncio.sleep(QUOTA_WAIT_S)
        keep = RESERVE if m == config.LLM_MODEL else OTHER_RESERVE
        while llm.QUOTA.get(m, {}).get("requests", keep + 1) <= keep:
            log.info("eval: %s has %d requests left today, keeping %d; waiting %d min", m,
                     llm.QUOTA[m]["requests"], keep, QUOTA_WAIT_S // 60)
            await asyncio.sleep(QUOTA_WAIT_S)
            llm.QUOTA[m]["requests"] = keep + 1        # the next call says how many there really are
        if m == config.LLM_MODEL and llm.QUOTA.get(m, {}).get("tokens", TOKEN_RESERVE) < TOKEN_RESERVE:
            # Tokens come back within the minute; half a minute is about what half the limit takes.
            await asyncio.sleep(30)
            llm.QUOTA[m]["tokens"] = TOKEN_RESERVE


async def _retrying(call, what: str):
    """Run call() again while it hit a 429. A rate limit is not an answer: counted as one, a run on the free
    tier would measure the limit, not the model."""
    for _ in range(MAX_TRIES):
        before = llm.RATE_LIMITED
        got = await call()
        if llm.RATE_LIMITED == before:
            return got
        wait = min(max(llm.LAST_RETRY_AFTER, 5.0), 3600.0)
        log.info("eval: %s hit a rate limit, again in %.0fs", what, wait)
        await asyncio.sleep(wait)
    return got


def load_progress(path: Path | None) -> dict[str, dict]:
    if not path or not path.exists():
        return {}
    done = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            done[d["id"]] = d
    return done


async def run(kb: KB, http: aiohttp.ClientSession, questions: list[dict], *, use_rag: bool,
              model: str | None = None, with_judge: bool = False, gap: float = 0.0,
              variants: bool = False, baseline: bool = False, progress: Path | None = None,
              ablation: str = "full") -> list[Row]:
    """progress: a file each finished question is added to at once, so a run that stops (a day's quota, a
    restart) goes on from there the next time with the same name, and nothing is asked twice."""
    if ablation not in ABLATIONS:
        raise ValueError(f"unknown ablation {ablation!r}; choose from {', '.join(ABLATIONS)}")
    embedder = None if ablation == "lexical-only" else embed.load()
    reranker = None if ablation == "no-rerank" else rerank.load()
    base_retriever = Retriever(kb, embedder, reranker)

    class _EvalRetriever:
        """Avoid running the exact same search twice per eval question (once for Hit@5, once inside Brain)."""
        def __init__(self, inner: Retriever):
            self._inner = inner
            self._last: tuple[str, list] | None = None

        def search(self, question: str, limit: int = 5, *a, **kw):
            if not a and not kw and self._last and self._last[0] == question and len(self._last[1]) >= limit:
                return self._last[1][:limit]
            res = self._inner.search(question, limit, *a, **kw)
            if not a and not kw:
                self._last = (question, res)
            return res

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

    prev_pick = config.RAG_PICK
    if ablation == "pick-quotes":
        config.RAG_PICK = "quote"
    elif ablation == "pick-ids":
        config.RAG_PICK = "ids"

    try:
        retriever = _EvalRetriever(base_retriever)
        rag = (
            Rag(kb, http, retriever, model, cache=False, verify_quotes=(ablation != "no-quotegate"))
            if use_rag and not baseline
            else None
        )
        brain = Brain(
            kb,
            http,
            set(),
            rag,
            skip_rules=(ablation == "no-rules"),
            suppress_weak_on_unsure=(ablation != "no-abstain-guard"),
        )
        models = ([model or config.LLM_MODEL] if rag else []) + ([JUDGE_MODEL] if with_judge else [])
        done = load_progress(progress)
        if progress:
            progress.parent.mkdir(parents=True, exist_ok=True)
        asks = _asks(questions, variants)
        rows = []
        for n, (q, qid, mr, text) in enumerate(asks, 1):
            if qid in done:
                rows.append(Row(**done[qid]))
                continue
            await _mind_quota(models)
            all_hits = retriever.search(text, max(5, config.RAG_LIMIT))
            hits = all_hits[:5]

            async def ask():
                start = time.monotonic()
                if baseline:
                    top = next((h.url for h in hits if h.url), None)
                    return top, "retrieval" if top else "miss", "top1", 0.0
                # As on the 公众号: a question the rules answered may only wait for what is left of the reply budget.
                # allow_auto=False: eval runs on the live knowledge base, and an answer found on the web or by the
                # AI life layer must not be saved into it as a new Q&A because a test question asked it.
                reply, route, detail = await brain.answer(text, MP_BUDGET_S, allow_auto=False)
                return reply, route, detail, time.monotonic() - start

            checks: list[dict] = []
            token = curated_checks.set(checks)
            try:
                reply, route, detail, seconds = await _retrying(ask, qid)
            finally:
                curated_checks.reset(token)
            want = _keys(q["expected_urls"])
            row = Row(qid, text, q["answerable"], route, detail, reply, round(seconds, 2),
                      bool(want & {hub._url_key(h.url) for h in hits if h.url}), bool(want & links_in(reply)),
                      rag_status(route, detail), variant_of=q["id"] if mr else None, mr=mr,
                      curated=list(checks) or None,
                      top=getattr(all_hits, "top", None) if getattr(all_hits, "top_prob", True) else None)
            if with_judge and q["answerable"] and not mr:
                row.correct = (await _retrying(lambda: judge(http, q, reply), f"judge {qid}")) if reply else 0
            rows.append(row)
            if progress:
                with progress.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(asdict(row), ensure_ascii=False) + "\n")
            if n % 50 == 0:
                log.info("eval: %d/%d asked", n, len(asks))
            if gap and row.rag not in ("-", "skipped", "cached", "no chunks"):
                # A free tier's tokens-per-minute limit would otherwise turn most of a run into 429 errors,
                # which measures the limit, not the model.
                await asyncio.sleep(gap)
        return rows
    finally:
        config.RAG_PICK = prev_pick


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%（{n}/{d}）" if d else "-"


def wilson(n: int, d: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for n successes out of d, as fractions."""
    if not d:
        return 0.0, 0.0
    p = n / d
    centre = (p + z * z / (2 * d)) / (1 + z * z / d)
    half = z * ((p * (1 - p) / d + z * z / (4 * d * d)) ** 0.5) / (1 + z * z / d)
    return max(0.0, centre - half), min(1.0, centre + half)


def _pct_ci(n: int, d: int) -> str:
    if not d:
        return "-"
    lo, hi = wilson(n, d)
    return f"{100 * n / d:.0f}%（{n}/{d}，区间 {100 * lo:.0f}% 至 {100 * hi:.0f}%）"


def _p(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


def consistency(rows: list[dict]) -> str:
    """Of the rewordings of questions whose own wording got the expected link, the share that still do."""
    ok = {r["id"] for r in rows if not r.get("variant_of") and r["link_in_reply"]}
    kept = [r for r in rows if r.get("variant_of") in ok]
    return _pct(sum(r["link_in_reply"] for r in kept), len(kept)) if kept else "-"


def summary(rows: list[dict]) -> dict[str, Any]:
    all_rows, rows = rows, [r for r in rows if not r.get("variant_of")]
    ans = [r for r in rows if r["answerable"]]
    unans = [r for r in rows if not r["answerable"]]
    judged = [r for r in ans if r.get("correct") is not None]
    asked = [r for r in rows if r["rag"] not in ("-", "skipped")]
    times = [r["seconds"] for r in rows]
    return {
        "retrieval": _pct(sum(r["retrieval_hit"] for r in ans), len(ans)),
        "link": _pct(sum(r["link_in_reply"] for r in ans), len(ans)),
        "answered": _pct(sum(r["reply"] is not None for r in ans), len(ans)),
        "correct": _pct_ci(sum(r["correct"] for r in judged), len(judged)) if judged else "未评",
        "abstain": _pct_ci(sum(r["reply"] is None for r in unans), len(unans)),
        "reworded": consistency(all_rows),
        "uncited": _pct(sum(r["rag"] == "uncited" for r in asked), len(asked)) if asked else "-",
        "unsure": _pct(sum(r["rag"] == "unsure" for r in asked), len(asked)) if asked else "-",
        "cut": _pct(sum(r["rag"] == "cut" for r in asked), len(asked)) if asked else "-",
        "unsupported": _pct(sum(r["rag"] in ("unsupported", "fragment") for r in asked), len(asked)) if asked else "-",
        "timeout": _pct(sum(r["rag"] in ("timeout", "error") for r in asked), len(asked)) if asked else "-",
        "p50": f"{statistics.median(times):.1f}s" if times else "-",
        "p95": f"{_p(times, 0.95):.1f}s",
        "over4": _pct(sum(t > OVER_S for t in times), len(times)),
    }


def agreement(results: dict[str, dict], labels_path: Path = LABELS) -> str | None:
    if not labels_path.exists():
        return None
    labels = [json.loads(line) for line in labels_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_item: dict[tuple[str, str], dict[str, int]] = {}
    for lab in labels:
        by_item.setdefault((lab["id"], lab["run"]), {})[str(lab.get("rater", "owner"))] = int(lab["correct"])
    pairs = []
    for (qid, rname), rmarks in by_item.items():
        run_rows = {r["id"]: r for r in (results.get(rname) or {}).get("rows", [])}
        r = run_rows.get(qid)
        if r and r.get("correct") is not None:
            human = rmarks["owner"] if "owner" in rmarks else (1 if sum(rmarks.values()) >= len(rmarks) / 2 else 0)
            pairs.append((int(r["correct"]), int(human)))
    if not pairs:
        return None
    from .study import kappa
    k = kappa(pairs)
    # Agreement alone looks good when almost every answer is right: kappa says how much is beyond chance.
    return _pct(sum(a == b for a, b in pairs), len(pairs)) + (f"，Cohen's kappa {k:.2f}" if k is not None else "")


def question_label(path: Path) -> str:
    """How the report names the question file: relative to the repo or to WXBOT_HOME when it is under one."""
    path = Path(path).resolve()
    for root in (QUESTIONS.parent.parent, config.DATA.parent):
        try:
            return path.relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
    return path.name


def report(results: dict[str, dict], n_questions: int, questions: str = "eval/questions.jsonl") -> str:
    lines = [
        "# Evaluation / 评测",
        "",
        f"Generated by `python -m wxbot eval`; do not edit by hand. Questions: `{questions}`.",
        f"由 `python -m wxbot eval` 生成，不要手改。题目在 `{questions}`。",
        "",
        f"{n_questions} questions: answerable ones have the links that answer them and 1–2 expected points; "
        "a few have no answer in any source, where the right outcome is no reply (the question goes to the owner).",
        "",
        "| 配置 run | 检索命中@5 | 回答带正确链接 | 换说法仍带对链接 | 答了 | 回答正确（裁判） | 不该答的没答 | 无引用被丢弃 | 说不确定 | 有摘句被删 | 摘句都不能用 | 超时/出错 | P50 | P95 | 超过 4 秒 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, res in results.items():
        s = summary(res["rows"])
        lines.append(f"| {name} | {s['retrieval']} | {s['link']} | {s['reworded']} | {s['answered']} | {s['correct']} | {s['abstain']} | "
                     f"{s['uncited']} | {s['unsure']} | {s['cut']} | {s['unsupported']} | {s['timeout']} | {s['p50']} | {s['p95']} | {s['over4']} |")
    from . import study

    lines += ["", "Runs / 每次运行：", ""]
    for name, res in results.items():
        same_fam = study.same_model_family(res.get("model"), res.get("judge"))
        judge_note = f"`{res.get('judge') or '-'}`" + (" (⚠ 同源裁判 / same-family judge)" if same_fam else "")
        ablate_note = f", ablation `{res['ablation']}`" if res.get("ablation") and res["ablation"] != "full" else ""
        lines.append(
            f"- **{name}**: {res['mode']}{ablate_note}, model `{res.get('model') or '-'}`, "
            f"embedder `{res.get('embedder') or 'off'}`, judge {judge_note}, {res['at']}, {res.get('chunks', 0)} chunks"
        )
    agree = agreement(results)
    if agree:
        lines += ["", f"Judge agreement with the human labels in `eval/labels.jsonl` / 裁判和人工标注一致率：{agree}"]
        bias = study.judge_bias_report(results)
        if bias:
            rg = f"，Rogan-Gladen 偏差校正后准确率 {100 * bias['rogan_gladen']:.1f}%" if bias["rogan_gladen"] is not None else ""
            lines.append(
                f"Judge bias audit / 裁判偏差统计：FP={bias['fp']}，FN={bias['fn']}，"
                f"偏差 {100 * bias['bias_delta']:+.1f}pp{rg}"
            )
    lines += [
        "",
        "How to read it / 怎么看：检索命中@5 是前 5 个片段里有没有期望的链接；回答正确由固定的裁判模型对照参考要点打 0/1；"
        "“不该答的没答”只看没有答案的题，没回答（转给作者）才算对；括号里第二个范围是 95% 置信区间，题少的时候区间很宽，两次运行的区间重叠就不能说谁更好；"
        "“换说法仍带对链接”是用 `--variants` 把题目换个说法（同义词、英文词、前面加一句无关的话）再问，原题带对链接的那些题里，换了说法还带对的比例；"
        "`--baseline` 那一行不用规则也不用模型，只回检索第一名的链接，用来看规则和模型在纯检索之上多做了什么；“无引用被丢弃”“说不确定”“有摘句被删”“摘句都不能用”“超时/出错”是 RAG 调用模型的结果占比（模型只能摘原句，程序逐字对照它标的资料，对不上的、或者离开上下文会看错的句子不发）；"
        "时间是每题从收到到出答案，按公众号的 4 秒预算算，超过 4 秒的回复会在下一条消息时送到。",
        "",
    ]
    return "\n".join(lines)


async def rejudge_run(
    results: dict[str, dict],
    run_name: str,
    http: aiohttp.ClientSession,
    questions: list[dict],
    *,
    judge_model: str,
    judge_name: str | None = None,
    judge_base: str | None = None,
    judge_key: str | None = None,
    judge_max_tokens: int | None = None,
    judge_extra: dict | None = None,
    aggregate: str | None = None,
    gap: float = 0.0,
) -> dict[str, Any]:
    """Re-score an existing saved run with a cross-family judge without re-running retrieval or generation."""
    if run_name not in results:
        raise SystemExit(f"no run named {run_name!r}; runs: {', '.join(results) or '(none)'}")
    res = results[run_name]
    qs = {q["id"]: q for q in questions}
    jname = judge_name or judge_model
    orig_judge = res.get("judge")
    scored = 0
    for r in res["rows"]:
        if r.get("variant_of") or not r["answerable"]:
            continue
        judges = r.setdefault("judges", {})
        if orig_judge and r.get("correct") in (0, 1) and str(orig_judge) not in judges:
            judges[str(orig_judge)] = int(r["correct"])
        if not r.get("reply"):
            judges[jname] = 0
            continue
        q = qs.get(r["id"], {"id": r["id"], "question": r["question"], "expected_points": []})
        await _mind_quota([judge_model])
        mark = await _retrying(
            lambda q=q, rep=r["reply"]: _judge_with(
                http,
                q,
                rep,
                judge_model=judge_model,
                judge_base=judge_base,
                judge_key=judge_key,
                judge_max_tokens=judge_max_tokens,
                judge_extra=judge_extra,
            ),
            f"rejudge {r['id']}",
        )
        if mark in (0, 1):
            judges[jname] = int(mark)
            scored += 1
        if aggregate == "majority" and judges:
            vals = [v for v in judges.values() if v in (0, 1)]
            if vals:
                r["correct"] = 1 if sum(vals) > len(vals) / 2 else 0
        if gap:
            await asyncio.sleep(gap)
    if aggregate == "majority":
        res["judge"] = f"majority({','.join(sorted({k for r in res['rows'] for k in (r.get('judges') or {})}))})"
    return {"run": run_name, "judge": jname, "scored": scored}


async def main(name: str, use_rag: bool, model: str | None, with_judge: bool, out: Path,
               questions_path: Path = QUESTIONS, gap: float = 0.0, *, variants: bool = False,
               baseline: bool = False, web: bool = False, fresh: bool = False,
               sample: int | None = None, ablation: str = "full") -> dict[str, Any]:
    if not web:
        # The rules and the RAG answer only, as every run before the web and AI life layers existed: a run is
        # then comparable with the old ones, and 400 reworded questions do not use up the Tavily quota.
        config.SEARXNG_URL, config.TAVILY_KEY, config.QUERY_REWRITE, config.AI_LIFE = "", "", False, False
    kb = KB(config.DB_FILE)
    llm.USAGE_LOG = config.DATA / "eval" / USAGE
    questions = pick(load_questions(questions_path), sample)
    store = config.DATA / "eval" / "results.json"
    results = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    progress = config.DATA / "eval" / "progress" / f"{slug(name)}.jsonl"
    if fresh and progress.exists():
        progress.unlink()
    async with aiohttp.ClientSession() as http:
        await hub.guides.load_now(http)
        rows = await run(kb, http, questions, use_rag=use_rag, model=model, with_judge=with_judge, gap=gap,
                         variants=variants, baseline=baseline, progress=progress, ablation=ablation)
    use_rag = use_rag and not baseline
    results[name] = {
        "mode": ("baseline" if baseline else "rag" if use_rag else "rule") + (" + web" if web else ""),
        "ablation": ablation,
        "model": (model or config.LLM_MODEL) if use_rag else None,
        "embedder": config.EMBED_MODEL if (embed.load() and ablation != "lexical-only") else None,
        "judge": JUDGE_MODEL if with_judge else None,
        "at": time.strftime("%Y-%m-%d %H:%M"),
        "chunks": kb.db.execute("SELECT COUNT(*) FROM chunk").fetchone()[0],
        "rows": [asdict(r) for r in rows],
    }
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    out.write_text(report(results, len(questions), question_label(questions_path)), encoding="utf-8")
    # The progress file stays: the same run with a bigger --sample then only asks the new questions.
    # --fresh starts over.
    return summary(results[name]["rows"])


def pick(questions: list[dict], n: int | None) -> list[dict]:
    """A fixed random n of the questions, the same for every run and model, so runs can be compared question by
    question. Ordered by a hash of the id: a bigger n keeps every question of a smaller one."""
    if not n or n >= len(questions):
        return questions
    chosen = set(sorted((q["id"] for q in questions), key=lambda i: hashlib.sha1(i.encode()).hexdigest())[:n])
    return [q for q in questions if q["id"] in chosen]


def slug(name: str) -> str:
    return re.sub(r"[^\w.-]+", "-", name).strip("-") or "run"
