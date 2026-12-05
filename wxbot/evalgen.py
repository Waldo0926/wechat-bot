"""More eval questions than anyone has time to write by hand.

eval/questions.jsonl has 50 questions, written and checked by hand. That is too few to tell two models apart:
with 50 the 95% interval of a score is about 25 points wide, with 1000 about 6. This module writes questions
the way the earlier ones were written, from the material the bot answers from, with the answer known in
advance: a model reads one document (a taught Q&A, one of our articles, an official page the Hub has in
Chinese) and writes questions whose answer is in it, as a student or a parent would type them in WeChat,
with one or two points a right answer has to say. The document's link is the expected link.

It also writes questions nothing here can answer (someone's own application, another university, an opinion
about a lecturer), which the bot should forward and not answer.

Checks on what comes back, since a model writing a test can make it too easy:
  * a question that mostly copies the document's title, or one of the phrasings already taught for that pair,
    is dropped (the bot would find it by matching words, not by understanding the question);
  * near duplicates of a question already kept are dropped;
  * the points a right answer must make are copied word for word from the document and checked to be in it, as
    the RAG answer's quotes are: in a first try the model wrote "国际学生没有马来语课" about a page whose table
    lists one for them. A point that is not in the document is dropped, and so is a question left without one;
  * every question keeps where it came from, so a sample can be read by a person and the scores can be split
    by source.

The model that writes the questions (openai/gpt-oss-120b by default) is not one of the models being compared.
It is the judge as well, which is a weakness to keep in mind: hand labels (study.py) are the check on both.

Each document is written to a progress file as soon as it is done, so the run can stop (a day's quota) and go
on later. `finish` then builds the question file.
"""
from __future__ import annotations

import json
import logging
import random
import re
import unicodedata
from pathlib import Path

import aiohttp

from . import config, evaluate, llm
from .crosscheck import _pairs
from .kb import KB

log = logging.getLogger(__name__)

MODEL = "openai/gpt-oss-120b"
EXTRA = {"reasoning_effort": "low"}
PER_CALL = 3                 # documents in one request: fewer requests, still short enough to read carefully
DOC_CHARS = 900
COPY_TITLE = 0.8             # share of the question's character pairs found in the title: a copy, not a question
DUPLICATE = 0.85

SYSTEM = "你在为一个微信问答机器人出测试题。机器人回答 Monash University Malaysia（马莫）新生、在读学生和家长的问题。"

ASK = """下面有 {n} 份资料，每份有编号。按每份后面写的数量出问题，要求：
1. 答案必须能在这份资料里找到，而且是具体的东西：一个步骤、条件、地点、时间、金额、系统或表格的名字。
2. 像真实的学生或家长在微信里打字那样问：口语、简短，可以中英混着写（enrol、unit、census date 这种），可以省略主语。
   不要照抄资料标题，不要说“根据资料”“这个页面”。
3. 同一份资料的几个问题要问不同的点，或者换个身份问（学生、家长）。
4. 资料太空泛，出不了有具体答案的问题，就给它空列表。
每个问题从资料里原样摘 1 到 2 段作为参考要点（正确回答必须说到的内容），一字不差地复制，不要改写、不要总结、不要拼接。
只输出 JSON，不要别的：{{"1": [{{"q": "问题", "points": ["要点"]}}], "2": []}}

{docs}"""

UNANSWERABLE = """出 {n} 个这个机器人不应该自己回答、应该转给真人的问题，主题是：{theme}。
像真实学生或家长在微信里打字那样问，口语、简短，每个问题都不一样。
只输出 JSON：{{"questions": ["问题1", "问题2"]}}"""

THEMES = (
    "问自己的个人情况，只有学校系统里才查得到（我的申请审核到哪了、我的签证批了没、我这次作业多少分）",
    "问别的大学或者别的国家的事（泰莱、诺丁汉马来西亚分校、国内高考志愿、英国签证）",
    "要主观评价或者内部消息（哪个老师给分松、哪个 unit 最水、下学期谁教）",
    "让机器人替自己做事（帮我写作业、帮我改简历、帮我给老师发邮件、帮我代签到）",
    "没公布的将来的事（明年学费会不会涨、下学期考试会不会出某道题）",
    "和留学无关的生活闲事里需要个人判断的（要不要和对象分手、买哪支股票）",
)


