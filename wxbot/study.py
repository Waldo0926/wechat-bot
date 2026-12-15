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
"""
from __future__ import annotations

import csv
import json
import random
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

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
    shared = total = 0
    for i in both:
        qa, qb = set(_QUOTE.findall(ra[i]["reply"] or "")), set(_QUOTE.findall(rb[i]["reply"] or ""))
        if qa and qb:
            shared += len(qa & qb)
            total += len(qa | qb)
    same_route = sum(ra[i]["route"] == rb[i]["route"] for i in both)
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
        f"| {a} 答了，{b} 转人工 | {len(only_a)} |",
        f"| {b} 答了，{a} 转人工 | {len(only_b)} |",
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

REAL_COLS = ["id", "日期", "问题", "现在的结果", "能答吗（1 能答，0 应该转人工）", "参考链接（多个用空格隔开）",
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


def real_candidates(kb: KB, skip_texts: list[str] = ()) -> list[tuple[float, str, str]]:
    """Every distinct real question in the log, oldest first: (time, text, route of its first ask)."""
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
        seen[key] = (r["at"], q, r["route"])
    return list(seen.values())


def export_real(kb: KB, out: Path, n: int = 150, seed: int = 20261215,
                skip_texts: list[str] = ()) -> tuple[int, int]:
    """A sheet of `n` real questions to label, half the bot answered and half it did not when they were asked
    (so both kinds are there whatever the bot does now). Returns (rows written, distinct questions found)."""
    found = real_candidates(kb, skip_texts)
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
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(REAL_COLS)
        for i, (at, q, route) in enumerate(picked, 1):
            result = "没答上" if route in NOT_ANSWERED else f"答了（{route}）"
            w.writerow([f"r{i:03d}", time.strftime("%Y-%m-%d", time.localtime(at)), q, result, "", "", "", ""])
    return len(picked), len(found)


def import_real(path: Path, out: Path) -> tuple[int, int, list[str]]:
    """The labelled sheet as an eval question file. Returns (written, left blank, problems).
    An answerable row needs at least one link, or retrieval and "link in reply" cannot be scored."""
    written, blank, problems, lines = 0, 0, [], []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            mark = (row.get(REAL_COLS[4]) or "").strip()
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
    return written, blank, problems
