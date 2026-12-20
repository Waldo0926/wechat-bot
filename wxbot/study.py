"""Tools for studying how the bot does, beyond the eval table. All of them read what is already stored and
write a file for a person to read or fill in; none of them changes the knowledge base.

1. Human labels for the judge (`label-export`, `label-import`). The judge model marks each eval answer 0/1,
   but nobody has checked the judge. Export a run as a spreadsheet, mark each answer by hand, import it, and
   the eval report shows how often the judge agrees with you, with Cohen's kappa (agreement beyond chance).

2. What the bot failed on (`misses-export`, `misses-summary`). The questions of the last days that went to
   the owner, were held back, or got only a guess, grouped by question, with a first guess at why they failed
   (a draft: the person reading fixes it in the last column). The summary counts symptom against cause, in
   the way of an empirical bug study (Lu, Tian et al., "An Empirical Study of Bugs in Data Visualization
   Libraries", FSE 2025). No user id is written, only the text and the day.

3. Two runs side by side (`eval-diff`). Two models (or a model and the rules) on the same questions: where
   one gets the expected link and the other does not, where one answers and the other forwards, and how many
   of the quoted sentences they share. This is differential testing between the two, as DFlare (Tian et al.,
   TOSEM 2023) compares a compressed model with the original to find where they behave differently.

4. A test set from real questions (`real-export`, `real-import`). The big eval set is written by a model from
   the bot's own sources, so it is easier than what people really send, and its unanswerable questions were
   used while the abstain rules were written. This samples questions students and parents actually asked
   (answered and not answered, half each), drops the owner's own tests, commands, small talk, duplicates and
   phrasings that were taught word for word, and writes a sheet for the owner to label by hand. The labelled
   file stays in data/ (git-ignored): it is what real people typed.

5. How the knowledge base changed (`research-export`). The bot adds and edits answers by itself and the owner
   approves, rejects or undoes; whether that loop stays right over a year is the question. This writes, as
   JSON lines, the research question log (user ids already replaced by an HMAC, see config.RESEARCH_SALT),
   every Q&A's origin and age (no answer text), its revisions, the suggestions with when and how each was
   decided, and the owner's picks and undos. Like real-export, the output belongs in data/, never in git.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import random
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from . import config, evaluate, triage, websearch
from .kb import KB

# -- 1. human labels -------------------------------------------------------------------------------------

LABEL_COLS = ["id", "run", "问题", "参考要点", "机器人回答", "裁判打分", "人工打分（填 1 或 0）", "备注"]


def load_results(path: Path) -> dict[str, dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def export_labels(results: dict[str, dict], run: str, out: Path,
                  questions: list[dict] | None = None) -> int:
    """A CSV (opens in Excel and Numbers) with one answerable question of `run` per row."""
    if run not in results:
        raise SystemExit(f"no run named {run!r}; runs: {', '.join(results) or '(none)'}")
    qs = {q["id"]: q for q in (questions or evaluate.load_questions())}
    rows = [r for r in results[run]["rows"] if r["answerable"] and not r.get("variant_of")]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(LABEL_COLS)
        for r in rows:
            points = "；".join(qs.get(r["id"], {}).get("expected_points", []))
            judge = "" if r.get("correct") is None else str(r["correct"])
            w.writerow([r["id"], run, r["question"], points, r["reply"] or "（没有回答，转给作者）", judge, "", ""])
    return len(rows)


def import_labels(path: Path, labels_path: Path = evaluate.LABELS) -> tuple[int, int]:
    """Merge the filled-in rows of an exported CSV into eval/labels.jsonl: (added or changed, skipped)."""
    have: dict[tuple[str, str], dict] = {}
    if labels_path.exists():
        for line in labels_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                have[(d["id"], d["run"])] = d
    changed = skipped = 0
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            mark = (row.get(LABEL_COLS[6]) or "").strip()
            if mark not in ("0", "1"):
                skipped += 1
                continue
            key = (row["id"], row["run"])
            if have.get(key, {}).get("correct") != int(mark):
                have[key] = {"id": row["id"], "run": row["run"], "correct": int(mark)}
                changed += 1
    labels_path.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in have.values()),
                           encoding="utf-8")
    return changed, skipped


def kappa(pairs: list[tuple[int, int]]) -> float | None:
    """Cohen's kappa for two raters giving 0/1. None when it is not defined (one rater gave one mark only)."""
    n = len(pairs)
    if not n:
        return None
    po = sum(a == b for a, b in pairs) / n
    pa, pb = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return None if pe == 1 else (po - pe) / (1 - pe)


# -- 2. what the bot failed on ---------------------------------------------------------------------------

SYMPTOMS = {
    "miss": "转给作者",
    "no_forward": "没答上（这个人不转人工）",
    "screened": "被拦下没转",
    "weak": "只猜了一个（你问的是不是…）",
    "ai_life": "AI 生活回答",
}

# The first export (225 questions, 2026-12) got these wrong: "2001" in "1001 明年学2001" is a unit, not a year;
# "开学" is in "开学生证明"; "几号" is in "图书馆在几号Building".
_YEAR_OR_DATE = re.compile(r"(?<![\d])20[2-3]\d(?![\d])|什么时候|几月|几号(?!楼|building|大楼)|截止|deadline|"
                           r"(?<![a-z])due(?![a-z])|放假|寒假|暑假|长假|哪天|开学典礼", re.I)