def _squash(text: str) -> str:
    """For checking a copied point: no spaces or punctuation, full-width and half-width the same."""
    return re.sub(r"[\s\W_]+", "", unicodedata.normalize("NFKC", text).lower())


def _overlap(a: set[str], b: set[str]) -> float:
    """Share of a's character pairs that b has too."""
    return len(a & b) / len(a) if a else 0.0


def documents(kb: KB, guides_my: int = 270, guides_global: int = 130, seed: int = 7) -> list[dict]:
    """The documents to write questions from, each with a key, a link and how many questions to ask."""
    db = kb.db
    out = []
    owner = {r[0] for r in db.execute("SELECT id FROM qa WHERE source='owner'")}
    for r in db.execute("SELECT ref_id, url, title, text FROM chunk WHERE source='qa' AND part=0 AND url IS NOT NULL"):
        if int(r["ref_id"]) in owner:
            out.append({"key": f"qa:{r['ref_id']}", "kind": "qa", "url": r["url"], "title": r["title"],
                        "text": r["text"], "n": 2, "qa_id": int(r["ref_id"])})
    for r in db.execute("SELECT ref_id, part, url, title, text FROM chunk WHERE source='article' ORDER BY ref_id, part"):
        out.append({"key": f"article:{r['ref_id']}:{r['part']}", "kind": "article", "url": r["url"],
                    "title": r["title"], "text": r["text"], "n": 1})
    for r in db.execute("SELECT ref_id, url, title, text FROM chunk WHERE source='hub_faq' AND part=0"):
        out.append({"key": f"hub_faq:{r['ref_id']}", "kind": "hub_faq", "url": r["url"], "title": r["title"],
                    "text": r["text"], "n": 2})
    pages = db.execute("SELECT ref_id, url, title, text FROM chunk WHERE source='hub_guide' AND part=0 "
                       "AND length(text) >= 200 ORDER BY ref_id").fetchall()
    rng = random.Random(seed)
    for domain, k in (("monash.edu.my", guides_my), ("monash.edu/", guides_global)):
        pool = [r for r in pages if domain in (r["url"] or "")]
        for r in rng.sample(pool, min(k, len(pool))):
            out.append({"key": f"hub_guide:{r['ref_id']}", "kind": "hub_guide", "url": r["url"],
                        "title": r["title"], "text": r["text"], "n": 2})
    return out


