"""The knowledge base: Q&A pairs Waldo teaches, 马莫百科 articles, and the bot's own state.

Matching is deliberately model-free: jieba words plus CJK character bigrams, weighted by IDF,
scored as the overlap between the question and each stored phrasing. No tokens are spent and
every answer can be traced back to the row it came from.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jieba

from . import config

jieba.setLogLevel(60)

SCHEMA = """
CREATE TABLE IF NOT EXISTS qa (
    id INTEGER PRIMARY KEY,
    answer TEXT NOT NULL,
    url TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'owner', -- owner | auto_web | auto_ai
    synced_at REAL,                       -- updated_at when import-qa last found it the same as a file
    review_after REAL                     -- 复查: remind the owner in the 22:00 digest from this time on
);
-- Every way of asking a qa row. The first one added is the "main" question.
CREATE TABLE IF NOT EXISTS qa_phrase (
    id INTEGER PRIMARY KEY,
    qa_id INTEGER NOT NULL REFERENCES qa(id) ON DELETE CASCADE,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS article (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    digest TEXT,
    content TEXT,
    published_at REAL,
    fetched_at REAL NOT NULL
);
-- Questions the bot could not answer, waiting for Waldo.
CREATE TABLE IF NOT EXISTS pending (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL,
    question TEXT NOT NULL,
    created_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',   -- open | answered | ignored
    qa_id INTEGER,
    -- Misses a person sends close together are one question (several lines), sent to Waldo as one note.
    updated_at REAL,                       -- when the last line was added
    parts INTEGER NOT NULL DEFAULT 1,      -- lines in question
    noted INTEGER NOT NULL DEFAULT 1       -- lines in the last note Waldo was sent; parts > noted: note due
);
CREATE TABLE IF NOT EXISTS contact (
    user_id TEXT PRIMARY KEY,
    context_token TEXT,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    messages INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
-- Messages for people we cannot push to (公众号 users): shown with the reply to their next message.
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at REAL NOT NULL,
    delivered_at REAL
);
CREATE TABLE IF NOT EXISTS log (
    id INTEGER PRIMARY KEY,
    at REAL NOT NULL,
    user_id TEXT NOT NULL,
    question TEXT NOT NULL,
    route TEXT NOT NULL,          -- qa | hub | article | miss | command
    detail TEXT
);
-- Per-user moderation rules set by the owner: 'no_forward' (bot answers, never forwards to owner)
-- or 'muted' (bot ignores every message silently). Keyed by person_key() so one MonashGuide wxid
-- covers private chats and every group. Kept outside contact so 「删除我的数据」 cannot clear it.
CREATE TABLE IF NOT EXISTS user_rule (
    person TEXT PRIMARY KEY,
    mode TEXT NOT NULL,           -- no_forward | muted
    sample TEXT,
    created_at REAL NOT NULL
);
-- Suggestions to optimise, expand or merge existing Q&As; never applied silently, reviewed at 22:00.
CREATE TABLE IF NOT EXISTS kb_proposal (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,           -- add_phrase | update_qa | merge_qa
    qa_id INTEGER NOT NULL,       -- target Q&A to keep/update
    other_qa_id INTEGER,          -- merge_qa: narrower old Q&A to fold into qa_id
    phrase TEXT,                  -- add_phrase: new phrasing
    answer TEXT,                  -- update_qa: proposed full answer
    url TEXT,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',   -- open | approved | rejected
    created_at REAL NOT NULL
);
-- A pair as it was before an edit, a phrasing change, a merge, an import or a delete. The matcher never
-- reads this table, so a replaced answer cannot come back as a reply; 撤销, 历史 and 回滚 read it.
-- No foreign key: the old versions of a deleted pair are what brings it back.
CREATE TABLE IF NOT EXISTS qa_revision (
    id INTEGER PRIMARY KEY,
    qa_id INTEGER NOT NULL,
    action TEXT NOT NULL,         -- update | phrases | delete | import | rollback
    answer TEXT NOT NULL,
    url TEXT,
    phrases TEXT NOT NULL,        -- JSON list, the first one is the main question
    source TEXT,
    at REAL NOT NULL              -- when this version was replaced
);
CREATE INDEX IF NOT EXISTS revision_by_qa ON qa_revision(qa_id, id);
-- What the owner decided, and when: the digit he picked after "回 1/2/3/0", every 撤销, and what became of each
-- question sent to him. qa_revision has the before and after of an edit; this has the choice behind it and how
-- long he took. No user id and no question text: these are the owner's own actions.
CREATE TABLE IF NOT EXISTS kb_event (
    id INTEGER PRIMARY KEY,
    at REAL NOT NULL,
    action TEXT NOT NULL,         -- owner_choice | undo | handoff_closed
    qa_id INTEGER,
    detail TEXT NOT NULL DEFAULT '{}'   -- JSON
);
CREATE INDEX IF NOT EXISTS event_by_time ON kb_event(at);
-- The question log kept for research when WXBOT_RESEARCH_SALT is set (config.RESEARCH_SALT): the same rows
-- as log, with the user id replaced by an HMAC of it, kept for RESEARCH_DAYS instead of LOG_DAYS.
CREATE TABLE IF NOT EXISTS research_log (
    id INTEGER PRIMARY KEY,
    at REAL NOT NULL,
    person TEXT NOT NULL,
    question TEXT NOT NULL,
    route TEXT NOT NULL,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS research_by_time ON research_log(at);
CREATE INDEX IF NOT EXISTS research_by_person ON research_log(person);
-- take_outbox runs on every 公众号 message, open_pending on every miss; the log only grows.
CREATE INDEX IF NOT EXISTS outbox_by_user ON outbox(user_id, delivered_at);
CREATE INDEX IF NOT EXISTS pending_by_status ON pending(status);
CREATE INDEX IF NOT EXISTS log_by_time ON log(at);
CREATE INDEX IF NOT EXISTS phrase_by_qa ON qa_phrase(qa_id);
"""

STOPWORDS = set(
    "的 了 吗 呢 啊 呀 吧 嘛 哦 哈 是 在 我 你 他 她 它 我们 你们 他们 这 那 这个 那个 这些 那些 "
    "怎么 怎么样 怎样 如何 什么 啥 哪 哪里 哪儿 哪个 哪些 为什么 为啥 多少 几 请问 请 问 问下 问一下 一下 "
    "有 没有 有没有 可以 能 能不能 可不可以 要 需要 会 想 想问 知道 大家 谁 就 都 也 还 和 与 及 或 或者 "
    "吗? 嗯 呃 麻烦 谢谢 感谢 一个 一些 是不是 应该 得 地 着 过 被 把 给 对 从 到 跟 "
    # Parents ask for their child and open politely: "您好，请问孩子怎么交学费" is "怎么交学费".
    "您 您好 你好 老师 老师好 打扰 打扰了 孩子 小孩 我家 家长 女儿 儿子 "
    "a an the is are was were do does did i you we to of in on for and or how what when where which "
    "can could should would will my me it this that there any".split()
)

# Log routes that sent the asker an answer (Brain.answer).
ANSWERED = {"official", "qa", "hub", "article", "mixed", "rag", "rag_rewrite", "web_rag", "ai_life"}

# Old versions kept per pair (qa_revision).
REVISIONS_KEPT = 20

_CJK = re.compile(r"[一-鿿]+")
_WORD = re.compile(r"[a-z0-9]+|[一-鿿]+")
_UNIT = re.compile(r"\b([a-z]{3}\d{4})\b")
# Not \b before "level": Chinese is written right up against it ("最多可以选level 3吗"), and \b sees no boundary there.
_LEVEL = re.compile(r"(?<![a-z0-9])level\s*([1-9])(?!\d)")
# Words that name one thing among many like it: a phrasing about level 2 or FIT2102 says nothing about
# level 1 or FIT2004, however much of the rest of the question it shares.
_PINS = (re.compile(r"level[1-9]"), re.compile(r"[a-z]{3}\d{4}"))


# Words that say what kind of answer is wanted (a time, a deadline, how long) and not what it is about.
# They are rare among the taught phrasings, so they weigh a lot: "护照最晚什么时候要交？" shared only 最晚 and 时候
# with "最晚什么时候到学校" and got the Student Pass answer at 0.75, and so did six other deadline questions in
# the 1208 eval questions. A pair that shares nothing but these with the question counts half: never a direct
# answer or a "你问的是不是…", still an "almost hit" in 未命中.
_FRAME_CHARS = set("最晚早时候久多长提前截止期限间日号几月年读开始结束有效一学期")
_FRAME_WORDS = {"deadline", "due", "when", "start", "end"}
_FRAME_YEAR = re.compile(r"20\d\d")
_APPLICATION_FRAME = {"申请", "申請", "请申", "請申", "apply", "applying", "application", "applications", "request"}
FRAME_ONLY = 0.5


def _only_frame(common: set[str]) -> bool:
    return all(t in _FRAME_WORDS or set(t) <= _FRAME_CHARS or bool(_FRAME_YEAR.fullmatch(t)) for t in common)


def _only_application_frame(tokens: set[str]) -> bool:
    return _only_frame(tokens - _APPLICATION_FRAME)


def _clash(q: set[str], toks: set[str]) -> bool:
    """True when the question and the pair each name a level (or unit code) and not the same one."""
    for pin in _PINS:
        a = {t for t in q if pin.fullmatch(t)}
        b = {t for t in toks if pin.fullmatch(t)}
        if a and b and not a & b:
            return True
    return False
# Words that say who is asking or where, not what about. "马来西亚校区怎么打印" is a printing question,
# but 马来西亚 alone is five tokens (the word and its bigrams) against one for 打印, and it pulled the
# question to whichever pair mentions the campus most ("马来西亚校区在哪", the Student Pass answer).
# 国际生, 本地生, 新生 and a 学长 at the end did the same. Each is (group, name, pattern); two names in
# one group exclude each other, so a pair taught for local students only never answers an international one.
# 马来语 / 马来文 / 马来人 name a language or people, not the campus. Student patterns are taken out
# before campus ones, so 马来西亚学生 goes as a whole.
_CONTEXT = (
    ("student", "intl", re.compile(r"国际(?:学)?生|留学生|中国(?:学)?生|外国(?:学)?生|international\s*students?")),
    # 马来西亚学生 is a local student, not the campus: the MPU rules differ between the two kinds.
    ("student", "local", re.compile(r"马来西亚(?:本地)?(?:学生(?!邮箱|卡|证|签|账|中心|宿舍|服务|会|事务)|人|籍)|本地(?:学)?生|local\s*students?|malaysians?")),
    ("campus", "my", re.compile(r"(?:monash\s*)?(?:马来西亚(?:校区|分校)?(?!本地|学生(?!邮箱|卡|证|签|账|中心|宿舍|服务|会|事务)|人|籍)|马来校区|马来(?![语文人西])|马校|大马|双威)|"
                                r"monash\s*malaysia|malaysia\s*campus|malaysia(?!n)|sunway")),
    ("campus", "au", re.compile(r"(?:monash\s*)?(?:澳(?:洲|大利亚)(?:校区|本部|分校)?|克莱顿|考菲尔德)|"
                                r"monash\s*australia|australia\s*campus|australia|clayton|caulfield")),
    ("stage", "new", re.compile(r"大一新生|新同学|新生|大一|freshman|first[\s-]*year")),
    ("degree", "pg", re.compile(r"研究生(?!院)|硕士(?:生)?|博士(?:生)?|(?<![a-z0-9])(?:postgraduate|master(?:'s|s)?|ph\.?d\.?)(?![a-z0-9])")),
    ("degree", "ug", re.compile(r"本科(?:生)?|(?<![a-z0-9])(?:undergraduate|bachelor(?:'s|s)?)(?![a-z0-9])")),
    ("person", "senior", re.compile(r"(?:waldo\s*)?(?:学长|学姐)(?:好)?|waldo")),
)


# What a phrasing scores, once the campus and kind of student are taken out, for each of the two that it
# names and the question does not, or for missing the kind of student the question and a rival pair name.
# Far enough below 1.0 to clear WXBOT_QA_MARGIN.
CONTEXT_MISSING = 0.95

# Groups where the answer differs by name. A phrasing for 新生 or one ending in 学长 asks the same thing.
_STRICT = {"campus", "student", "degree"}
# Groups where a pair that names what the question names beats one that names nothing. Not the campus:
# most pairs are for Malaysia without saying so, and "马来西亚校区怎么打印" is answered by "怎么打印".
_MISSED = {"student", "degree"}


def contexts(text: str) -> set[tuple[str, str]]:
    """(group, name) for each kind of asker or campus the text names."""
    low = text.lower()
    return {(group, name) for group, name, pattern in _CONTEXT if pattern.search(low)}


def without_context(text: str) -> str:
    low = text.lower()
    for _, _, pattern in _CONTEXT:
        low = pattern.sub(" ", low)
    return low


def _other_context(asked: set[tuple[str, str]], pair: set[tuple[str, str]]) -> bool:
    """True when the pair is for another campus or kind of student than the question names."""
    for group in {g for g, _ in asked}:
        a = {n for g, n in asked if g == group}
        b = {n for g, n in pair if g == group}
        if b and not a & b:
            return True
    return False


# Multi-character stopwords cut a CJK run before bigrams are taken, so 怎么申请 does not leave 么申
# behind: that bigram made "怎么申请宿舍" look like "怎么申请交换".
_STOP_RUN = re.compile("|".join(sorted((w for w in STOPWORDS if len(w) > 1 and _CJK.fullmatch(w)),
                                       key=len, reverse=True)))


# Not 嘛: 干嘛 is a word. 急 and 在线等 at the end say how soon, not what about.
_PARTICLE = re.compile(r"(?:[呀啊呢哦啦喔咯吗]|急|在线等)+(?=[\s\W]|$)")


def split_tokens(text: str) -> tuple[set[str], set[str]]:
    """(words, bigrams). Words come from jieba; bigrams are CJK character pairs, which catch
    phrasings jieba cuts differently (延期交 / 延期提交) but also produce junk across word
    boundaries (去意 in 想去意大利), so the index only counts a query bigram it has seen."""
    # "level 2" is one word: a lone digit is dropped below, and "level 1 的课最多几门" got the level 2 answer.
    text = _LEVEL.sub(r"level\1", text.lower())
    # jieba keeps a particle at the end of a clause on the word before it: 怎么交呀 gave 交呀, not 交.
    text = _PARTICLE.sub(" ", text)
    words: set[str] = set()
    for w in jieba.lcut_for_search(text):
        w = w.strip()
        if not w or w in STOPWORDS or not _WORD.fullmatch(w):
            continue
        if len(w) == 1 and not _CJK.fullmatch(w):
            continue
        words.add(w)
    grams: set[str] = set()
    for run in _CJK.findall(_STOP_RUN.sub(" ", text)):
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg[0] not in STOPWORDS and bg[1] not in STOPWORDS and bg not in STOPWORDS:
                grams.add(bg)
    return words, grams - words


def tokens(text: str) -> set[str]:
    words, grams = split_tokens(text)
    return words | grams


# What students type for the topics 马莫百科 writes about, mapped to the words its titles and summaries
# use: the systems guide calls Moodle 学习平台 and Allocate+ 课表系统, and nobody types 缴费 for 学费.
# Only article matching uses this; a taught answer learns other phrasings through 也问.
ARTICLE_SYNONYMS = {
    "moodle": "学习平台", "作业": "学习平台", "assignment": "学习平台",
    "allocate": "课表系统 排课", "课表": "课表系统 排课", "上课时间": "课表系统 排课", "timetable": "课表系统 排课",
    "学费": "缴费", "交钱": "缴费", "付款": "缴费", "fees": "缴费",
    "注册": "报到", "入学": "报到", "开学": "报到",
    "台湾": "入台证 赴台",
    "exchange": "交换",
    "visa": "签证",
    "wes": "选课", "enrol": "选课", "enrolment": "选课",
    "邮箱": "学生邮箱", "email": "学生邮箱",
    "学位": "毕业", "毕业典礼": "毕业",
}

# Words that say little about which article fits ("我是学生"), so they never match one on their own.
_GENERIC = {"学生", "同学", "学校", "大学", "课程", "monash", "马莫", "百科", "指南"}

# jieba cuts 报到 into 报 + 到, and 到 is a stopword, so neither the title nor "怎么报到" kept the word.
jieba.add_word("报到")


def expand_for_articles(question: str) -> str:
    """The question in the articles' own words: each synonym replaces what the student typed, so the
    word they used does not count as a miss against the article."""
    text = question.lower()
    for k, v in ARTICLE_SYNONYMS.items():
        text = text.replace(k, f" {v} ") if _CJK.fullmatch(k) else re.sub(rf"(?<![a-z0-9]){k}(?![a-z0-9])", f" {v} ", text)
    return text


# How far ahead of the next pair a word-for-word phrasing is placed. More than WXBOT_QA_MARGIN's default.
EXACT_LEAD = 0.1


@dataclass
class Match:
    kind: str          # qa | article
    id: int
    score: float
    phrase: str        # the stored phrasing (or article title) that matched


_SQUEEZE = re.compile(r"[\W_]+")


def squeeze(text: str) -> str:
    """Lower case with no spaces or punctuation: how two phrasings are compared word for word."""
    return _SQUEEZE.sub("", text.lower())


def person_key(user_id: str) -> str:
    """Stable per-person identity across private and group chats on MonashGuide (pc:<room>|<wxid> -> pc:<wxid>)."""
    if user_id.startswith("pc:") and "|" in user_id:
        return "pc:" + user_id.split("|", 1)[1]
    return user_id


def research_id(user_id: str) -> str:
    """The research archive's name for a person, or "" when the archive is off. An HMAC rather than a plain
    hash: openids are not secret, so a plain hash could be reversed by hashing every openid we have."""
    salt = config.RESEARCH_SALT
    if not salt:
        return ""
    digest = hmac.new(salt.encode(), person_key(user_id).encode(), hashlib.sha256).hexdigest()
    return digest[:16]


# "A不A" and "有没有" ask a question; they deny nothing.
_YES_NO = re.compile(r"(.)不\1|有没有|没关系|没问题|没事|不好意思|不知道|不清楚|不确定|不太(懂|清楚|明白)")
_NEG = re.compile(r"没有|没|不用|不能|不可以|不需要|不要|不想|不会|不够|不到|不了|不及格|无法|未|别")


def denies(text: str) -> bool:
    """True when the text says something is absent or not so: 没有高考成绩, 不用体检, 分数不够.

    Matching drops 没有 and 不 as stopwords, so "没有高考成绩可以申请吗" scored 1.0 against the phrasing
    "高考成绩可以申请吗" and got the answer for the opposite case."""
    return bool(_NEG.search(_YES_NO.sub("", text)))


def clear_lead(matches: list[Match], margin: float) -> bool:
    """True unless another pair scores within margin of the best one. 期末考试在哪考 is about as close
    to 期末考试什么时候 as to 期末考试能推迟吗: the shared rare words decide both scores, so neither
    answer is a sure one."""
    return len(matches) < 2 or matches[0].score - matches[1].score >= margin


def synonym_rewriter(groups: list[list[str]]) -> Callable[[str], str] | None:
    """A function that writes every word of a synonym group as the group's first word, in the text
    itself (签证=visa=emgs: "visa怎么续签" becomes "签证怎么续签"), so the question and the stored
    phrasings are tokenised in the same words. Latin words match whole words only; Chinese anywhere.
    Longer words are replaced first, so 学生签证 is not cut to 学生 + 签证's replacement."""
    first: dict[str, str] = {}
    for g in groups:
        for w in g[1:]:
            first.setdefault(w, g[0])
    if not first:
        return None
    parts = []
    for w in sorted(first, key=len, reverse=True):
        parts.append(re.escape(w) if _CJK.fullmatch(w) else rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])")
    pattern = re.compile("|".join(parts))
    return lambda text: pattern.sub(lambda m: f" {first[m.group(0)]} ", text.lower())


class _Index:
    """IDF-weighted overlap over a small in-memory corpus. Rebuilt whenever the DB changes."""

    def __init__(self, docs: list[tuple[int, str, set[str]]], rewrite: Callable[[str], str] | None = None):
        self.rewrite = rewrite
        self.docs = docs
        n = len(docs)
        df: dict[str, int] = {}
        for _, _, toks in docs:
            for t in toks:
                df[t] = df.get(t, 0) + 1
        self.df = df
        self.n = n
        # Per pair, not per phrasing: 「二年级的课最多选几门」 names no level, but its pair answers for level 2.
        self.pins: dict[int, set[str]] = {}
        for doc_id, _, toks in docs:
            self.pins.setdefault(doc_id, set()).update(t for t in toks if any(p.fullmatch(t) for p in _PINS))
        self.unseen = math.log(n + 2) + 1.0

    def idf(self, t: str) -> float:
        d = self.df.get(t)
        return self.unseen if d is None else math.log((self.n + 1) / (d + 0.5)) + 1.0

    def query(self, text: str) -> set[str]:
        words, grams = split_tokens(self.rewrite(text) if self.rewrite else text)
        return words | {g for g in grams if g in self.df}

    def search(self, q: set[str], *, symmetric: bool, limit: int = 5,
               weigh: Callable[[int, str], float] | None = None) -> list[tuple[int, float, str]]:
        if not q or not self.docs:
            return []
        qw = {t: self.idf(t) for t in q}
        qsum = sum(qw.values())
        # Only when the question has a topic of its own: "什么时候要到" (马来西亚 taken out as a campus) has none,
        # so its frame words are all there is to match on.
        asks_about = not _only_frame(q)
        has_application_topic = not _only_application_frame(q)

        def off_topic(common: set[str]) -> bool:
            return asks_about and _only_frame(common)
        best: dict[int, tuple[float, str]] = {}
        for doc_id, phrase, toks in self.docs:
            common = q & toks
            weight = weigh(doc_id, phrase) if weigh else 1.0
            if not common or not weight or symmetric and _clash(q, self.pins[doc_id]):
                continue
            hit = sum(qw[t] for t in common)
            qc = hit / qsum
            application_only = bool(common & _APPLICATION_FRAME) and has_application_topic and _only_application_frame(common)
            if application_only and not symmetric:
                continue
            if symmetric:
                dsum = sum(self.idf(t) for t in toks)
                dc = hit / dsum if dsum else 0.0
                score = 2 * qc * dc / (qc + dc) if qc + dc else 0.0
                # A shared unit code (FIT2004) is a strong signal the question is about the same thing.
                if _UNIT.search(" ".join(common)):
                    score = min(1.0, score + 0.1)
                if off_topic(common):
                    score *= FRAME_ONLY
            else:
                score = qc
            score *= weight
            if application_only:
                # Keep near misses visible to the owner's diagnostics, below either reply threshold.
                score = min(score, 0.95 * min(config.QA_WEAK, config.QA_STRONG))
            if score > best.get(doc_id, (0.0, ""))[0]:
                best[doc_id] = (score, phrase)
        ranked = sorted(best.items(), key=lambda kv: -kv[1][0])[:limit]
        return [(doc_id, s, p) for doc_id, (s, p) in ranked]


class KB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        # Deleted rows are overwritten, not just unlinked: a purged question must not stay readable in the
        # free pages of the file and of every backup taken from it (issue #10).
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.executescript(SCHEMA)
        self._migrate()
        # Reentrant, so that phrase_conflicts can hold it across a trial insert and the matching it runs.
        self._lock = threading.RLock()
        self._qa_index: _Index | None = None
        self._qa_bare: _Index | None = None
        self._qa_bare_empty: set[tuple[int, str]] = set()
        self._qa_context: dict[int, set[tuple[str, str]]] = {}
        self._data_version = self._current_data_version()
        self._art_index: _Index | None = None

    def _migrate(self) -> None:
        """Columns added after a database was created. Rows already there were sent to Waldo (noted 1)."""
        have = {r["name"] for r in self.db.execute("PRAGMA table_info(pending)")}
        for name, kind in (("updated_at", "REAL"), ("parts", "INTEGER NOT NULL DEFAULT 1"),
                           ("noted", "INTEGER NOT NULL DEFAULT 1")):
            if name not in have:
                self.db.execute(f"ALTER TABLE pending ADD COLUMN {name} {kind}")
        qa_cols = {r["name"] for r in self.db.execute("PRAGMA table_info(qa)")}
        if "source" not in qa_cols:
            self.db.execute("ALTER TABLE qa ADD COLUMN source TEXT NOT NULL DEFAULT 'owner'")
        if "synced_at" not in qa_cols:
            self.db.execute("ALTER TABLE qa ADD COLUMN synced_at REAL")
        if "review_after" not in qa_cols:
            self.db.execute("ALTER TABLE qa ADD COLUMN review_after REAL")
        # Proposals closed before these columns existed keep NULL: when and how they were decided is unknown.
        prop_cols = {r["name"] for r in self.db.execute("PRAGMA table_info(kb_proposal)")}
        if "decided_at" not in prop_cols:
            self.db.execute("ALTER TABLE kb_proposal ADD COLUMN decided_at REAL")
        if "decided_via" not in prop_cols:
            self.db.execute("ALTER TABLE kb_proposal ADD COLUMN decided_via TEXT")

    # -- indexes ---------------------------------------------------------------------------
    def _current_data_version(self) -> int:
        return self.db.execute("PRAGMA data_version").fetchone()[0]

    def _refresh_if_changed(self) -> None:
        """PRAGMA data_version moves when *another* connection commits (the CLI, the mamo sync
        timer). Our own writes invalidate directly."""
        v = self._current_data_version()
        if v != self._data_version:
            self._data_version = v
            self._invalidate()

    def _invalidate(self) -> None:
        self._qa_index = None
        self._art_index = None

    def _qa(self) -> _Index:
        self._refresh_if_changed()
        if self._qa_index is None:
            rewrite = synonym_rewriter(self.synonyms()) or (lambda text: text)
            rows = self.db.execute("SELECT qa_id, text FROM qa_phrase").fetchall()
            self._qa_index = _Index([(r["qa_id"], r["text"], tokens(rewrite(r["text"]))) for r in rows], rewrite)
            # The same phrasings with those words taken out, for matching what a question asks about.
            # A phrasing that is only a campus ("马来西亚校区在哪" leaves 在哪) has nothing left and is not in it.
            bare = [(r["qa_id"], r["text"], tokens(rewrite(without_context(r["text"])))) for r in rows]
            self._qa_bare = _Index([d for d in bare if d[2]], rewrite)
            self._qa_bare_empty = {(doc_id, text) for doc_id, text, toks in bare if not toks}
            # Who a pair is for: what every phrasing of it names. "去澳洲交换" among the exchange
            # phrasings is a destination, and the others name no campus, so that pair is for both.
            self._qa_context = {}
            for r in rows:
                named = contexts(r["text"])
                self._qa_context[r["qa_id"]] = self._qa_context.get(r["qa_id"], named) & named
        return self._qa_index

    # -- synonyms (issue #8) -----------------------------------------------------------------------
    # Groups of words that mean the same thing to a student (签证=visa=EMGS), kept in kv as one line per
    # group. Matching replaces each by the group's first word, so a taught answer phrased with 签证 is found
    # by a question that says visa. Model-free, like the rest of the matching.
    def synonyms(self) -> list[list[str]]:
        return [line.split("=") for line in self.kv_get("synonyms").split("\n") if "=" in line]

    def _save_synonyms(self, groups: list[list[str]]) -> None:
        self.kv_set("synonyms", "\n".join("=".join(g) for g in groups if len(g) > 1))
        self._invalidate()

    def add_synonyms(self, words: list[str]) -> list[str]:
        """Make words one term. Joins any group that already holds one of them. Returns the group."""
        new = []
        for w in (w.strip().lower() for w in words):
            if w and w not in new:
                new.append(w)
        if len(new) < 2:
            return new
        groups, group = [], new
        for g in self.synonyms():
            if set(g) & set(group):
                group = g + [w for w in group if w not in g]
            else:
                groups.append(g)
        with self._lock:
            self._save_synonyms(groups + [group])
        return group

    def remove_synonym(self, word: str) -> bool:
        word = word.strip().lower()
        groups = self.synonyms()
        if not any(word in g for g in groups):
            return False
        with self._lock:
            self._save_synonyms([[w for w in g if w != word] for g in groups])
        return True

    def rewrite(self, text: str) -> str:
        """The text in the synonyms' first words (what 「查」 and the tests see)."""
        fn = synonym_rewriter(self.synonyms())
        return fn(text) if fn else text

    def _art(self) -> tuple[_Index, _Index]:
        """Two indexes over the same articles: title + digest, and the full text."""
        self._refresh_if_changed()
        if self._art_index is None:
            rows = self.db.execute("SELECT id, title, digest, content FROM article").fetchall()
            heads = [(r["id"], r["title"], tokens(f"{r['title']} {r['digest'] or ''}")) for r in rows]
            full = [(r["id"], r["title"], tokens(f"{r['title']} {r['digest'] or ''} {(r['content'] or '')[:6000]}"))
                    for r in rows]
            self._art_index = (_Index(heads), _Index(full))
        return self._art_index

    def match_qa(self, question: str, limit: int = 3) -> list[Match]:
        with self._lock:
            idx = self._qa()
            hits = idx.search(idx.query(question), symmetric=True, limit=limit)
            named = contexts(question)
            bare = self._qa_bare
            asks = bare.query(without_context(question)) if named and bare else set()
            if asks:
                # The campus, the kind of student, 新生 or 学长 say who asks, not what about, yet 马来西亚
                # alone is five tokens (the word and its bigrams) against one for 打印: "马来西亚校区怎么打印"
                # got "马来西亚校区在哪" and then the Student Pass answer. So such a question is matched on
                # what is left once those words are taken out of both sides. Only when nothing is left
                # ("马来西亚校区在哪里") does the whole question decide.
                #
                # A phrasing for another campus or kind of student is left out, so "马来西亚签证" never ties
                # with an Australian visa answer. One that names a campus or kind of student the question
                # does not counts a little less for each: "本地学生通识课" is "通识课" once 本地学生 is gone
                # and must not tie with the general pair.
                def weigh(doc_id: int, phrase: str) -> float:
                    said = contexts(phrase)
                    if _other_context(named, self._qa_context.get(doc_id, set())) or _other_context(named, said):
                        return 0.0
                    return CONTEXT_MISSING ** len({g for g, _ in said - named} & _STRICT)
                hits = bare.search(asks, symmetric=True, limit=limit + 5, weigh=weigh)
                # When a pair taught for the kind of student the question names is among them, the ones
                # that do not name it give way to it. Otherwise "我是国际生，选课在哪" is simply a question
                # about choosing units.
                kinds = {c for c in named if c[0] in _MISSED}
                if kinds and any(kinds <= contexts(phrase) for _, _, phrase in hits):
                    hits = sorted(((d, sc if kinds <= contexts(ph) else sc * CONTEXT_MISSING, ph)
                                   for d, sc, ph in hits), key=lambda h: -h[1])
                hits = hits[:limit]
            elif named:
                # A question with only context words (such as "研究生" or "本地生") must not match
                # a topic-specific phrasing like "研究生要修MPU吗" or "本地生MPU". Only phrasings
                # whose own non-context tokens are also empty (such as "马来西亚校区在哪") qualify.
                def weigh_empty(doc_id: int, phrase: str) -> float:
                    if (doc_id, phrase) not in self._qa_bare_empty:
                        return 0.0
                    return 0.0 if _other_context(named, contexts(phrase)) else 1.0
                hits = idx.search(idx.query(question), symmetric=True, limit=limit, weigh=weigh_empty)
            # The pair that was taught this very question, word for word. Stopwords can make another pair
            # score the same 1.0 (没有 is dropped), and the tie turned a sure answer into "你问的是不是…"
            # about the wrong one. Only when exactly one pair has the phrasing: taught twice is a real tie.
            # "马来西亚校区没有高考成绩可以申请吗" is still word for word "没有高考成绩可以申请吗".
            original = squeeze(question)
            asked = {original} | ({squeeze(without_context(question))} if asks else set())
            asked.discard("")
            same, verbatim = set(), set()
            for doc_id, phrase, _ in idx.docs:
                normalised = squeeze(phrase)
                if normalised in asked:
                    same.add(doc_id)
                    if normalised == original:
                        verbatim.add(doc_id)
        out = [Match("qa", i, s, p) for i, s, p in hits]
        if limit > 0 and len(same) == 1:
            (exact,) = same
            found = next((m for m in out if m.id == exact), None)
            if found or exact in verbatim:
                rest = [m for m in out if m.id != exact]
                lead = max([found.score if found else 1.0] + [m.score + EXACT_LEAD for m in rest])
                out = [Match("qa", exact, lead, question)] + rest[:limit - 1]
        return out

    def match_articles(self, question: str, limit: int = 3) -> list[Match]:
        """Score = 0.6 x coverage by title/digest + 0.4 x coverage by full text. The title is what
        the article is about; the body mentions many things in passing (签证 in a travel guide)."""
        with self._lock:
            heads, full = self._art()
            # Single characters (选, 交, 用 in 怎么选课/学费怎么交/怎么用) carry no topic and only dilute
            # coverage; a taught answer still sees them.
            q = {t for t in full.query(expand_for_articles(question)) if len(t) >= 2}
            head_scores = {i: s for i, s, _ in heads.search(q, symmetric=False, limit=len(heads.docs))}
            head_toks = {d: t for d, _, t in heads.docs}
            full_toks = {d: t for d, _, t in full.docs}
            out = []
            for i, s, title in full.search(q, symmetric=False, limit=len(full.docs)):
                matched = q & full_toks[i]
                # At least two distinct matched terms, so one common word in a body can't pull in an article.
                # One is enough when it is what this article's title or summary is about and few others
                # share it: "怎么选课" is a fair question, while 指南 or monash is in every title.
                if len(matched) < 2 and not (matched and all(
                        t in head_toks[i] and t not in _GENERIC and heads.df.get(t, 0) <= max(1, heads.n // 2)
                        for t in matched)):
                    continue
                out.append(Match("article", i, 0.6 * head_scores.get(i, 0.0) + 0.4 * s, title))
        out.sort(key=lambda m: -m.score)
        return out[:limit]

    # -- qa ----------------------------------------------------------------------------------
    def add_qa(self, question: str, answer: str, url: str | None = None, *, source: str = "owner",
               qa_id: int | None = None) -> int:
        """qa_id: bring a deleted pair back under its old number, when nothing has taken it since."""
        now = time.time()
        with self._lock:
            if qa_id is not None and self.get_qa(qa_id):
                qa_id = None
            cur = self.db.execute("INSERT INTO qa(id, answer, url, created_at, updated_at, source) VALUES (?,?,?,?,?,?)",
                                  (qa_id, answer, url, now, now, source))
            qa_id = cur.lastrowid
            self.db.execute("INSERT INTO qa_phrase(qa_id, text) VALUES (?,?)", (qa_id, question))
            self._invalidate()
        return qa_id

    def auto_qa_since(self, since: float) -> list[sqlite3.Row]:
        """Auto-added Q&A rows created since `since` (for the nightly 22:00 owner digest)."""
        return self.db.execute(
            "SELECT qa.id, qa.answer, qa.url, qa.source, qa.created_at, "
            "(SELECT text FROM qa_phrase WHERE qa_id=qa.id ORDER BY id LIMIT 1) AS question "
            "FROM qa WHERE qa.source!='owner' AND qa.created_at>=? ORDER BY qa.id",
            (since,),
        ).fetchall()

    # -- kb optimisation proposals ------------------------------------------------------------
    def add_proposal(self, kind: str, qa_id: int, reason: str, *, other_qa_id: int | None = None,
                     phrase: str | None = None, answer: str | None = None, url: str | None = None) -> int | None:
        assert kind in {"add_phrase", "update_qa", "merge_qa"}
        dup = self.db.execute(
            "SELECT id FROM kb_proposal WHERE status='open' AND kind=? AND qa_id=? "
            "AND COALESCE(other_qa_id, -1)=? AND COALESCE(phrase, '')=?",
            (kind, qa_id, -1 if other_qa_id is None else other_qa_id, phrase or ""),
        ).fetchone()
        if dup:
            return None
        cur = self.db.execute(
            "INSERT INTO kb_proposal(kind, qa_id, other_qa_id, phrase, answer, url, reason, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (kind, qa_id, other_qa_id, phrase, answer, url, reason, time.time()),
        )
        return cur.lastrowid

    def open_proposals(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM kb_proposal WHERE status='open' ORDER BY id LIMIT ?", (limit,)
        ).fetchall()

    def get_proposal(self, pid: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM kb_proposal WHERE id=?", (pid,)).fetchone()

    def close_proposal(self, pid: int, status: str, via: str = "single") -> None:
        """via says who decided: single (the owner named this P), bulk (采纳/驳回 全部) or auto (the bot closed it,
        e.g. the target pair is gone or the phrasing would take another pair's questions)."""
        assert via in {"single", "bulk", "auto"}
        self.db.execute("UPDATE kb_proposal SET status=?, decided_at=?, decided_via=? WHERE id=?",
                        (status, time.time(), via, pid))

    def note_event(self, action: str, qa_id: int | None = None, **detail: Any) -> None:
        self.db.execute("INSERT INTO kb_event(at, action, qa_id, detail) VALUES (?,?,?,?)",
                        (time.time(), action, qa_id, json.dumps(detail, ensure_ascii=False, default=str)))

    def add_phrase(self, qa_id: int, text: str) -> bool:
        with self._lock:
            if not self.db.execute("SELECT 1 FROM qa WHERE id=?", (qa_id,)).fetchone():
                return False
            self.db.execute("INSERT INTO qa_phrase(qa_id, text) VALUES (?,?)", (qa_id, text))
            self._invalidate()
        return True

    def check_qa_conflict(
        self,
        question: str,
        answer: str,
        *,
        exclude_id: int | None = None,
    ) -> dict[str, Any]:
        """Deterministic pre-write check for exact duplicate answers or near-duplicate Q&As."""
        target_hash = hashlib.sha256(squeeze(answer).encode("utf-8")).hexdigest()
        rows = self.db.execute("SELECT id, answer FROM qa ORDER BY id").fetchall()
        for r in rows:
            rid = r["id"]
            if exclude_id is not None and rid == exclude_id:
                continue
            if hashlib.sha256(squeeze(r["answer"]).encode("utf-8")).hexdigest() == target_hash:
                return {
                    "kind": "duplicate_answer",
                    "qa_id": rid,
                    "question": (self.phrases(rid) or [""])[0],
                }

        for m in self.match_qa(question, limit=3):
            if exclude_id is not None and m.id == exclude_id:
                continue
            if m.score >= config.QA_STRONG:
                return {
                    "kind": "possible_missing_supersede",
                    "qa_id": m.id,
                    "question": (self.phrases(m.id) or [""])[0],
                    "score": round(m.score, 2),
                }

        new_toks = tokens(answer)
        if len(new_toks) >= 6:
            best: dict[str, Any] | None = None
            for r in rows:
                rid = r["id"]
                if exclude_id is not None and rid == exclude_id:
                    continue
                old_toks = tokens(r["answer"])
                if len(old_toks) < 6:
                    continue
                overlap = len(new_toks & old_toks) / min(len(new_toks), len(old_toks))
                if overlap >= 0.75 and (best is None or overlap > best["score"]):
                    best = {
                        "kind": "possible_missing_supersede",
                        "qa_id": rid,
                        "question": (self.phrases(rid) or [""])[0],
                        "score": round(overlap, 2),
                    }
            if best is not None:
                return best

        return {"kind": "safe"}

    def phrase_conflicts(self, qa_id: int, phrase: str, extra: list[str] | None = None) -> list[tuple[str, int]]:
        """What adding `phrase` to pair `qa_id` would take from other pairs: (question, the pair it goes to now)
        for every question whose best match would become `qa_id`. The questions tried are every phrasing of
        the other pairs, plus `extra` (real questions they answered). The phrasing is inserted inside a
        savepoint and rolled back, so the real matching is what decides, not a copy of it.

        After LPR (Zhang, Tian et al., ISSTA 2024): a model may suggest a change, but a check that knows what
        must stay true decides whether it is kept.
        """
        with self._lock:
            probes = [(r["text"], r["qa_id"]) for r in self.db.execute(
                "SELECT text, qa_id FROM qa_phrase WHERE qa_id!=? ORDER BY id", (qa_id,))]
            seen = {q for q, _ in probes}
            probes += [(q, -1) for q in (extra or []) if q not in seen and squeeze(q) != squeeze(phrase)]

            def top(q: str) -> int | None:
                m = self.match_qa(q, limit=1)
                return m[0].id if m else None
            before = {q: top(q) for q, _ in probes}
            self.db.execute("SAVEPOINT phrase_trial")
            try:
                self.db.execute("INSERT INTO qa_phrase(qa_id, text) VALUES (?,?)", (qa_id, phrase))
                self._invalidate()
                after = {q: top(q) for q, _ in probes}
            finally:
                self.db.execute("ROLLBACK TO phrase_trial")
                self.db.execute("RELEASE phrase_trial")
                self._invalidate()
        return [(q, before[q]) for q, _ in probes
                if after[q] == qa_id and before[q] not in (None, qa_id)]

    def answered_by_others(self, qa_id: int, days: float = 30, limit: int = 200) -> list[str]:
        """Questions students asked in the last `days` that a pair other than `qa_id` answered for sure."""
        rows = self.db.execute(
            "SELECT question, detail FROM log WHERE at>? AND route='qa' ORDER BY at DESC LIMIT ?",
            (time.time() - days * 86400, limit * 3)).fetchall()
        out = []
        for r in rows:
            m = re.match(r"qa#(\d+)", r["detail"] or "")
            if m and int(m.group(1)) != qa_id and "(weak)" not in (r["detail"] or "") and r["question"] not in out:
                out.append(r["question"])
        return out[:limit]

    def set_phrases(self, qa_id: int, phrases: list[str]) -> bool:
        """Replace all phrasings of a Q&A pair (used when fixing an auto-guessed first phrasing)."""
        clean = list(dict.fromkeys(p.strip() for p in phrases if p.strip()))
        if not clean:
            return False
        with self._lock:
            if not self.db.execute("SELECT 1 FROM qa WHERE id=?", (qa_id,)).fetchone():
                return False
            if self.phrases(qa_id) != clean:
                self._keep_version(qa_id, "phrases")
            self.db.execute("DELETE FROM qa_phrase WHERE qa_id=?", (qa_id,))
            self.db.executemany("INSERT INTO qa_phrase(qa_id, text) VALUES (?,?)", [(qa_id, p) for p in clean])
            self._invalidate()
        return True

    def delete_phrase(self, qa_id: int, text: str) -> bool:
        """Drop one phrasing. The first one stays, since import-qa uses it to recognise the pair."""
        with self._lock:
            ids = [r["id"] for r in self.db.execute(
                "SELECT id FROM qa_phrase WHERE qa_id=? ORDER BY id", (qa_id,))]
            hit = self.db.execute("SELECT id FROM qa_phrase WHERE qa_id=? AND text=?", (qa_id, text)).fetchone()
            if not hit or hit["id"] == ids[0]:
                return False
            self._keep_version(qa_id, "phrases")
            self.db.execute("DELETE FROM qa_phrase WHERE id=?", (hit["id"],))
            self._invalidate()
        return True

    def update_qa(self, qa_id: int, answer: str, url: str | None = None, *, action: str = "update") -> bool:
        with self._lock:
            row = self.get_qa(qa_id)
            if not row:
                return False
            if row["answer"] != answer or (url is not None and url != row["url"]):
                self._keep_version(qa_id, action)
            now = time.time()
            # A new answer after the 复查 date came is the check itself; a date still ahead stays.
            due = row["review_after"] is not None and row["review_after"] <= now
            cur = self.db.execute(
                "UPDATE qa SET answer=?, url=COALESCE(?, url), updated_at=?, "
                "review_after=CASE WHEN ? THEN NULL ELSE review_after END WHERE id=?",
                (answer, url, now, due, qa_id))
        return cur.rowcount > 0

    # -- 复查: answers that go stale on a date (the group filling up, this year's deadlines) ---------------
    def set_review(self, qa_id: int, at: float | None) -> bool:
        cur = self.db.execute("UPDATE qa SET review_after=? WHERE id=?", (at, qa_id))
        return cur.rowcount > 0

    def due_reviews(self, now: float | None = None) -> list[sqlite3.Row]:
        """Pairs whose 复查 date has come, with their first phrasing as question."""
        return self.db.execute(
            "SELECT qa.id, qa.answer, qa.review_after, "
            "(SELECT text FROM qa_phrase WHERE qa_id=qa.id ORDER BY id LIMIT 1) AS question "
            "FROM qa WHERE review_after IS NOT NULL AND review_after<=? ORDER BY review_after",
            (now if now is not None else time.time(),)).fetchall()

    def upcoming_reviews(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT qa.id, qa.review_after, "
            "(SELECT text FROM qa_phrase WHERE qa_id=qa.id ORDER BY id LIMIT 1) AS question "
            "FROM qa WHERE review_after IS NOT NULL ORDER BY review_after LIMIT ?", (limit,)).fetchall()

    def delete_qa(self, qa_id: int) -> bool:
        with self._lock:
            self._keep_version(qa_id, "delete")
            cur = self.db.execute("DELETE FROM qa WHERE id=?", (qa_id,))
            self._invalidate()
        return cur.rowcount > 0

    # -- old versions --------------------------------------------------------------------------
    def _keep_version(self, qa_id: int, action: str) -> int | None:
        """Copy the pair as it is now into qa_revision before it changes. Called with the lock held."""
        row = self.get_qa(qa_id)
        if not row:
            return None
        cur = self.db.execute(
            "INSERT INTO qa_revision(qa_id, action, answer, url, phrases, source, at) VALUES (?,?,?,?,?,?,?)",
            (qa_id, action, row["answer"], row["url"], json.dumps(self.phrases(qa_id), ensure_ascii=False),
             row["source"], time.time()))
        # Enough to step back through a busy week of edits; older ones are not worth the space.
        self.db.execute(
            "DELETE FROM qa_revision WHERE qa_id=? AND id NOT IN "
            "(SELECT id FROM qa_revision WHERE qa_id=? ORDER BY id DESC LIMIT ?)",
            (qa_id, qa_id, REVISIONS_KEPT))
        return cur.lastrowid

    def history(self, qa_id: int, limit: int = REVISIONS_KEPT) -> list[sqlite3.Row]:
        """Old versions of a pair, newest first."""
        return self.db.execute("SELECT * FROM qa_revision WHERE qa_id=? ORDER BY id DESC LIMIT ?",
                               (qa_id, limit)).fetchall()

    def get_revision(self, rev_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM qa_revision WHERE id=?", (rev_id,)).fetchone()

    def restore_revision(self, rev_id: int) -> tuple[int, int | None] | None:
        """Put an old version back: its answer, link and phrasings. A deleted pair comes back under its old
        number when that number is free. Returns (pair id, id of the version it replaced, None when the pair
        had been deleted), or None when there is no such version."""
        rev = self.get_revision(rev_id)
        if not rev:
            return None
        phrases = [p for p in json.loads(rev["phrases"]) if p.strip()] or ["(no phrasing)"]
        with self._lock:
            qa_id = rev["qa_id"]
            if self.get_qa(qa_id):
                replaced = self._keep_version(qa_id, "rollback")
                self.db.execute("UPDATE qa SET answer=?, url=?, updated_at=? WHERE id=?",
                                (rev["answer"], rev["url"], time.time(), qa_id))
                self.db.execute("DELETE FROM qa_phrase WHERE qa_id=?", (qa_id,))
                self.db.executemany("INSERT INTO qa_phrase(qa_id, text) VALUES (?,?)", [(qa_id, p) for p in phrases])
                self._invalidate()
                return qa_id, replaced
            qa_id = self.add_qa(phrases[0], rev["answer"], rev["url"], source=rev["source"] or "owner", qa_id=qa_id)
            for p in phrases[1:]:
                self.add_phrase(qa_id, p)
        return qa_id, None

    def latest_revision(self, qa_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM qa_revision WHERE qa_id=? ORDER BY id DESC LIMIT 1",
                               (qa_id,)).fetchone()

    def get_qa(self, qa_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM qa WHERE id=?", (qa_id,)).fetchone()

    def phrases(self, qa_id: int) -> list[str]:
        return [r["text"] for r in self.db.execute("SELECT text FROM qa_phrase WHERE qa_id=? ORDER BY id", (qa_id,))]

    def search_qa_full(self, text: str, limit: int = 5) -> list[int]:
        """Find existing Q&A ids related to `text` by searching BOTH phrasings and answers."""
        q = tokens(self.rewrite(text))
        if not q:
            return []
        scores: list[tuple[float, int]] = []
        for r in self.db.execute("SELECT id, answer FROM qa").fetchall():
            blob = " ".join(self.phrases(r["id"])) + " " + (r["answer"] or "")
            doc = tokens(self.rewrite(blob))
            common = q & doc
            if not common:
                continue
            # Prefer matches covering rare/long terms (e.g. 续签, i-kad, 宿舍).
            weight = sum(2.0 if len(t) >= 2 else 0.5 for t in common)
            denom = sum(2.0 if len(t) >= 2 else 0.5 for t in q) or 1.0
            if weight >= 2.0:
                scores.append((weight / denom, r["id"]))
        scores.sort(reverse=True)
        return [qa_id for _, qa_id in scores[:limit]]

    def hit(self, qa_id: int) -> None:
        self.db.execute("UPDATE qa SET hits=hits+1 WHERE id=?", (qa_id,))

    def count(self, table: str) -> int:
        assert table in {"qa", "qa_phrase", "article", "contact"}
        return self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    # -- articles -----------------------------------------------------------------------------
    def upsert_article(self, url: str, title: str, digest: str | None, content: str | None,
                       published_at: float | None) -> int:
        with self._lock:
            self.db.execute(
                "INSERT INTO article(url, title, digest, content, published_at, fetched_at) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(url) DO UPDATE SET title=excluded.title, digest=excluded.digest, "
                "content=excluded.content, published_at=COALESCE(excluded.published_at, published_at), "
                "fetched_at=excluded.fetched_at",
                (url, title, digest, content, published_at, time.time()))
            self._invalidate()
            return self.db.execute("SELECT id FROM article WHERE url=?", (url,)).fetchone()[0]

    def get_article(self, art_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM article WHERE id=?", (art_id,)).fetchone()

    def delete_article(self, art_id: int) -> bool:
        with self._lock:
            cur = self.db.execute("DELETE FROM article WHERE id=?", (art_id,))
            self._invalidate()
        return cur.rowcount > 0

    # -- pending ------------------------------------------------------------------------------
    def add_pending(self, user_id: str, question: str, noted: bool = True) -> int:
        """noted=False: the note to Waldo is sent later (due_pending), so lines that follow can join it."""
        now = time.time()
        cur = self.db.execute("INSERT INTO pending(user_id, question, created_at, updated_at, noted) VALUES (?,?,?,?,?)",
                              (user_id, question, now, now, 1 if noted else 0))
        return cur.lastrowid

    def recent_pending(self, user_id: str, within_s: float) -> sqlite3.Row | None:
        """This person's open question that a line was added to in the last within_s seconds."""
        return self.db.execute("SELECT * FROM pending WHERE status='open' AND user_id=? AND COALESCE(updated_at, created_at)>=?"
                               " ORDER BY id DESC LIMIT 1", (user_id, time.time() - within_s)).fetchone()

    def append_pending(self, pid: int, line: str) -> None:
        self.db.execute("UPDATE pending SET question=question || char(10) || ?, parts=parts+1, updated_at=? WHERE id=?",
                        (line, time.time(), pid))

    def due_pending(self, quiet_s: float, now: float | None = None) -> list[sqlite3.Row]:
        """Open questions with lines Waldo has not been sent, and nothing added for quiet_s seconds."""
        return self.db.execute("SELECT * FROM pending WHERE status='open' AND parts>noted AND COALESCE(updated_at, created_at)<=?"
                               " ORDER BY id", ((now or time.time()) - quiet_s,)).fetchall()

    def mark_noted(self, pid: int, parts: int) -> None:
        self.db.execute("UPDATE pending SET noted=? WHERE id=?", (parts, pid))

    def said_between(self, user_id: str, start: float, end: float) -> list[str]:
        """What a person asked between two times, oldest first (commands, thanks and goodbyes left out)."""
        return [r[0] for r in self.db.execute("SELECT question FROM log WHERE user_id=? AND at>=? AND at<=?"
                                              " AND route NOT IN ('command', 'chat', 'screened')"
                                              " ORDER BY at", (user_id, start, end))]

    def pending_since(self, user_id: str, since: float) -> int:
        """How many questions of this person were forwarded since a time, answered or not."""
        return self.db.execute("SELECT COUNT(*) FROM pending WHERE user_id=? AND created_at>=?",
                               (user_id, since)).fetchone()[0]

    def has_open_pending(self, user_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM pending WHERE status='open' AND user_id=? LIMIT 1",
                               (user_id,)).fetchone() is not None

    def open_pending(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM pending WHERE status='open' ORDER BY id LIMIT ?", (limit,)).fetchall()

    def get_pending(self, pid: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM pending WHERE id=?", (pid,)).fetchone()

    def forward_stats(self, days: float) -> dict[str, int]:
        """Questions sent to the owner in the last `days`, by what became of them: open, answered, ignored.
        What he ignores is mostly what should not have reached him (owner, 2026-11-16)."""
        rows = self.db.execute("SELECT status, COUNT(*) FROM pending WHERE created_at>? GROUP BY status",
                               (time.time() - days * 86400,)).fetchall()
        out = {"open": 0, "answered": 0, "ignored": 0}
        out.update({status: n for status, n in rows})
        return out

    def ignored_questions(self, days: float, limit: int = 5) -> list[str]:
        rows = self.db.execute("SELECT question FROM pending WHERE status='ignored' AND created_at>? "
                               "ORDER BY id DESC LIMIT ?", (time.time() - days * 86400, limit)).fetchall()
        return [r["question"].replace("\n", " / ") for r in rows]

    def close_pending(self, pid: int, status: str, qa_id: int | None = None) -> None:
        row = self.get_pending(pid)
        self.db.execute("UPDATE pending SET status=?, qa_id=? WHERE id=?", (status, qa_id, pid))
        if row is not None and row["status"] == "open":     # answering again only corrects the answer
            self._note_handoff(row, status, qa_id)

    def _note_handoff(self, row: sqlite3.Row, status: str, qa_id: int | None = None, by: str = "owner") -> None:
        """What became of a question that went to the owner and how long it waited. pending itself is purged
        after LOG_DAYS; this has neither the words nor the user id, so it can stay."""
        user = row["user_id"]
        channel = "group" if "|" in user else user.partition(":")[0] if ":" in user else "ilink"
        self.note_event("handoff_closed", qa_id, status=status, by=by, channel=channel, parts=row["parts"],
                        asked_at=round(row["created_at"]), waited_s=round(time.time() - row["created_at"]))

    def close_user_pending(self, user_id: str) -> int:
        """Mark every open pending question from this person as ignored (across groups for pcwx)."""
        key = person_key(user_id)
        if key.startswith("pc:"):
            wxid = key[3:]
            rows = self.db.execute(
                "SELECT * FROM pending WHERE status='open' AND (user_id=? OR user_id LIKE ?)",
                (key, f"pc:%|{wxid}"),
            ).fetchall()
            rows = [r for r in rows if person_key(r["user_id"]) == key]
        else:
            rows = self.db.execute("SELECT * FROM pending WHERE status='open' AND user_id=?", (key,)).fetchall()
        if rows:
            marks = ",".join("?" * len(rows))
            self.db.execute(f"UPDATE pending SET status='ignored' WHERE id IN ({marks})", [r["id"] for r in rows])
            for r in rows:
                self._note_handoff(r, "ignored", by="user_rule")
        return len(rows)

    # -- user rules (no_forward / muted) ----------------------------------------------------------
    def user_mode(self, user_id: str) -> str | None:
        row = self.db.execute("SELECT mode FROM user_rule WHERE person=?", (person_key(user_id),)).fetchone()
        return row["mode"] if row else None

    def set_user_rule(self, user_id: str, mode: str, sample: str = "") -> str:
        assert mode in {"no_forward", "muted"}
        key = person_key(user_id)
        sample = sample.strip()
        if not sample:
            existing = self.db.execute("SELECT sample FROM user_rule WHERE person=?", (key,)).fetchone()
            if existing and existing["sample"]:
                sample = existing["sample"]
        self.db.execute(
            "INSERT INTO user_rule(person, mode, sample, created_at) VALUES (?,?,?,?) "
            "ON CONFLICT(person) DO UPDATE SET mode=excluded.mode, sample=excluded.sample, created_at=excluded.created_at",
            (key, mode, sample, time.time()),
        )
        return key

    def remove_user_rule(self, user_id: str) -> bool:
        cur = self.db.execute("DELETE FROM user_rule WHERE person=?", (person_key(user_id),))
        return cur.rowcount > 0

    def list_user_rules(self) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT person, mode, sample, created_at FROM user_rule ORDER BY created_at, person"
        ).fetchall()

    # -- outbox -------------------------------------------------------------------------------------
    def queue_outbox(self, user_id: str, text: str) -> None:
        self.db.execute("INSERT INTO outbox(user_id, text, created_at) VALUES (?,?,?)", (user_id, text, time.time()))

    def take_outbox(self, user_id: str, max_age_s: float | None = None) -> list[tuple[float, str]]:
        """(queued at, text) of everything waiting for user_id, marked delivered. Rows older than
        max_age_s are left out and stay undelivered: after a month the asker has moved on, and a
        reply out of nowhere reads as spam (issue #5)."""
        since = time.time() - max_age_s if max_age_s else 0
        rows = self.db.execute("SELECT id, text, created_at FROM outbox WHERE user_id=? AND delivered_at IS NULL "
                               "AND created_at>=? ORDER BY id", (user_id, since)).fetchall()
        if rows:
            self.db.executemany("UPDATE outbox SET delivered_at=? WHERE id=?", [(time.time(), r["id"]) for r in rows])
        return [(r["created_at"], r["text"]) for r in rows]

    def web_replies(self, user_id: str, max_age_s: float) -> list[tuple[float, str]]:
        """Every reply for a web visitor from the last max_age_s, marked delivered. They are handed out again
        on the next call: the page that asked may be closed before the reader sees them."""
        since = time.time() - max_age_s
        rows = self.db.execute("SELECT created_at, text FROM outbox WHERE user_id=? AND created_at>=? ORDER BY id",
                               (user_id, since)).fetchall()
        self.db.execute("UPDATE outbox SET delivered_at=? WHERE user_id=? AND delivered_at IS NULL AND created_at>=?",
                        (time.time(), user_id, since))
        return [(r["created_at"], r["text"]) for r in rows]

    def expired_outbox(self, max_age_s: float) -> int:
        return self.db.execute("SELECT COUNT(*) FROM outbox WHERE delivered_at IS NULL AND created_at<?",
                               (time.time() - max_age_s,)).fetchone()[0]

    # -- contacts / kv / log --------------------------------------------------------------------
    def touch_contact(self, user_id: str, context_token: str | None) -> bool:
        """Record a message from user_id. Returns True the first time we see them."""
        now = time.time()
        row = self.db.execute("SELECT 1 FROM contact WHERE user_id=?", (user_id,)).fetchone()
        if row:
            self.db.execute("UPDATE contact SET context_token=COALESCE(?, context_token), last_seen=?, "
                            "messages=messages+1 WHERE user_id=?", (context_token, now, user_id))
            return False
        self.db.execute("INSERT INTO contact(user_id, context_token, first_seen, last_seen, messages) "
                        "VALUES (?,?,?,?,1)", (user_id, context_token, now, now))
        return True

    def context_token(self, user_id: str) -> str | None:
        row = self.db.execute("SELECT context_token FROM contact WHERE user_id=?", (user_id,)).fetchone()
        return row["context_token"] if row else None

    def kv_get(self, key: str, default: str = "") -> str:
        row = self.db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def kv_set(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, value))

    def log(self, user_id: str, question: str, route: str, detail: str = "") -> None:
        now = time.time()
        self.db.execute("INSERT INTO log(at, user_id, question, route, detail) VALUES (?,?,?,?,?)",
                        (now, user_id, question, route, detail))
        person = research_id(user_id)
        if person:
            self.db.execute("INSERT INTO research_log(at, person, question, route, detail) VALUES (?,?,?,?,?)",
                            (now, person, question, route, detail))

    def after_answer(self, user_id: str, question: str, within_s: float = 3600) -> str:
        """"after rag" when this person got an answer to the same question from that route just before, ""
        otherwise. Asking for a person then says that the answer did not help."""
        row = next((r for r in self.db.execute(
            "SELECT question, route FROM log WHERE user_id=? AND at>=? ORDER BY id DESC LIMIT 20",
            (user_id, time.time() - within_s)) if squeeze(r["question"]) == squeeze(question)), None)
        return f"after {row['route']}" if row and row["route"] in ANSWERED else ""

    # -- retention (issue #10) ---------------------------------------------------------------------------
    def purge(self, keep_days: float, delivered_days: float, now: float | None = None) -> dict[str, int]:
        """Delete what users said once it is no longer useful: the log after keep_days, replies
        delivered more than delivered_days ago (and undelivered ones after keep_days), and closed
        待答 questions after keep_days. Taught Q&A, open questions and contacts stay."""
        now = now or time.time()
        old, sent = now - keep_days * 86400, now - delivered_days * 86400
        return {
            "log": self.db.execute("DELETE FROM log WHERE at<?", (old,)).rowcount,
            "outbox": self.db.execute("DELETE FROM outbox WHERE (delivered_at IS NOT NULL AND delivered_at<?) "
                                      "OR created_at<?", (sent, old)).rowcount,
            "pending": self.db.execute("DELETE FROM pending WHERE status!='open' AND created_at<?", (old,)).rowcount,
            "research": self.db.execute("DELETE FROM research_log WHERE at<?",
                                        (now - config.RESEARCH_DAYS * 86400,)).rowcount,
        }

    def forget_user(self, user_id: str) -> int:
        """Everything stored about one person: their questions, replies waiting for them, their
        待答 questions and the contact row. Q&A taught from their question stay (they are the owner's)."""
        n = sum(self.db.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,)).rowcount
                for table in ("log", "outbox", "pending", "contact"))
        person = research_id(user_id)
        if person:
            n += self.db.execute("DELETE FROM research_log WHERE person=?", (person,)).rowcount
        return n

    # -- what went unanswered (issue #8) ----------------------------------------------------------------
    def misses(self, days: float, limit: int = 10) -> list[tuple[str, int]]:
        """(question, times asked) for questions nobody could answer in the last `days`, most asked first."""
        rows = self.db.execute(
            "SELECT question, COUNT(*) AS n FROM log WHERE at>? AND route='miss' "
            "GROUP BY question ORDER BY n DESC, MAX(at) DESC LIMIT ?", (time.time() - days * 86400, limit)).fetchall()
        return [(r["question"], r["n"]) for r in rows]

    def screened(self, days: float, kinds: tuple[str, ...], limit: int = 10) -> list[tuple[str, str, int]]:
        """(question, kind, times) for messages that were not forwarded in the last `days`, newest first."""
        marks = ",".join("?" * len(kinds))
        rows = self.db.execute(
            f"SELECT question, detail, COUNT(*) AS n FROM log WHERE at>? AND route='screened' AND detail IN ({marks}) "
            "GROUP BY question ORDER BY MAX(at) DESC LIMIT ?", (time.time() - days * 86400, *kinds, limit)).fetchall()
        return [(r["question"], r["detail"], r["n"]) for r in rows]

    def screened_count(self, days: float) -> int:
        return self.db.execute("SELECT COUNT(*) FROM log WHERE at>? AND route='screened'",
                               (time.time() - days * 86400,)).fetchone()[0]

    def unsure_hits(self, days: float, limit: int = 10) -> list[tuple[str, int, int, float]]:
        """(question, times, qa id, score) for questions answered with "你问的是不是…" in the last `days`."""
        rows = self.db.execute("SELECT question, detail FROM log WHERE at>? AND route='qa' AND detail LIKE '%(weak)'",
                               (time.time() - days * 86400,)).fetchall()
        seen: dict[str, list] = {}
        for r in rows:
            m = re.match(r"qa#(\d+) ([0-9.]+)", r["detail"] or "")
            if m:
                hit = seen.setdefault(r["question"], [0, int(m.group(1)), float(m.group(2))])
                hit[0] += 1
        return sorted(((q, n, i, s) for q, (n, i, s) in seen.items()), key=lambda x: -x[1])[:limit]

    # -- listing, backup and export -------------------------------------------------------------------
    def list_qa(self, offset: int = 0, limit: int = 20) -> list[sqlite3.Row]:
        """Q&A pairs in id order, with the first phrasing (the "main" question) of each."""
        return self.db.execute(
            "SELECT qa.id, qa.hits, (SELECT text FROM qa_phrase WHERE qa_id=qa.id ORDER BY id LIMIT 1) AS question "
            "FROM qa ORDER BY qa.id LIMIT ? OFFSET ?", (limit, offset)).fetchall()

    def backup(self, dest: Path) -> None:
        """A consistent copy while the bot keeps running (SQLite's online backup, not a file copy,
        which can catch the WAL halfway)."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tmp")
        out = sqlite3.connect(str(tmp))
        try:
            with self._lock:
                self.db.backup(out)
        finally:
            out.close()
        tmp.replace(dest)

    def export_qa(self) -> list[dict]:
        """What the owner taught, without anyone's questions or ids: safe to keep in git (issue #1, #10)."""
        from .qa_reviews import format_review_date

        out: list[dict] = []
        for r in self.db.execute("SELECT id, answer, url, hits, review_after FROM qa ORDER BY id").fetchall():
            item: dict = {"phrases": self.phrases(r["id"]), "answer": r["answer"], "url": r["url"], "hits": r["hits"]}
            if r["review_after"] is not None:
                item["review_after"] = format_review_date(r["review_after"])
            out.append(item)
        return out

    def import_qa(self, items: list[dict], replace: bool = False, *, force: bool = False,
                  kept: list[tuple[int, str]] | None = None) -> tuple[int, int, int]:
        """Add exported pairs. One whose first phrasing and answer are already here is not added again,
        but phrasings it is missing are added to it, so a file can grow new phrasings for pairs that are
        live. With replace, a pair here with the same first phrasing but another answer or link gets the file's
        answer and link (it keeps its number and hits) instead of a second copy. Importing the same file
        twice changes nothing. Returns (pairs added, phrasings added, answers replaced).

        The live bot is also taught by chat, so a file can be behind it. replace leaves alone a pair that
        changed on the bot since an import last found it the same as a file (edited_since_import) and adds
        (id, first phrasing) to `kept`, unless force. A replaced answer is kept in qa_revision either way."""
        from .qa_reviews import parse_review_date

        known, by_first, urls, reviews = {}, {}, {}, {}
        for r in self.db.execute("SELECT id, answer, url, review_after FROM qa ORDER BY id").fetchall():
            first = (self.phrases(r["id"])[:1] or [""])[0]
            urls[r["id"]] = r["url"]
            reviews[r["id"]] = r["review_after"]
            known.setdefault(first + "\0" + r["answer"], r["id"])
            by_first.setdefault(first, r["id"])
        added = new_phrases = replaced = 0
        for item in items:
            phrases = [p for p in item.get("phrases") or [] if p.strip()]
            if not phrases or not item.get("answer"):
                continue
            review_ts = parse_review_date(item.get("review_after"))
            key = phrases[0] + "\0" + item["answer"]
            live_id = known.get(key, by_first.get(phrases[0]))
            # The same answer with a moved link counts too, or the pair stays in qa-diff for good.
            if replace and live_id is not None and (
                    key not in known or (item.get("url") and item["url"] != urls.get(live_id))):
                if not force and self.edited_since_import(live_id):
                    if kept is not None:
                        kept.append((live_id, phrases[0]))
                    continue
                self.update_qa(live_id, item["answer"], item.get("url"), action="import")
                if review_ts is not None:
                    self.set_review(live_id, review_ts)
                    reviews[live_id] = review_ts
                known[key] = live_id
                replaced += 1
            if key in known:
                qa_id = known[key]
                self._mark_synced(qa_id)
                if review_ts is not None and reviews.get(qa_id) is None:
                    self.set_review(qa_id, review_ts)
                    reviews[qa_id] = review_ts
                have = set(self.phrases(qa_id))
                for p in phrases[1:]:
                    if p not in have and self.add_phrase(qa_id, p):
                        have.add(p)
                        new_phrases += 1
                continue
            qa_id = self.add_qa(phrases[0], item["answer"], item.get("url"))
            if review_ts is not None:
                self.set_review(qa_id, review_ts)
                reviews[qa_id] = review_ts
            for p in phrases[1:]:
                self.add_phrase(qa_id, p)
            known[key] = qa_id
            self._mark_synced(qa_id)
            added += 1
        return added, new_phrases, replaced

    def _mark_synced(self, qa_id: int) -> None:
        self.db.execute("UPDATE qa SET synced_at=updated_at WHERE id=?", (qa_id,))

    def edited_since_import(self, qa_id: int) -> bool:
        """The pair was taught or changed on the bot since import-qa last found it the same as a file. A pair
        no import has seen yet (taught by chat, or from before this was recorded) counts as changed."""
        row = self.get_qa(qa_id)
        if not row:
            return False
        return row["synced_at"] is None or row["updated_at"] > row["synced_at"]

    def diff_qa(self, items: list[dict]) -> dict[str, list[tuple[int, str]]]:
        """How the files in `items` differ from the live bot, read only. Keys: 'differs' (same first
        phrasing, another answer or link), 'live_newer' (of those, changed on the bot since the last
        import, which replace would keep), 'live_only' (taught by the owner on the bot, in no file)."""
        files = {}
        for item in items:
            phrases = [p for p in item.get("phrases") or [] if p.strip()]
            if phrases and item.get("answer"):
                files.setdefault(phrases[0], item)
        out: dict[str, list[tuple[int, str]]] = {"differs": [], "live_newer": [], "live_only": []}
        for r in self.db.execute("SELECT id, answer, url, source FROM qa ORDER BY id").fetchall():
            first = (self.phrases(r["id"])[:1] or [""])[0]
            item = files.get(first)
            if item is None:
                if r["source"] == "owner":
                    out["live_only"].append((r["id"], first))
                continue
            if item["answer"] != r["answer"] or (item.get("url") or None) != (r["url"] or None):
                out["differs"].append((r["id"], first))
                if self.edited_since_import(r["id"]):
                    out["live_newer"].append((r["id"], first))
        return out