_MIXED = re.compile(r"[一-鿿].*[a-z]{2,}|[a-z]{2,}.*[一-鿿]", re.I)
# A message that only makes sense after the one before it: "所以到底计吗？", "但是我是排在两个sem了".
_FOLLOW_UP = re.compile(r"^(?:所以|那么|那我|那意思|那就|那|但是|但|可是|还是|反正|然后|试过了|就是我|不是就是|这一门)")
_PLACE = re.compile(r"在哪|哪里|怎么走|哪层|几楼|地图|视图|几号楼|几号building|教室|地址|位置", re.I)
_UNIT_RULE = re.compile(r"prohibition|prerequisite|互斥|前置|先修|选修|必修|辅修|elective|minor|major|"
                        r"(?<![\d])[1-5]0\d\d(?![\d])", re.I)
_SYSTEM = re.compile(r"登录|登陆|log\s?in|okta|panopto|moodle|gmail|邮箱|账号|google\s*chat|wifi|it部门|打印", re.I)


def symptom(route: str, detail: str) -> str | None:
    if route == "qa" and "(weak)" in (detail or ""):
        return SYMPTOMS["weak"]
    if route == "screened":
        return f"{SYMPTOMS['screened']}（{detail}）"
    return SYMPTOMS.get(route)


def cause(question: str, route: str, detail: str) -> str:
    """A first guess at why: the reader corrects it. Checked in order, the first that fits is given."""
    from .brain import is_greeting, sign_off        # brain imports a lot; only needed here

    if route == "screened" and detail in ("noise", "chat", "abuse", "ad", "nudge"):
        return "不是问题"
    if sign_off(question) or is_greeting(question):
        return "道谢、打招呼或结束语"
    if len(triage.content(question)) < 4:
        return "太短或只说了一半"
    if _FOLLOW_UP.search(question.strip()):
        return "接着上一句说的，单看看不懂"
    if _PLACE.search(question):                     # "市场部在哪层": an office the topic words do not know
        return "问地点或地图"
    # triage's topic words do not know "sp" or "fail"; the risk check does.
    if not triage.on_topic(question, weak=True) and not websearch.is_high_risk(question):
        return "超出范围" if triage.asks(question) else "闲聊，不是问题"
    if triage.has_code(question):
        return "课程或学位代码"
    if re.search(r"澳洲|澳大利亚|墨尔本|clayton|caulfield|australia", question, re.I):
        return "澳洲和马来西亚混在一起"
    if _UNIT_RULE.search(question):
        return "选课和单元规则"
    if _SYSTEM.search(question):
        return "账号或系统操作"
    if _YEAR_OR_DATE.search(question):
        return "问日期或年份"
    # is_high_risk also counts any message with "学校" or "Monash" in it, which is right for keeping an AI
    # guess away but says nothing about why the question failed.
    if websearch.is_policy(question):
        return "政策类，知识库没有"
    if _MIXED.search(question):
        return "中英混写"
    return "说法和知识库对不上"


MISS_COLS = ["第一次", "次数", "问题", "结果", "自动归类", "人工归类（填了以这列为准）", "备注"]


def export_misses(kb: KB, days: float, out: Path) -> int:
    """The questions that went wrong in the last `days`, one row per distinct question. No user id."""
    rows = kb.db.execute(
        "SELECT at, question, route, detail FROM log WHERE at>? AND route IN "
        "('miss', 'no_forward', 'screened', 'qa', 'ai_life') ORDER BY at",
        (time.time() - days * 86400,)).fetchall()
    groups: dict[tuple[str, str], list] = {}
    for r in rows:
        s = symptom(r["route"], r["detail"] or "")
        if not s:
            continue
        key = (r["question"].strip(), s)
        g = groups.setdefault(key, [r["at"], 0, r["route"], r["detail"] or ""])
        g[1] += 1
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(MISS_COLS)
        for (q, s), (at, n, route, detail) in sorted(groups.items(), key=lambda kv: kv[1][0]):
            w.writerow([time.strftime("%Y-%m-%d", time.localtime(at)), n, q, s, cause(q, route, detail), "", ""])
    return len(groups)


def summarise_misses(path: Path) -> str:
    """Symptom against cause, counting each question as often as it was asked, as a Markdown table."""
    table: dict[str, Counter] = defaultdict(Counter)
    total: Counter = Counter()
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            c = (row.get(MISS_COLS[5]) or "").strip() or row[MISS_COLS[4]]
            s = row[MISS_COLS[3]].split("（")[0]
            n = int(row[MISS_COLS[1]] or 1)
            table[c][s] += n
            total[c] += n
    if not total:
        return "（没有记录）"
    symptoms = sorted({s for c in table.values() for s in c})
    grand = sum(total.values())
    lines = ["| 原因 | " + " | ".join(symptoms) + " | 合计 | 占比 |",
             "|---|" + "---|" * (len(symptoms) + 2)]
    for c, n in total.most_common():
        lines.append(f"| {c} | " + " | ".join(str(table[c][s] or "") for s in symptoms)
                     + f" | {n} | {100 * n / grand:.0f}% |")
    return "\n".join(lines) + f"\n\n共 {grand} 次提问。"


# -- 3. two runs side by side ----------------------------------------------------------------------------

_QUOTE = re.compile(r"「([^」]+)」")


def _short(reply: str | None) -> str:
    return " ".join((reply or "没有回答").split())[:150]