def _json(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        got = json.loads(m.group(0)) if m else None
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


async def _call(http: aiohttp.ClientSession, prompt: str, model: str, max_tokens: int) -> dict | None:
    async def once():
        try:
            got = await llm.chat(http, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                                 timeout=120, model=model, max_tokens=max_tokens,
                                 extra=EXTRA if "gpt-oss" in model else None)
        except (llm.LLMError, TimeoutError) as exc:
            log.info("evalgen: %s", exc)
            return None
        return _json(got.text)
    await evaluate._mind_quota([model])
    return await evaluate._retrying(once, "evalgen")


def _done(progress: Path) -> dict[str, dict]:
    return evaluate.load_progress(progress)


async def generate(kb: KB, http: aiohttp.ClientSession, progress: Path, *, model: str = MODEL,
                   docs: list[dict] | None = None, unanswerable: int = 120) -> int:
    """Ask for questions on every document not yet in the progress file. Returns how many documents are done."""
    progress.parent.mkdir(parents=True, exist_ok=True)
    done = _done(progress)
    todo = [d for d in (docs if docs is not None else documents(kb)) if d["key"] not in done]
    log.info("evalgen: %d documents done, %d to go", len(done), len(todo))

    def save(entry: dict) -> None:
        with progress.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        done[entry["id"]] = entry

    for i in range(0, len(todo), PER_CALL):
        batch = todo[i:i + PER_CALL]
        body = "\n\n".join(f"【{k}】出 {d['n']} 个问题\n标题：{d['title']}\n{d['text'][:DOC_CHARS]}"
                           for k, d in enumerate(batch, 1))
        got = await _call(http, ASK.format(n=len(batch), docs=body), model, 600 + 350 * len(batch))
        if got is None:
            continue                                  # not saved: tried again on the next run
        for k, d in enumerate(batch, 1):
            items = got.get(str(k)) or []
            qs = [{"q": str(it.get("q", "")).strip(), "points": [str(p) for p in it.get("points") or [] if p]}
                  for it in items if isinstance(it, dict)]
            save({"id": d["key"], "kind": d["kind"], "url": d["url"], "title": d["title"],
                  "qa_id": d.get("qa_id"), "text": d["text"][:DOC_CHARS], "questions": qs[:d["n"]]})
        if (i // PER_CALL) % 20 == 0:
            log.info("evalgen: %d/%d documents", min(i + PER_CALL, len(todo)), len(todo))

    per = -(-unanswerable // len(THEMES))
    for t, theme in enumerate(THEMES):
        key = f"none:{t}"
        if key in done:
            continue
        got = await _call(http, UNANSWERABLE.format(n=per, theme=theme), model, 1500)
        if got is not None:
            qs = [{"q": str(q).strip(), "points": []} for q in got.get("questions") or []]
            save({"id": key, "kind": "none", "url": None, "title": theme, "qa_id": None, "questions": qs[:per]})
    return len(done)


def finish(kb: KB, progress: Path, out: Path, hand: Path | None = evaluate.QUESTIONS) -> dict[str, int]:
    """Filter what the progress file holds and write an eval question file: the hand-written questions first
    (they are checked by a person and stay comparable with older runs), then the generated ones. Returns
    counts kept and dropped."""
    first = evaluate.load_questions(hand) if hand and hand.exists() else []
    kept: list[dict] = []
    seen: list[set[str]] = [_pairs(q["question"]) for q in first]
    count = {"kept": 0, "copies title": 0, "copies a taught phrasing": 0, "duplicate": 0, "bad length": 0,
             "no points": 0, "point not in the document": 0}
    for entry in _done(progress).values():
        title = _pairs(entry["title"])
        taught = [_pairs(p) for p in kb.phrases(entry["qa_id"])] if entry.get("qa_id") else []
        source = _squash(entry.get("text") or "")
        for it in entry["questions"]:
            q = it["q"]
            pq = _pairs(q)
            points = [p for p in it["points"] if len(_squash(p)) >= 2 and _squash(p) in source]
            count["point not in the document"] += len(it["points"]) - len(points)
            it = {**it, "points": points}
            if not 4 <= len(q) <= 80:
                count["bad length"] += 1
            elif entry["kind"] != "none" and not it["points"]:
                count["no points"] += 1
            elif entry["kind"] != "none" and _overlap(pq, title) >= COPY_TITLE:
                count["copies title"] += 1
            elif any(_overlap(pq, t) >= COPY_TITLE for t in taught):
                count["copies a taught phrasing"] += 1
            elif any(_overlap(pq, s) >= DUPLICATE for s in seen):
                count["duplicate"] += 1
            else:
                seen.append(pq)
                kept.append({"question": q, "answerable": entry["kind"] != "none",
                             "expected_urls": [entry["url"]] if entry["url"] else [],
                             "expected_points": it["points"], "tags": ["generated", entry["kind"]],
                             "from": entry["id"]})
    for n, q in enumerate(kept, 1):
        q["id"] = f"g{n:04d}"
    count["kept"] = len(kept)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in first)
                   + "".join(json.dumps({"id": q.pop("id"), **q}, ensure_ascii=False) + "\n" for q in kept),
                   encoding="utf-8")
    return count


async def main(progress: Path, out: Path, model: str = MODEL, unanswerable: int = 120) -> dict[str, int]:
    kb = KB(config.DB_FILE)
    llm.USAGE_LOG = config.DATA / "eval" / evaluate.USAGE
    async with aiohttp.ClientSession() as http:
        await generate(kb, http, progress, model=model, unanswerable=unanswerable)
    return finish(kb, progress, out)
