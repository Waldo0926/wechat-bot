"""Hybrid search over the chunk index: the Q&A matcher's words, plus local sentence vectors.

The two rankings are merged with reciprocal rank fusion (RRF): a chunk scores 1 / (k + rank) in each
list it appears in. Ranks, not raw scores, so an IDF overlap and a cosine never have to be put on one
scale. Either list alone still works: without onnxruntime the vector list is simply empty.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
from dataclasses import dataclass

from . import config
from .chunks import SCHEMA
from .embed import Embedder
from .kb import KB, _Index, synonym_rewriter, tokens

log = logging.getLogger(__name__)

RRF_K = 60
CANDIDATES = int(os.environ.get("WXBOT_RAG_CANDIDATES", "80"))     # from each list, before fusing
PER_URL = 2         # one long page must not fill all places
POOL_PER_URL = 2    # diversify before slicing the reranker pool so one long page does not crowd out others
# Below these a chunk is not a candidate at all, so a question about nothing in the index gets nothing
# back (and the RAG mode then does not call the model). Tuned with `python -m wxbot eval`.
LEX_MIN = float(os.environ.get("WXBOT_RAG_LEX_MIN", "0.3"))
VEC_MIN = float(os.environ.get("WXBOT_RAG_VEC_MIN", "0.45"))

# Default bilingual Monash synonyms for lexical retrieval (merged with owner-defined kv.synonyms).
DEFAULT_SYNONYMS: tuple[list[str], ...] = (
    ["超负荷", "overload"],
    ["减课", "不足负荷", "underload"],
    ["休学", "intermission"],
    ["补考", "supplementary"],
    ["延期", "特批", "extension", "special consideration"],
    ["普拉托", "prato"],
    ["学业进度委员会", "apc"],
    ["成绩单", "transcript"],
    ["学籍统计日", "census date"],
    ["选课注册", "选课", "enrol", "enrolment"],
    ["重新注册", "续注册", "re-enrol", "reenrol"],
    ["荣誉学位", "honours"],
    # Not OSHC: that is Australia's student cover, and a Malaysia question about 医保 must not pull it in.
    ["医疗保险", "医保", "medical insurance"],
    ["旅行补助", "旅行补助金", "travel grant"],
    ["语言班", "语言版"],
    ["互斥", "互斥课", "prohibition"],
    ["封面页", "cover page", "cover sheet"],
    ["登录", "登陆"],
    ["选课规划", "选课计划", "排课规划", "course plan", "plan units"],
)
# Note: 11 broad synonym buckets tried in PR #161 diluted IDF overlap on real questions
# (real-gemma4-26b-v2: Retrieval@5 dropped 54% -> 46%, +2/-7), so they were reverted.


@dataclass
class Hit:
    id: int
    source: str
    ref_id: str
    url: str | None
    title: str
    text: str
    score: float                # RRF
    lex: float | None = None    # IDF coverage of the question, when in the lexical list
    cos: float | None = None    # cosine, when in the vector list
    rerank: float | None = None # the cross-encoder's score, when reranking is on
    rerank_prob: bool = True    # True for calibrated [0, 1] probabilities, False for raw logits
    next_text: str | None = None # the next chunk (part + 1) of the same document, when known; "" at the end


class Hits(list[Hit]):
    """What search() found, with the reranker's best score. The score is kept apart from the passages because
    a search under RERANK_MIN returns none, and that is when it says the most."""
    top: float | None = None    # None: nothing was reranked
    top_prob: bool = True       # False for a local model's raw logits, which are on another scale


class Retriever:
    def __init__(self, kb: KB, embedder: Embedder | None = None, reranker=None):
        self.kb = kb
        self.reranker = reranker
        kb.db.executescript(SCHEMA)
        # A connection of its own: Brain.answer runs search() in a thread while the rules read through kb.db,
        # and one sqlite3 connection used from two threads at once fails ("bad parameter or other API misuse").
        path = kb.db.execute("PRAGMA database_list").fetchone()[2]
        self._db = sqlite3.connect(path, check_same_thread=False) if path else kb.db
        self._db.row_factory = sqlite3.Row
        self.embedder = embedder
        self._lock = threading.Lock()
        self._sig: tuple | None = None
        self._rows: dict[int, dict] = {}
        self._lex: _Index | None = None
        self._ids: list[int] = []
        self._mat = None
        self._toks: dict[int, tuple[str, set[str]]] = {}
        self._next: dict[tuple[str, str, int], str] = {}

    def _signature(self) -> tuple:
        n, last = self._db.execute("SELECT COUNT(*), MAX(updated_at) FROM chunk").fetchone()
        model = self.embedder.name if self.embedder is not None else ""
        embedded = self._db.execute("SELECT COUNT(*) FROM chunk WHERE vec IS NOT NULL AND model=?",
                                   (model,)).fetchone()[0]
        return n, last, embedded, self._synonyms()

    def _synonyms(self) -> str:
        row = self._db.execute("SELECT value FROM kv WHERE key='synonyms'").fetchone()
        return row["value"] if row else ""

    def _load(self) -> None:
        """Read the table again when it changed (another process ran `index`)."""
        sig = self._signature()
        if sig == self._sig:
            return
        rows = self._db.execute("SELECT id, source, ref_id, part, url, title, text, sha1, vec, model FROM chunk").fetchall()
        self._next = {(r["source"], r["ref_id"], r["part"]): r["text"] for r in rows}
        groups = list(DEFAULT_SYNONYMS) + [g.split("=") for g in sig[3].split("\n") if "=" in g]
        rewrite = synonym_rewriter(groups) or (lambda text: text)
        if sig[3] != (self._sig or (None,) * 4)[3]:
            self._toks = {}
        # jieba takes seconds over a few thousand chunks; after a sync only the changed ones are cut again.
        toks = {}
        for r in rows:
            old = self._toks.get(r["id"])
            toks[r["id"]] = old if old and old[0] == r["sha1"] else (r["sha1"], tokens(rewrite(f"{r['title']} {r['text']}")))
        self._toks = toks
        self._rows = {r["id"]: dict(r) for r in rows}
        self._lex = _Index([(r["id"], r["title"], toks[r["id"]][1]) for r in rows], rewrite)
        self._ids, self._mat = [], None
        if self.embedder is not None:
            import numpy as np
            with_vec = [r for r in rows if r["vec"] is not None and r["model"] == self.embedder.name]
            if with_vec:
                self._ids = [r["id"] for r in with_vec]
                self._mat = np.vstack([np.frombuffer(r["vec"], dtype=np.float32) for r in with_vec])
            # Vectors of another model cannot be compared with this one's, so those passages are found by words
            # only. An eval run without .env once searched the bge-m3 index with the default bge-small and found
            # the right page for 67% of the questions instead of 79%, with nothing in the log.
            others = sorted({r["model"] for r in rows if r["vec"] is not None and r["model"] != self.embedder.name})
            if others and len(with_vec) < len(rows) / 2:
                log.warning("search: only %d of %d passages have %s vectors, the rest were made with %s, so they "
                            "are found by words only; set WXBOT_EMBED_MODEL to match (operations §10)",
                            len(with_vec), len(rows), self.embedder.name, ", ".join(others))
        self._sig = sig

    def search(self, question: str, limit: int = 5, per_url: int = PER_URL,
               sources: tuple[str, ...] | None = None) -> Hits:
        out = Hits()
        with self._lock:
            self._load()
            lex_list: list[tuple[int, float]] = []
            if self._lex is not None:
                found = self._lex.search(self._lex.query(question), symmetric=False, limit=CANDIDATES * 3)
                lex_list = [(i, s) for i, s, _ in found if s >= LEX_MIN]
            vec_list: list[tuple[int, float]] = []
            if self._mat is not None and self.embedder is not None:
                import numpy as np
                try:
                    qvec = self.embedder.query(question)
                    sims = self._mat @ qvec
                    order = np.argsort(-sims)[:CANDIDATES * 3]
                    vec_list = [(self._ids[j], float(sims[j])) for j in order if sims[j] >= VEC_MIN]
                except Exception as exc:
                    log.warning("search: embedder failed, falling back to lexical: %s", exc)
            rows = self._rows
        if sources:
            lex_list = [x for x in lex_list if rows[x[0]]["source"] in sources]
            vec_list = [x for x in vec_list if rows[x[0]]["source"] in sources]
        fused: dict[int, Hit] = {}
        for rank, (cid, s) in enumerate(lex_list[:CANDIDATES], 1):
            fused[cid] = self._hit(rows[cid])
            fused[cid].score += 1 / (RRF_K + rank)
            fused[cid].lex = s
        for rank, (cid, s) in enumerate(vec_list[:CANDIDATES], 1):
            h = fused.setdefault(cid, self._hit(rows[cid]))
            h.score += 1 / (RRF_K + rank)
            h.cos = s
        ranked = sorted(fused.values(), key=lambda h: -h.score)
        if self.reranker is not None and len(ranked) > 1:
            # The cross-encoder reads question and chunk together (wxbot/rerank.py). It only reorders: a chunk
            # the search did not find is not added. Diversify by URL before slicing so a single long page does
            # not consume all rerank slots.
            from . import rerank as _rr
            uses_remote = isinstance(self.reranker, _rr.RemoteReranker) or (
                isinstance(self.reranker, _rr.FirstThatAnswers)
                and any(isinstance(r, _rr.RemoteReranker) for r in self.reranker.rerankers)
            )
            pool_n = max(config.RERANK_POOL, config.RERANK_REMOTE_POOL) if uses_remote else config.RERANK_POOL
            pool, rest, pcnt = [], [], {}
            for h in ranked:
                key = h.url or f"{h.source}#{h.ref_id}"
                if len(pool) < pool_n and pcnt.get(key, 0) < POOL_PER_URL:
                    pcnt[key] = pcnt.get(key, 0) + 1
                    pool.append(h)
                else:
                    rest.append(h)
            if len(pool) < pool_n and rest:
                need = pool_n - len(pool)
                pool.extend(rest[:need])
                rest = rest[need:]
            try:
                scores = self.reranker.scores(question, [h.text for h in pool])
            except Exception as exc:
                log.warning("search: reranker failed, keeping fused order: %s", exc)
                scores = None
            if scores is not None:        # None: a remote reranker that failed, with no local one behind it
                # Remote cross-encoders (e.g. bge-reranker-v2-m3 on :11436) return calibrated [0, 1] sigmoid
                # probabilities; raw-logit local models can return values outside [0, 1].
                is_prob = uses_remote and isinstance(scores, list) and all(0.0 <= float(s) <= 1.0 for s in scores)
                for h, s in zip(pool, scores):
                    h.rerank = float(s)
                    h.rerank_prob = is_prob
                ranked = sorted(pool, key=lambda h: -h.rerank) + rest
                out.top, out.top_prob = max(map(float, scores), default=None), is_prob
                if is_prob:
                    top_score = ranked[0].rerank if ranked and ranked[0].rerank is not None else 0.0
                    if config.RERANK_MIN > 0 and top_score < config.RERANK_MIN:
                        return out
                    if config.RERANK_CHUNK_MIN > 0:
                        ranked = [h for h in ranked if h.rerank is not None and h.rerank >= config.RERANK_CHUNK_MIN]
        per: dict[str, int] = {}
        for h in ranked:
            key = h.url or f"{h.source}#{h.ref_id}"
            if per.get(key, 0) >= per_url:
                continue
            per[key] = per.get(key, 0) + 1
            out.append(h)
            if len(out) == limit:
                break
        return out

    def _hit(self, r: dict) -> Hit:
        return Hit(r["id"], r["source"], r["ref_id"], r["url"], r["title"], r["text"], 0.0,
                   next_text=self._next.get((r["source"], r["ref_id"], r["part"] + 1), ""))