def diff_runs(results: dict[str, dict], a: str, b: str) -> str:
    for name in (a, b):
        if name not in results:
            raise SystemExit(f"no run named {name!r}; runs: {', '.join(results) or '(none)'}")
    ra = {r["id"]: r for r in results[a]["rows"] if not r.get("variant_of")}
    rb = {r["id"]: r for r in results[b]["rows"] if not r.get("variant_of")}
    both = [i for i in ra if i in rb]
    link_a = [i for i in both if ra[i]["answerable"] and ra[i]["link_in_reply"] and not rb[i]["link_in_reply"]]
    link_b = [i for i in both if rb[i]["answerable"] and rb[i]["link_in_reply"] and not ra[i]["link_in_reply"]]
    only_a = [i for i in both if ra[i]["reply"] and not rb[i]["reply"]]
    only_b = [i for i in both if rb[i]["reply"] and not ra[i]["reply"]]
    corr_a = [i for i in both if ra[i]["answerable"] and ra[i].get("correct") == 1 and rb[i].get("correct") == 0]
    corr_b = [i for i in both if rb[i]["answerable"] and rb[i].get("correct") == 1 and ra[i].get("correct") == 0]
    abs_a = [i for i in both if not ra[i]["answerable"] and ra[i]["reply"] is None and rb[i]["reply"] is not None]
    abs_b = [i for i in both if not rb[i]["answerable"] and rb[i]["reply"] is None and ra[i]["reply"] is not None]
    shared = total = 0
    for i in both:
        qa, qb = set(_QUOTE.findall(ra[i]["reply"] or "")), set(_QUOTE.findall(rb[i]["reply"] or ""))
        if qa and qb:
            shared += len(qa & qb)
            total += len(qa | qb)
    same_route = sum(ra[i]["route"] == rb[i]["route"] for i in both)
    p_link = mcnemar_p(len(link_a), len(link_b))
    p_corr = mcnemar_p(len(corr_a), len(corr_b)) if (corr_a or corr_b or any(ra[i].get("correct") is not None and rb[i].get("correct") is not None for i in both if ra[i]["answerable"])) else None
    p_abs = mcnemar_p(len(abs_a), len(abs_b)) if any(not ra[i]["answerable"] for i in both) else None
    lines = [
        f"# {a} 和 {b} 的对比",
        "",
        f"同一批 {len(both)} 道题（只看原题，不含换说法的）。",
        "",
        "| | 题数 |",
        "|---|---|",
        f"| 走同一条路线（规则、RAG、转人工） | {same_route} |",
        f"| 只有 {a} 带对链接 | {len(link_a)} |",
        f"| 只有 {b} 带对链接 | {len(link_b)} |",
        f"| 带对链接 McNemar 精确 p 值 | {p_link:.4f} |",
        f"| {a} 答了，{b} 转人工 | {len(only_a)} |",
        f"| {b} 答了，{a} 转人工 | {len(only_b)} |",
        *(
            [
                f"| 只有 {a} 答对（裁判） | {len(corr_a)} |",
                f"| 只有 {b} 答对（裁判） | {len(corr_b)} |",
                f"| 回答正确 McNemar 精确 p 值 | {p_corr:.4f} |",
            ]
            if p_corr is not None
            else []
        ),
        *(
            [
                f"| 只有 {a} 正确拒答 | {len(abs_a)} |",
                f"| 只有 {b} 正确拒答 | {len(abs_b)} |",
                f"| 拒答 McNemar 精确 p 值 | {p_abs:.4f} |",
            ]
            if p_abs is not None
            else []
        ),
        f"| 两边都摘了句子时，摘到同一句的比例 | {evaluate._pct(shared, total)} |",
        "",
        "## 表现不一样的题",
        "",
    ]
    differ = sorted(set(link_a + link_b + only_a + only_b), key=list(ra).index)
    if not differ:
        lines.append("（没有）")
    for i in differ:
        lines += [f"### {i}　{ra[i]['question']}", "",
                  f"**{a}**（{ra[i]['route']}）：{_short(ra[i]['reply'])}", "",
                  f"**{b}**（{rb[i]['route']}）：{_short(rb[i]['reply'])}", ""]
    return "\n".join(lines) + "\n"


# -- 4. a test set from real questions -------------------------------------------------------------------

REAL_COLS = ["id", "日期", "问题", "当时的结果", "能答吗（1 能答，0 应该转人工，x 不是问题）", "参考链接（多个用空格隔开）",
             "参考要点（多条用；隔开）", "备注"]
# Not questions: the owner's commands, small talk the bot answered itself, what the screen held back, joins.
NOT_QUESTIONS = {"command", "chat", "screened", "join", "intro", "learned"}
NOT_ANSWERED = {"miss", "no_forward", "hub_down"}
# A phone number, an email or a student id in a message is replaced before anything is written.
_PII = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|\+?\d[\d -]{6,}\d")


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


def _is_owner(user_id: str) -> bool:
    # The admin chat is the owner's own iLink channel; his personal WeChat tests the bot too.
    return user_id.endswith("@im.wechat") or bool(config.OWNER_WXID and user_id == f"pc:{config.OWNER_WXID}")


# What the bot could do when a question was asked. Before RAG only the rules answered, so a miss from then says
# little about the question; the sheet shows the period so a miss is read against what the bot had.
PERIODS = [(time.mktime((2026, 10, 24, 0, 0, 0, 0, 0, -1)), "只有规则"),
           (time.mktime((2026, 11, 28, 0, 0, 0, 0, 0, -1)), "规则+RAG"),
           (float("inf"), "规则+RAG+官网补查")]


def period(at: float) -> str:
    return next(name for end, name in PERIODS if at < end)


def real_candidates(kb: KB, skip_texts: list[str] = (), held: Counter | None = None) -> list[tuple[float, str, str]]:
    """Every distinct real question in the log, oldest first: (time, text, route of its first ask).
    Small talk, adverts and vague remarks are dropped with today's screen (triage.screen_miss): the screen came in
    on 2026-11-16, so anything older was logged as a plain miss. `held` counts what was dropped, by kind."""
    from .brain import is_greeting, sign_off        # brain imports a lot; only needed here

    skip = {_norm(t) for (t,) in kb.db.execute("SELECT text FROM qa_phrase")}
    skip |= {_norm(t) for t in skip_texts}
    seen: dict[str, tuple[float, str, str]] = {}
    for r in kb.db.execute("SELECT at, user_id, question, route FROM log ORDER BY at"):
        if r["route"] in NOT_QUESTIONS or _is_owner(r["user_id"]):
            continue
        q = _PII.sub("[号码]", " ".join(r["question"].split()))
        key = _norm(q)
        if not key or key in skip or key in seen or len(triage.content(q)) < 4:
            continue
        if sign_off(q) or is_greeting(q):
            continue
        kind = triage.screen_miss(q)
        if kind:
            seen[key] = (0.0, "", "held")          # remember it so a repeat is not counted twice
            if held is not None:
                held[kind] += 1
            continue
        seen[key] = (r["at"], q, r["route"])
    return [c for c in seen.values() if c[2] != "held"]


def export_real(kb: KB, out: Path, n: int = 150, seed: int = 20261215,
                skip_texts: list[str] = (), held: Counter | None = None) -> tuple[int, int]:
    """A sheet of `n` real questions to label, half the bot answered and half it did not when they were asked
    (so both kinds are there whatever the bot does now); n=0 writes every one, oldest first, which is worth doing
    before the log's 90 days run out. The eval runs today's bot on these questions, so what it did back then only
    helps balance the sample. Returns (rows written, distinct questions found)."""
    found = real_candidates(kb, skip_texts, held)
    if n <= 0:
        _write_real(out, found)
        return len(found), len(found)
    rng = random.Random(seed)
    missed = [c for c in found if c[2] in NOT_ANSWERED]
    answered = [c for c in found if c[2] not in NOT_ANSWERED]
    rng.shuffle(missed)
    rng.shuffle(answered)
    take_missed = min(len(missed), n // 2)
    take_answered = min(len(answered), n - take_missed)
    take_missed = min(len(missed), n - take_answered)          # fill up from the other side if one runs short
    picked = missed[:take_missed] + answered[:take_answered]
    rng.shuffle(picked)
    _write_real(out, picked)
    return len(picked), len(found)


def _write_real(out: Path, rows: list[tuple[float, str, str]]) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(REAL_COLS)
        for i, (at, q, route) in enumerate(rows, 1):
            then = "没答上" if route in NOT_ANSWERED else f"答了（{route}）"
            w.writerow([f"r{i:03d}", time.strftime("%Y-%m-%d", time.localtime(at)), q, f"{then}，当时{period(at)}",
                        "", "", "", ""])


def import_real(path: Path, out: Path) -> tuple[int, int, list[str], int]:
    """The labelled sheet as an eval question file. Returns (written, left blank, problems, marked x).
    An answerable row needs at least one link, or retrieval and "link in reply" cannot be scored."""
    written, blank, problems, lines, not_questions = 0, 0, [], [], 0
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            mark = (row.get(REAL_COLS[4]) or "").strip().lower()
            if mark == "x":                   # not a question after all (small talk the screen missed): not in the eval
                not_questions += 1
                continue
            if mark not in ("0", "1"):
                blank += 1
                continue
            urls = [u for u in (row.get(REAL_COLS[5]) or "").split() if u.startswith("http")]
            points = [p.strip() for p in re.split(r"[；;\n]", row.get(REAL_COLS[6]) or "") if p.strip()]
            if mark == "1" and not urls:
                problems.append(f"{row['id']}: 能答的题要填至少一个参考链接")
                continue
            q = {"id": row["id"], "question": row[REAL_COLS[2]], "answerable": mark == "1",
                 "expected_urls": urls if mark == "1" else [], "expected_points": points if mark == "1" else [],
                 "tags": ["real"]}
            lines.append(json.dumps(q, ensure_ascii=False) + "\n")
            written += 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(lines), encoding="utf-8")
    return written, blank, problems, not_questions


# -- 5. blind human evaluation, judge bias audit, selective risk & ablations ----------------------------

BLIND_COLS = [
    "blind_id",
    "问题",
    "参考要点",
    "系统回答",
    "人工打分（填 1 或 0）",
    "错误类型（可选：幻觉/漏要点/错校区/过时/不该答/其他）",
    "备注",
]

_AU_LEAK_TERMS = re.compile(
    r"(?<![A-Za-z])(?:CoE|OSHC|ESOS|Centrelink|HECS-HELP|FEE-HELP|OS-HELP|Confirmation of Enrolment|subclass\s*500)(?![A-Za-z])",
    re.IGNORECASE,
)
_AU_QUESTION = re.compile(r"澳洲|澳大利亚|墨尔本|clayton|caulfield|australia", re.IGNORECASE)
_FAMILY_RE = re.compile(r"(gpt-oss|gpt|gemma|qwen|glm|deepseek|llama|claude|gemini|mistral)", re.IGNORECASE)


def mcnemar_p(b: int, c: int) -> float:
    """Exact two-sided McNemar's test p-value from discordant pair counts (b, c)."""
    n = b + c
    if n <= 0:
        return 1.0
    k = min(b, c)
    if n <= 500:
        tail = sum(math.comb(n, i) for i in range(k + 1)) * (0.5 ** n)
    else:
        log_half = math.log(0.5)
        tail = sum(
            math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + n * log_half)
            for i in range(k + 1)
        )
    return min(1.0, 2.0 * tail)


def same_model_family(ans_model: str | None, judge_model: str | None) -> bool:
    """True when answering and judging models belong to the same underlying model family."""
    if not ans_model or not judge_model or ans_model == "-" or judge_model == "-":
        return False
    a_low = ans_model.split("/")[-1].lower()
    j_low = judge_model.split("/")[-1].lower()
    ma = _FAMILY_RE.search(a_low)
    mj = _FAMILY_RE.search(j_low)
    if ma and mj:
        return ma.group(1) == mj.group(1)
    return a_low.split(":")[0] == j_low.split(":")[0]


def fleiss_kappa(ratings: list[list[int]]) -> float | None:
    """Fleiss' kappa for N subjects each rated 0/1 by k >= 2 raters."""
    if not ratings:
        return None
    n = len(ratings)
    k = len(ratings[0])
    if k < 2 or any(len(row) != k for row in ratings):
        return None
    p_ones = sum(sum(1 for v in row if v == 1) for row in ratings) / (n * k)
    p_zeros = 1.0 - p_ones
    pe = p_ones * p_ones + p_zeros * p_zeros
    if pe >= 1.0:
        return None
    p_i = []
    for row in ratings:
        c1 = sum(1 for v in row if v == 1)
        c0 = k - c1
        p_i.append((c1 * (c1 - 1) + c0 * (c0 - 1)) / (k * (k - 1)))
    po = sum(p_i) / n
    return (po - pe) / (1.0 - pe)


def export_blind(
    results: dict[str, dict],
    runs: list[str],
    out_csv: Path,
    key_path: Path,
    *,
    questions: list[dict] | None = None,
    seed: int = 20261216,
    sample: int | None = None,
    include_unanswerable: bool = False,
) -> int:
    """Export 1+ runs for true blind human grading (no run name, route, or judge score in CSV)."""
    if not runs:
        raise ValueError("at least one run name is required")
    for run in runs:
        if run not in results:
            raise SystemExit(f"no run named {run!r}; runs: {', '.join(results) or '(none)'}")

    qs = {q["id"]: q for q in (questions or evaluate.load_questions())}
    chosen_ids: set[str] | None = None
    if sample and sample > 0:
        all_ids = sorted(
            {
                r["id"]
                for run in runs
                for r in results[run]["rows"]
                if not r.get("variant_of") and (include_unanswerable or r["answerable"])
            },
            key=lambda i: hashlib.sha1(i.encode()).hexdigest(),
        )
        chosen_ids = set(all_ids[:sample])

    items: list[tuple[str, dict]] = []
    for run in runs:
        for r in results[run]["rows"]:
            if r.get("variant_of"):
                continue
            if not include_unanswerable and not r["answerable"]:
                continue
            if chosen_ids is not None and r["id"] not in chosen_ids:
                continue
            items.append((run, r))

    rng = random.Random(seed)
    rng.shuffle(items)

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_map: dict[str, dict[str, Any]] = {}

    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(BLIND_COLS)
        for idx, (run, r) in enumerate(items, 1):
            bid = f"B{idx:04d}"
            points = "；".join(qs.get(r["id"], {}).get("expected_points", []))
            if not r["answerable"] and not points:
                points = "（资料无答案，应转人工不回答）"
            reply = r["reply"] or "（没有回答，转给作者）"
            w.writerow([bid, r["question"], points, reply, "", "", ""])
            key_map[bid] = {
                "id": r["id"],
                "run": run,
                "judge_correct": r.get("correct"),
                "answerable": r["answerable"],
            }

    key_path.write_text(
        json.dumps({"seed": seed, "runs": runs, "items": key_map}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return len(items)


def _read_labels(labels_path: Path) -> list[dict]:
    if not labels_path.exists():
        return []
    return [json.loads(line) for line in labels_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def import_blind(
    csv_path: Path,
    key_path: Path,
    labels_path: Path = evaluate.LABELS,
    *,
    rater: str = "owner",
) -> dict[str, Any]:
    """Unblind a graded CSV using its sealed key JSON and merge into eval/labels.jsonl."""
    key_data = json.loads(key_path.read_text(encoding="utf-8"))
    key_items: dict[str, dict[str, Any]] = key_data.get("items", {})
    have: dict[tuple[str, str, str], dict[str, Any]] = {}
    for entry in _read_labels(labels_path):
        have[(entry["id"], entry["run"], str(entry.get("rater", "owner")))] = entry

    changed = skipped = 0
    error_types: Counter[str] = Counter()
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            bid = (row.get(BLIND_COLS[0]) or "").strip()
            mark = (row.get(BLIND_COLS[4]) or "").strip()
            if mark not in ("0", "1") or bid not in key_items:
                skipped += 1
                continue
            meta = key_items[bid]
            err = (row.get(BLIND_COLS[5]) or "").strip()
            note = (row.get(BLIND_COLS[6]) or "").strip()
            rec: dict[str, Any] = {
                "id": meta["id"],
                "run": meta["run"],
                "correct": int(mark),
                "rater": rater,
                "blind": True,
            }
            if err:
                rec["error_type"] = err
                error_types[err] += 1
            if note:
                rec["note"] = note
            k = (meta["id"], meta["run"], rater)
            if have.get(k) != rec:
                have[k] = rec
                changed += 1

    labels_path.parent.mkdir(parents=True, exist_ok=True)
    labels_path.write_text(
        "".join(json.dumps(d, ensure_ascii=False) + "\n" for d in have.values()),
        encoding="utf-8",
    )
    return {"added_or_changed": changed, "skipped": skipped, "error_types": dict(error_types)}


def judge_bias_report(
    results: dict[str, dict],
    labels_path: Path = evaluate.LABELS,
    *,
    run: str | None = None,
) -> dict[str, Any] | None:
    """Compare LLM judge scores against human labels: confusion matrix, kappa, and Rogan-Gladen."""
    labels = _read_labels(labels_path)
    if not labels:
        return None
    if run is not None:
        labels = [lab for lab in labels if lab.get("run") == run]
    if not labels:
        return None

    # Deduplicate per (id, run) using first owner/rater label for judge calibration, while also keeping all raters.
    by_item: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    err_counts: Counter[str] = Counter()
    for lab in labels:
        rater = str(lab.get("rater", "owner"))
        by_item[(lab["id"], lab["run"])][rater] = int(lab["correct"])
        if lab.get("error_type"):
            err_counts[str(lab["error_type"])] += 1

    pairs: list[tuple[int, int]] = []
    for (qid, rname), rmarks in by_item.items():
        run_rows = {r["id"]: r for r in (results.get(rname) or {}).get("rows", [])}
        row = run_rows.get(qid)
        if not row or row.get("correct") is None:
            continue
        human = rmarks["owner"] if "owner" in rmarks else (1 if sum(rmarks.values()) >= len(rmarks) / 2 else 0)
        pairs.append((int(row["correct"]), int(human)))

    inter_pairs: list[tuple[int, int]] = []
    for rmarks in by_item.values():
        if len(rmarks) >= 2:
            vals = [rmarks[k] for k in sorted(rmarks)[:2]]
            inter_pairs.append((vals[0], vals[1]))

    if not pairs:
        return None

    tp = sum(j == 1 and h == 1 for j, h in pairs)
    tn = sum(j == 0 and h == 0 for j, h in pairs)
    fp = sum(j == 1 and h == 0 for j, h in pairs)
    fn = sum(j == 0 and h == 1 for j, h in pairs)
    n = len(pairs)
    judge_rate = (tp + fp) / n
    human_rate = (tp + fn) / n
    sens = tp / (tp + fn) if (tp + fn) else None
    spec = tn / (tn + fp) if (tn + fp) else None
    prec = tp / (tp + fp) if (tp + fp) else None
    rogan_gladen: float | None = None
    if sens is not None and spec is not None and (sens + spec) > 1.0:
        rogan_gladen = max(0.0, min(1.0, (judge_rate + spec - 1.0) / (sens + spec - 1.0)))

    return {
        "n": n,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "agreement": (tp + tn) / n,
        "kappa": kappa(pairs),
        "judge_rate": judge_rate,
        "human_rate": human_rate,
        "bias_delta": judge_rate - human_rate,
        "sensitivity": sens,
        "specificity": spec,
        "precision": prec,
        "rogan_gladen": rogan_gladen,
        "inter_rater_n": len(inter_pairs),
        "inter_rater_kappa": kappa(inter_pairs) if inter_pairs else None,
        "error_types": dict(err_counts),
    }


def selective_metrics(rows: list[dict]) -> dict[str, Any]:
    """Selective prediction metrics: coverage, P(correct | answered), false-answer risk, and abstention F1."""
    orig = [r for r in rows if not r.get("variant_of")]
    ans = [r for r in orig if r["answerable"]]
    unans = [r for r in orig if not r["answerable"]]

    answered_ans = [r for r in ans if r["reply"] is not None]
    judged_answered = [r for r in answered_ans if r.get("correct") is not None]
    judged_all_ans = [r for r in ans if r.get("correct") is not None or r["reply"] is None]

    coverage = len(answered_ans) / len(ans) if ans else 0.0
    sel_acc = (sum(1 for r in judged_answered if r["correct"] == 1) / len(judged_answered)) if judged_answered else None

    wrong_ans = sum(1 for r in judged_answered if r["correct"] == 0)
    wrong_unans = sum(1 for r in unans if r["reply"] is not None)
    denom = len(judged_all_ans) + len(unans)
    false_risk = ((wrong_ans + wrong_unans) / denom) if denom else None

    abs_tp = sum(1 for r in unans if r["reply"] is None)
    abs_fp = sum(1 for r in ans if r["reply"] is None)
    abs_fn = wrong_unans
    abs_prec = abs_tp / (abs_tp + abs_fp) if (abs_tp + abs_fp) else None
    abs_rec = abs_tp / (abs_tp + abs_fn) if (abs_tp + abs_fn) else None
    abs_f1 = (
        (2 * abs_prec * abs_rec / (abs_prec + abs_rec))
        if abs_prec is not None and abs_rec is not None and (abs_prec + abs_rec) > 0
        else None
    )
    return {
        "coverage": coverage,
        "selective_accuracy": sel_acc,
        "false_answer_risk": false_risk,
        "abstention_precision": abs_prec,
        "abstention_recall": abs_rec,
        "abstention_f1": abs_f1,
        "answered_answerable": len(answered_ans),
        "answerable_total": len(ans),
        "judged_answered": len(judged_answered),
        "wrong_answered": wrong_ans + wrong_unans,
    }


def audit_campus_leakage(rows: list[dict]) -> dict[str, Any]:
    """Detect replies to non-Australia questions that mention Australia-only terms outside an AU heading."""
    orig = [r for r in rows if not r.get("variant_of") and r.get("reply")]
    checked = 0
    leaked_ids: list[str] = []
    for r in orig:
        if _AU_QUESTION.search(r["question"]):
            continue
        checked += 1
        reply = r["reply"] or ""
        # Any text before an explicit Australia section heading must not contain Australia-only terms.
        au_idx = len(reply)
        for marker in ("澳洲校区（", "澳洲校区页面"):
            pos = reply.find(marker)
            if pos >= 0:
                au_idx = min(au_idx, pos)
        before_au = reply[:au_idx]
        if _AU_LEAK_TERMS.search(before_au):
            leaked_ids.append(str(r["id"]))
    return {
        "checked": checked,
        "leaked": len(leaked_ids),
        "rate": (len(leaked_ids) / checked) if checked else 0.0,
        "ids": leaked_ids,
    }


def ablation_report(results: dict[str, dict], base_run: str, compare_runs: list[str]) -> str:
    """Controlled ablation table with deltas, McNemar p-values, selective risk, and campus leakage."""
    for name in [base_run, *compare_runs]:
        if name not in results:
            raise SystemExit(f"no run named {name!r}; runs: {', '.join(results) or '(none)'}")

    base_rows = {r["id"]: r for r in results[base_run]["rows"] if not r.get("variant_of")}
    lines = [
        f"# 消融实验对比（基线：{base_run}）",
        "",
        "| 配置 | 检索命中@5 | 带对链接 (Δ) | 回答正确 (Δ, McNemar p) | 选择性准确率 | 误答风险 | 不该答没答 (Δ, McNemar p) | 澳洲术语泄漏 | P50 / P95 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name in [base_run, *compare_runs]:
        rows = results[name]["rows"]
        s = evaluate.summary(rows)
        sel = selective_metrics(rows)
        leak = audit_campus_leakage(rows)
        sel_str = f"{100 * sel['selective_accuracy']:.0f}%" if sel["selective_accuracy"] is not None else "-"
        risk_str = f"{100 * sel['false_answer_risk']:.0f}%" if sel["false_answer_risk"] is not None else "-"
        leak_str = f"{leak['leaked']}/{leak['checked']}"

        if name == base_run:
            link_col = s["link"]
            corr_col = s["correct"]
            abs_col = s["abstain"]
        else:
            cur = {r["id"]: r for r in rows if not r.get("variant_of")}
            both = [i for i in base_rows if i in cur]
            lb = sum(1 for i in both if base_rows[i]["answerable"] and base_rows[i]["link_in_reply"] and not cur[i]["link_in_reply"])
            lc = sum(1 for i in both if base_rows[i]["answerable"] and cur[i]["link_in_reply"] and not base_rows[i]["link_in_reply"])
            ans_both = [i for i in both if base_rows[i]["answerable"]]
            base_l = sum(1 for i in ans_both if base_rows[i]["link_in_reply"]) / len(ans_both) if ans_both else 0.0
            cur_l = sum(1 for i in ans_both if cur[i]["link_in_reply"]) / len(ans_both) if ans_both else 0.0
            link_col = f"{s['link']} ({100 * (cur_l - base_l):+.1f}pp, p={mcnemar_p(lb, lc):.3f})"

            jb = sum(1 for i in ans_both if base_rows[i].get("correct") == 1 and cur[i].get("correct") == 0)
            jc = sum(1 for i in ans_both if base_rows[i].get("correct") == 0 and cur[i].get("correct") == 1)
            j_both = [i for i in ans_both if base_rows[i].get("correct") is not None and cur[i].get("correct") is not None]
            if j_both:
                base_c = sum(1 for i in j_both if base_rows[i]["correct"] == 1) / len(j_both)
                cur_c = sum(1 for i in j_both if cur[i]["correct"] == 1) / len(j_both)
                corr_col = f"{s['correct']} ({100 * (cur_c - base_c):+.1f}pp, p={mcnemar_p(jb, jc):.3f})"
            else:
                corr_col = s["correct"]

            un_both = [i for i in both if not base_rows[i]["answerable"]]
            ab = sum(1 for i in un_both if base_rows[i]["reply"] is None and cur[i]["reply"] is not None)
            ac = sum(1 for i in un_both if base_rows[i]["reply"] is not None and cur[i]["reply"] is None)
            if un_both:
                base_a = sum(1 for i in un_both if base_rows[i]["reply"] is None) / len(un_both)
                cur_a = sum(1 for i in un_both if cur[i]["reply"] is None) / len(un_both)
                abs_col = f"{s['abstain']} ({100 * (cur_a - base_a):+.1f}pp, p={mcnemar_p(ab, ac):.3f})"
            else:
                abs_col = s["abstain"]

        lines.append(
            f"| {name} | {s['retrieval']} | {link_col} | {corr_col} | {sel_str} | {risk_str} | "
            f"{abs_col} | {leak_str} | {s['p50']} / {s['p95']} |"
        )
    return "\n".join(lines) + "\n"


def judge_audit_markdown(
    results: dict[str, dict],
    run_name: str,
    labels_path: Path = evaluate.LABELS,
) -> str:
    """Summarize multi-judge agreement, Fleiss' kappa, same-family warning, and human blind bias."""
    if run_name not in results:
        raise SystemExit(f"no run named {run_name!r}; runs: {', '.join(results) or '(none)'}")
    res = results[run_name]
    rows = [r for r in res["rows"] if not r.get("variant_of") and r["answerable"]]
    ans_model = res.get("model")
    primary_judge = res.get("judge")

    # Collect per-judge scores (falling back to top-level row["correct"] under primary_judge).
    judge_names: list[str] = []
    per_row_judges: list[dict[str, int]] = []
    for r in rows:
        jmap: dict[str, int] = {}
        if isinstance(r.get("judges"), dict):
            for jn, val in r["judges"].items():
                if val in (0, 1):
                    jmap[str(jn)] = int(val)
        if primary_judge and r.get("correct") in (0, 1) and str(primary_judge) not in jmap:
            jmap[str(primary_judge)] = int(r["correct"])
        for jn in jmap:
            if jn not in judge_names:
                judge_names.append(jn)
        per_row_judges.append(jmap)

    lines = [f"# 裁判一致性与偏差审计：{run_name}", ""]
    if ans_model:
        lines.append(f"- 回答模型：`{ans_model}`")
    if judge_names:
        lines += ["", "## 各裁判通过率", "", "| 裁判 | 样本数 | 通过率 (95% 区间) | 同源风险 |", "|---|---|---|---|"]
        for jn in judge_names:
            vals = [jm[jn] for jm in per_row_judges if jn in jm]
            warn = "⚠ 同源裁判" if same_model_family(ans_model, jn) else "跨家族"
            lines.append(f"| {jn} | {len(vals)} | {evaluate._pct_ci(sum(vals), len(vals))} | {warn} |")

    if len(judge_names) >= 2:
        lines += ["", "## 裁判间一致性", ""]
        for i in range(len(judge_names)):
            for k in range(i + 1, len(judge_names)):
                ja, jb = judge_names[i], judge_names[k]
                pairs = [(jm[ja], jm[jb]) for jm in per_row_judges if ja in jm and jb in jm]
                if pairs:
                    agree_s = evaluate._pct(sum(a == b for a, b in pairs), len(pairs))
                    kap = kappa(pairs)
                    kap_s = f"{kap:.2f}" if kap is not None else "N/A"
                    lines.append(f"- `{ja}` vs `{jb}`：一致率 {agree_s}，Cohen's kappa {kap_s}")
        full_matrix = [[jm[jn] for jn in judge_names] for jm in per_row_judges if all(jn in jm for jn in judge_names)]
        if len(judge_names) >= 3 and full_matrix:
            fk = fleiss_kappa(full_matrix)
            if fk is not None:
                lines.append(f"- {len(judge_names)} 个裁判联合 Fleiss' kappa：{fk:.2f}（{len(full_matrix)} 题）")
        maj = [
            1 if sum(jm.values()) > len(jm) / 2 else 0
            for jm in per_row_judges
            if len(jm) == len(judge_names)
        ]
        if maj:
            lines.append(f"- 多数投票通过率：{evaluate._pct_ci(sum(maj), len(maj))}")

    bias = judge_bias_report(results, labels_path, run=run_name)
    if bias:
        lines += [
            "",
            "## 人工盲评校准",
            "",
            f"- 样本数：{bias['n']}（TP={bias['tp']}, TN={bias['tn']}, FP={bias['fp']}, FN={bias['fn']}）",
            f"- 裁判与人工一致率：{100 * bias['agreement']:.1f}%"
            + (f"，Cohen's kappa {bias['kappa']:.2f}" if bias["kappa"] is not None else ""),
            f"- 裁判通过率 {100 * bias['judge_rate']:.1f}% vs 人工通过率 {100 * bias['human_rate']:.1f}%（偏差 {100 * bias['bias_delta']:+.1f}pp）",
        ]
        if bias["rogan_gladen"] is not None:
            lines.append(f"- Rogan-Gladen 偏差校正后估计准确率：{100 * bias['rogan_gladen']:.1f}%")
        if bias["inter_rater_kappa"] is not None:
            lines.append(f"- 人工标注者间 Cohen's kappa：{bias['inter_rater_kappa']:.2f}（{bias['inter_rater_n']} 题）")
        if bias["error_types"]:
            dist = "，".join(f"{k}: {v}" for k, v in sorted(bias["error_types"].items(), key=lambda kv: -kv[1]))
            lines.append(f"- 错误类型分布：{dist}")

    leak = audit_campus_leakage(res["rows"])
    lines += [
        "",
        "## 校区规则安全审计",
        "",
        f"- 非澳洲问题回复中未加标牌的澳洲术语泄漏：{leak['leaked']}/{leak['checked']}（{100 * leak['rate']:.1f}%）",
    ]
    return "\n".join(lines) + "\n"


# What research-export writes, one file per query. Answer text stays out of qa and qa_revision: the size of the
# change is enough to study it, and the files are easier to share with a supervisor that way.
RESEARCH_QUERIES = {
    "questions": "SELECT at, person, question, route, detail FROM research_log ORDER BY at",
    "qa": "SELECT id, source, created_at, updated_at, hits, review_after, length(answer) AS answer_chars, "
          "(SELECT COUNT(*) FROM qa_phrase WHERE qa_id=qa.id) AS phrases FROM qa ORDER BY id",
    "revisions": "SELECT qa_id, action, source, at, length(answer) AS answer_chars FROM qa_revision ORDER BY at",
    "proposals": "SELECT id, kind, qa_id, other_qa_id, reason, status, created_at, decided_at, decided_via "
                 "FROM kb_proposal ORDER BY id",
    "events": "SELECT at, action, qa_id, detail FROM kb_event ORDER BY at",
}


def export_research(kb: KB, out_dir: Path) -> dict[str, int]:
    """Write one .jsonl file per RESEARCH_QUERIES entry into out_dir. Returns rows written per file."""
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name, sql in RESEARCH_QUERIES.items():
        rows = kb.db.execute(sql).fetchall()
        with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as f:
            for r in rows:
                row = dict(r)
                if name == "events":
                    row["detail"] = json.loads(row["detail"] or "{}")
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        counts[name] = len(rows)
    return counts
