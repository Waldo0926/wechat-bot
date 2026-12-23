"""The chunk index behind the optional RAG mode: everything the bot can cite, cut into short passages.

Sources: each taught Q&A (all its phrasings + the answer), 马莫百科 articles cut by paragraph, Monash
Hub's Chinese guide pages and FAQ, and public Chinese docs from monash-tools-docs. Every chunk keeps the link
it came from, so an answer built on it can point there. `python -m wxbot index` builds it; after that,
mamo-sync and import-qa keep it current.

Updating is incremental: a chunk whose text did not change keeps its vector, so a rerun only embeds
what is new. The RAG answer (wxbot/rag.py) reads it when WXBOT_RAG=1; `python -m wxbot search` shows
what a question would find.
"""
from __future__ import annotations

import asyncio
import datetime
import hashlib
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp

from . import config, hub
from .embed import Embedder
from .kb import KB

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS chunk (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,          -- qa | article | hub_guide | hub_faq | tools_docs
    ref_id TEXT NOT NULL,          -- qa id, article id, guide/FAQ slug, or doc path
    part INTEGER NOT NULL,
    url TEXT,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    sha1 TEXT NOT NULL,
    stamp TEXT,                    -- hub_guide: the page's last_changed, so unchanged pages are not fetched
    vec BLOB,                      -- float32, unit length; NULL until embedded
    model TEXT,                    -- which model made vec
    updated_at REAL NOT NULL,
    UNIQUE(source, ref_id, part)
);
CREATE INDEX IF NOT EXISTS chunk_by_source ON chunk(source, ref_id);
"""

SOURCES = ("qa", "article", "hub_guide", "hub_faq", "tools_docs")

MAX_CHARS = 500     # a chunk closes before it would pass this
OVERLAP = 80        # the next chunk starts with the last characters of the one before
_SENTENCE_END = re.compile(r"[。！？；!?;]|\.(?=\s)")
_CJK = re.compile(r"[一-鿿]")


@dataclass
class Doc:
    source: str
    ref_id: str
    part: int
    url: str | None
    title: str
    text: str
    stamp: str | None = None


# -- cutting text ---------------------------------------------------------------------------------

def _cut(p: str) -> int:
    """Where to cut a paragraph longer than MAX_CHARS: after the last sentence end that fits."""
    ends = [m.end() for m in _SENTENCE_END.finditer(p, 0, MAX_CHARS)]
    return ends[-1] if ends and ends[-1] >= MAX_CHARS // 3 else MAX_CHARS


def split_text(title: str, text: str) -> list[str]:
    """Paragraphs packed into chunks of up to MAX_CHARS, each starting with the title (a paragraph alone
    often does not say what it is about) and overlapping the previous chunk by OVERLAP characters."""
    pieces = []
    for p in (line.strip() for line in text.split("\n")):
        while len(p) > MAX_CHARS:
            at = _cut(p)
            pieces.append(p[:at])
            p = p[at:].lstrip()
        if p:
            pieces.append(p)
    chunks, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + 1 + len(piece) > MAX_CHARS:
            chunks.append(cur)
            cur = cur[-OVERLAP:] + "\n" + piece
        else:
            cur = f"{cur}\n{piece}" if cur else piece
    if cur:
        chunks.append(cur)
    return [f"{title}\n{c}" for c in chunks]


def _docs(source: str, ref_id: str, url: str | None, title: str, text: str, stamp: str | None = None) -> list[Doc]:
    return [Doc(source, ref_id, i, url, title, t, stamp) for i, t in enumerate(split_text(title, text))]


# -- the sources ----------------------------------------------------------------------------------

def qa_docs(kb: KB) -> list[Doc]:
    out = []
    for r in kb.db.execute("SELECT id, answer, url FROM qa ORDER BY id").fetchall():
        phrases = kb.phrases(r["id"])
        if not phrases:
            continue
        # One chunk per pair even when long: the answer is one unit the owner wrote.
        text = "问：" + " / ".join(phrases) + "\n答：" + r["answer"]
        out.append(Doc("qa", str(r["id"]), 0, r["url"], phrases[0], text))
    return out


def article_docs(kb: KB) -> list[Doc]:
    out = []
    for r in kb.db.execute("SELECT id, url, title, digest, content FROM article ORDER BY id").fetchall():
        body = r["content"] or r["digest"] or ""
        out.extend(_docs("article", str(r["id"]), r["url"], r["title"], body))
    return out


def _spans(spans: list[dict[str, Any]]) -> str:
    return "".join(s.get("text") or "" for s in spans).strip()


def _keep_line(line: str) -> bool:
    return bool(line) and bool(_CJK.search(line) or len(line.split()) <= 3)


def guide_text(blocks: list[dict[str, Any]]) -> str:
    """A guide page's blocks as plain lines. Lines the Hub has no Chinese for are left out: the bot does
    not paste or translate English Handbook prose (AGENTS.md), so it must not cite it either. A line of
    up to three words (a name, a code, WES) stays."""
    lines = []
    for b in blocks:
        kind = b.get("type")
        if kind == "heading":
            lines.append(b.get("text") or "")
        elif kind == "paragraph":
            lines.append(_spans(b.get("spans") or []))
        elif kind == "list":
            lines.extend("· " + _spans(item) for item in b.get("items") or [])
        elif kind == "table":
            for row in [b.get("columns") or []] + (b.get("rows") or []):
                lines.append(" | ".join(str(c) for c in row if c))
    return "\n".join(line for line in (x.strip() for x in lines) if _keep_line(line))


def split_guide(title: str, blocks: list[dict[str, Any]]) -> list[str]:
    """Structure-aware chunking for Monash Hub guides: tracks section headings, keeps short colon-intro +
    bullet lists intact so rag._list_block() does not drop them as cut off, repeats table headers across
    split tables so rag._table_block() keeps every row, and uses whole-line overlap instead of slicing
    mid-sentence."""
    out: list[str] = []
    cur: list[str] = []
    cur_len = 0
    heading = ""
    soft_max = MAX_CHARS + 200

    def flush(next_prefix: list[str] | None = None, *, carry_overlap: bool = True) -> None:
        nonlocal cur, cur_len
        if cur:
            out.append("\n".join(cur))
        overlap = ""
        if carry_overlap and cur:
            last = cur[-1]
            if (len(last) <= 140 and " | " not in last and not last.startswith("· ")
                    and last != heading and not last.endswith((":", "："))):
                overlap = last
        cur = []
        if heading and heading != title:
            cur.append(heading)
        if overlap and (not next_prefix or overlap not in next_prefix) and overlap not in cur:
            cur.append(overlap)
        if next_prefix:
            for p in next_prefix:
                if p and p not in cur:
                    cur.append(p)
        cur_len = sum(len(x) + 1 for x in cur)

    def push_line(line: str, limit: int = MAX_CHARS, *, carry_overlap: bool = True) -> None:
        nonlocal cur_len
        if cur and cur_len + len(line) > limit:
            flush(carry_overlap=carry_overlap)
        cur.append(line)
        cur_len += len(line) + 1

    for b in blocks:
        kind = b.get("type")
        if kind == "heading":
            text = (b.get("text") or "").strip()
            if not _keep_line(text):
                continue
            heading = text
            if cur and cur_len > MAX_CHARS // 2:
                flush(carry_overlap=False)
            elif text not in cur:
                push_line(text, carry_overlap=False)
        elif kind == "paragraph":
            p = _spans(b.get("spans") or []).strip()
            if not _keep_line(p):
                continue
            while len(p) > MAX_CHARS:
                at = _cut(p)
                push_line(p[:at])
                p = p[at:].lstrip()
            if p:
                push_line(p)
        elif kind == "list":
            items = [f"· {t}" for t in (_spans(item).strip() for item in b.get("items") or []) if _keep_line(t)]
            if not items:
                continue
            intro = ""
            if cur and cur[-1].endswith((":", "：")):
                intro = cur.pop()
                cur_len = sum(len(x) + 1 for x in cur)
            block_lines = ([intro] if intro else []) + items
            block_len = sum(len(x) + 1 for x in block_lines)
            if block_len <= soft_max:
                if cur and cur_len + block_len > soft_max:
                    flush(carry_overlap=False)
                for ln in block_lines:
                    cur.append(ln)
                    cur_len += len(ln) + 1
            else:
                if intro:
                    if cur and cur_len + len(intro) + len(items[0]) + 2 > MAX_CHARS:
                        flush(carry_overlap=False)
                    cur.append(intro)
                    cur_len += len(intro) + 1
                for item in items:
                    if cur and cur_len + len(item) > MAX_CHARS:
                        flush([intro] if intro else None, carry_overlap=False)
                    cur.append(item)
                    cur_len += len(item) + 1
        elif kind == "table":
            cols = " | ".join(str(c).strip() for c in (b.get("columns") or []) if str(c).strip())
            header = cols if _keep_line(cols) else ""
            rows = []
            for r in b.get("rows") or []:
                line = " | ".join(str(c).strip() for c in r if str(c).strip())
                if _keep_line(line):
                    rows.append(line)
            if not header and not rows:
                continue
            if header and cur and cur_len + len(header) + (len(rows[0]) if rows else 0) + 2 > soft_max:
                flush(carry_overlap=False)
            if header:
                cur.append(header)
                cur_len += len(header) + 1
            for row in rows:
                if cur and cur_len + len(row) > soft_max:
                    flush([header] if header else None, carry_overlap=False)
                cur.append(row)
                cur_len += len(row) + 1

    if cur:
        out.append("\n".join(cur))
    return [f"{title}\n{c}" for c in out if c.strip()]


def _week() -> str:
    year, week, _ = datetime.datetime.now(datetime.timezone.utc).isocalendar()
    return f"{year}-W{week:02d}"


def _stamp(page: dict[str, Any]) -> str:
    """What says a page has to be read again. The Hub translates a page after its English, so its
    last_changed stays the same while more of its sentences get Chinese. The Malaysia printing page was
    indexed with 280 characters of a page that now has five times that, and a corrected translation
    (RM1.10 that had been 1.10 澳元) would not have reached the index either. So the stamp has when the
    page's translation last changed, and the week, for a Hub that does not say."""
    tr = page.get("translation") or {}
    return (f"{page.get('last_changed')}|{tr.get('stale')}|{tr.get('reviewed')}|{tr.get('machine')}|"
            f"{tr.get('updated')}|{_week()}")


async def hub_guide_docs(http: aiohttp.ClientSession, known: dict[str, str], full: bool = False
                         ) -> tuple[list[Doc], set[str]] | None:
    """(new or changed chunks, slugs whose chunks stay as they are), or None when the Hub did not answer.
    Only pages the Hub has in Chinese. `known` is slug -> stamp of what is indexed already."""
    pages, offset = [], 0
    while True:
        status, body = await hub._call(http, "GET", "/guides", 20.0,
                                       params={"limit": 500, "offset": offset, "locale": "zh"})
        results = (body or {}).get("results")
        if results is None:
            return None
        pages.extend(results)
        offset += len(results)
        if not results or offset >= (body.get("total") or 0):
            break
    keep, todo = set(), []
    for p in pages:
        if not p.get("slug") or not p.get("translation") or p.get("requires_sign_in"):
            continue
        if not full and known.get(p["slug"]) == _stamp(p):
            keep.add(p["slug"])
        else:
            todo.append(p)
    sem = asyncio.Semaphore(4)

    async def one(p: dict[str, Any]) -> list[Doc]:
        async with sem:
            status, page = await hub._call(http, "GET", f"/guides/{p['slug']}", 20.0, params={"locale": "zh"})
        if not page:
            if p["slug"] in known:
                keep.add(p["slug"])     # a passing failure: keep the old chunks rather than drop them
            return []
        blocks = page.get("blocks") or []
        text = guide_text(blocks)
        if len(text) < 40:
            return []
        title = page.get("title") or p["slug"]
        url = page.get("url") or p.get("url")
        stamp = _stamp(page)
        return [Doc("hub_guide", p["slug"], i, url, title, t, stamp) for i, t in enumerate(split_guide(title, blocks))]

    docs = [d for part in await asyncio.gather(*(one(p) for p in todo)) for d in part]
    return docs, keep


async def hub_faq_docs(http: aiohttp.ClientSession) -> list[Doc] | None:
    status, body = await hub._call(http, "GET", "/faq", 20.0, params={"limit": 200, "locale": "zh"})
    results = (body or {}).get("results")
    if results is None:
        return None
    out = []
    for f in results:
        q, a = (f.get("question") or "").strip(), (f.get("answer") or "").strip()
        if f.get("slug") and q and _CJK.search(a):
            out.extend(_docs("hub_faq", f["slug"], f.get("official_url"), q, "答：" + a))
    return out


_TOOLS_DOCS_SKIP = {"private-tools.md"}
_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_FM_TITLE = re.compile(r"^title:\s*(.+?)\s*$", re.MULTILINE)
_FM_DESC = re.compile(r"^description:\s*(.+?)\s*$", re.MULTILINE)
_LINK_CARD = re.compile(r"<LinkCard\b([^>]*)/?>")
_TAB_ITEM = re.compile(r'<TabItem\b[^>]*\blabel=["\']([^"\']+)["\'][^>]*>')
_MD_TABLE_SEP = re.compile(r"^\|?[\s:|-]+\|[\s:|-]*$")


def _unquote(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1].strip()
    return val


def _attr(attrs: str, name: str) -> str:
    m = re.search(rf'\b{name}=["\']([^"\']*)["\']', attrs)
    return m.group(1).strip() if m else ""


def clean_mdx(raw: str, fallback_title: str = "") -> tuple[str, str]:
    """Turn a Starlight Markdown/MDX doc into plain readable lines for chunking and verbatim quoting."""
    title = fallback_title
    desc = ""
    body = raw
    fm = _FRONTMATTER.match(raw)
    if fm:
        meta = fm.group(1)
        body = raw[fm.end():]
        if mt := _FM_TITLE.search(meta):
            title = _unquote(mt.group(1)) or title
        if md := _FM_DESC.search(meta):
            desc = _unquote(md.group(1))

    out: list[str] = []
    if desc:
        out.append(desc)
    in_fence = False
    for raw_line in body.splitlines():
        s = raw_line.strip()
        if s.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            if s:
                out.append(s)
            continue
        if not s or s.startswith("import ") or s.startswith("<Image"):
            continue
        if "<LinkCard" in s:
            def _card(m: re.Match) -> str:
                attrs = m.group(1)
                ct, cd, ch = _attr(attrs, "title"), _attr(attrs, "description"), _attr(attrs, "href")
                parts = [p for p in (ct, cd) if p]
                txt = "：".join(parts)
                return f"{txt}（{ch}）" if ch.startswith("https://") else txt

            s = _LINK_CARD.sub(_card, s).strip()
        s = _TAB_ITEM.sub(r"\1：", s)
        is_table = s.startswith("|") and "|" in s[1:]
        s = re.sub(r"<br\s*/?>", "；" if is_table else "\n", s, flags=re.I)
        s = re.sub(r"</?[A-Za-z][^>]*>", "", s)
        s = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", s)
        s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1（\2）", s)
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        for sub in s.splitlines():
            sub = sub.strip()
            if not sub:
                continue
            if _MD_TABLE_SEP.match(sub):
                continue
            if sub.startswith("|") and sub.endswith("|"):
                cells = [c.strip() for c in sub.strip("|").split("|")]
                sub = " | ".join(c for c in cells if c)
            else:
                sub = re.sub(r"^#{1,6}\s+", "", sub)
                sub = re.sub(r"^>\s*", "", sub)
            if sub and sub != title:
                out.append(sub)
    return title, "\n".join(out)


def tools_docs(docs_dir: Path | None = None, base_url: str | None = None) -> list[Doc]:
    """Public Chinese Markdown/MDX docs from monash-tools-docs (excludes private-tools.md)."""
    root = config.TOOLS_DOCS_DIR if docs_dir is None else docs_dir
    url_base = (config.TOOLS_DOCS_URL if base_url is None else base_url).rstrip("/")
    if not root.is_dir():
        return []
    out: list[Doc] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".md", ".mdx"):
            continue
        rel = path.relative_to(root).as_posix()
        if path.name in _TOOLS_DOCS_SKIP or any(part.startswith((".", "_")) for part in path.relative_to(root).parts):
            continue
        if "private" in rel.lower():
            continue
        no_ext = rel.rsplit(".", 1)[0]
        if no_ext == "index":
            ref_id = "index"
            url = f"{url_base}/"
        elif no_ext.endswith("/index"):
            ref_id = no_ext[: -len("/index")]
            url = f"{url_base}/{ref_id}/"
        else:
            ref_id = no_ext
            url = f"{url_base}/{ref_id}/"
        title, text = clean_mdx(path.read_text(encoding="utf-8"), fallback_title=path.stem)
        if len(text.strip()) < 20:
            continue
        out.extend(_docs("tools_docs", ref_id, url, title, text))
    return out


# -- the table ------------------------------------------------------------------------------------

def _sha1(doc: Doc) -> str:
    return hashlib.sha1(f"{doc.url}\0{doc.title}\0{doc.text}".encode()).hexdigest()


class Chunks:
    def __init__(self, kb: KB):
        self.kb = kb
        self.db = kb.db
        self.db.executescript(SCHEMA)

    def count(self, source: str | None = None) -> int:
        if source:
            return self.db.execute("SELECT COUNT(*) FROM chunk WHERE source=?", (source,)).fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM chunk").fetchone()[0]

    def stamps(self, source: str) -> dict[str, str]:
        return {r[0]: r[1] or "" for r in self.db.execute(
            "SELECT ref_id, MIN(stamp) FROM chunk WHERE source=? GROUP BY ref_id", (source,))}

    def sync(self, source: str, docs: list[Doc], keep_refs: set[str] = frozenset()) -> dict[str, int]:
        """Make the table hold exactly `docs` for this source, plus whatever it has for keep_refs.
        A chunk whose text changed loses its vector; one that did not keeps it."""
        now = time.time()
        have = {(r["ref_id"], r["part"]): (r["id"], r["sha1"]) for r in self.db.execute(
            "SELECT id, ref_id, part, sha1 FROM chunk WHERE source=?", (source,))}
        added = changed = 0
        want = set()
        with self.kb._lock:
            self.db.execute("BEGIN")
            for d in docs:
                key, sha = (d.ref_id, d.part), _sha1(d)
                want.add(key)
                old = have.get(key)
                if old and old[1] == sha:
                    if d.stamp is not None:
                        self.db.execute("UPDATE chunk SET stamp=? WHERE id=?", (d.stamp, old[0]))
                    continue
                if old:
                    self.db.execute("UPDATE chunk SET url=?, title=?, text=?, sha1=?, stamp=?, vec=NULL, model=NULL, "
                                    "updated_at=? WHERE id=?", (d.url, d.title, d.text, sha, d.stamp, now, old[0]))
                    changed += 1
                else:
                    self.db.execute("INSERT INTO chunk(source, ref_id, part, url, title, text, sha1, stamp, updated_at) "
                                    "VALUES (?,?,?,?,?,?,?,?,?)",
                                    (source, d.ref_id, d.part, d.url, d.title, d.text, sha, d.stamp, now))
                    added += 1
            gone = [cid for (ref, part), (cid, _) in have.items() if (ref, part) not in want and ref not in keep_refs]
            self.db.executemany("DELETE FROM chunk WHERE id=?", [(c,) for c in gone])
            self.db.execute("COMMIT")
        return {"added": added, "changed": changed, "removed": len(gone)}

    def embed_missing(self, embedder: Embedder, batch: int = 64) -> int:
        """Vectors for every chunk that has none, or one from another model. Returns how many."""
        done = 0
        while True:
            rows = self.db.execute("SELECT id, title, text FROM chunk WHERE vec IS NULL OR model IS NOT ? "
                                   "ORDER BY id LIMIT ?", (embedder.name, batch)).fetchall()
            if not rows:
                return done
            vecs = embedder.passages([r["text"] for r in rows])
            with self.kb._lock:
                self.db.executemany("UPDATE chunk SET vec=?, model=? WHERE id=?",
                                    [(v.astype("float32").tobytes(), embedder.name, r["id"]) for r, v in zip(rows, vecs)])
            done += len(rows)


async def build(kb: KB, http: aiohttp.ClientSession | None, embedder: Embedder | None, *,
                sources: tuple[str, ...] = SOURCES, full: bool = False) -> dict[str, Any]:
    """Bring the index up to date. A source that could not be read (the Hub is down) keeps what it had."""
    store = Chunks(kb)
    report: dict[str, Any] = {}
    if "qa" in sources:
        report["qa"] = store.sync("qa", qa_docs(kb))
    if "article" in sources:
        report["article"] = store.sync("article", article_docs(kb))
    if http is not None and "hub_guide" in sources:
        got = await hub_guide_docs(http, store.stamps("hub_guide"), full)
        report["hub_guide"] = store.sync("hub_guide", *got) if got else "hub unreachable, kept"
    if http is not None and "hub_faq" in sources:
        faq = await hub_faq_docs(http)
        report["hub_faq"] = store.sync("hub_faq", faq) if faq is not None else "hub unreachable, kept"
    if "tools_docs" in sources:
        if config.TOOLS_DOCS_DIR.is_dir():
            report["tools_docs"] = store.sync("tools_docs", tools_docs())
        else:
            report["tools_docs"] = "tools-docs dir missing, kept"
    if embedder is not None:
        # Embedding a few thousand chunks takes minutes on a small CPU; keep the event loop free.
        report["embedded"] = await asyncio.get_running_loop().run_in_executor(None, store.embed_missing, embedder)
    report["total"] = {s: store.count(s) for s in SOURCES}
    return report


def index_model(kb: KB) -> str | None:
    """The model that made most of the vectors, None when there are none."""
    row = Chunks(kb).db.execute("SELECT model FROM chunk WHERE vec IS NOT NULL GROUP BY model "
                                "ORDER BY COUNT(*) DESC LIMIT 1").fetchone()
    return row["model"] if row else None


def built(kb: KB) -> bool:
    """Whether someone has run `index` here; until then the other commands leave the index alone."""
    return Chunks(kb).count() > 0


def sync_qa_row(kb: KB, qa_id: int, embedder: Embedder | None = None) -> bool:
    """Incrementally sync one Q&A pair into the chunk index (no-op if the chunk index has not been built)."""
    if not built(kb):
        return False
    row = kb.get_qa(qa_id)
    phrases = kb.phrases(qa_id) if row else []
    now = time.time()
    with kb._lock:
        if not row or not phrases:
            kb.db.execute("DELETE FROM chunk WHERE source='qa' AND ref_id=?", (str(qa_id),))
            return True
        text = "问：" + " / ".join(phrases) + "\n答：" + row["answer"]
        doc = Doc("qa", str(qa_id), 0, row["url"], phrases[0], text)
        sha = _sha1(doc)
        old = kb.db.execute(
            "SELECT id, sha1 FROM chunk WHERE source='qa' AND ref_id=? AND part=0", (str(qa_id),)
        ).fetchone()
        if old and old["sha1"] == sha:
            return False
        if old:
            kb.db.execute(
                "UPDATE chunk SET url=?, title=?, text=?, sha1=?, vec=NULL, model=NULL, updated_at=? WHERE id=?",
                (doc.url, doc.title, doc.text, sha, now, old["id"]),
            )
            cid = old["id"]
        else:
            cur = kb.db.execute(
                "INSERT INTO chunk(source, ref_id, part, url, title, text, sha1, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                ("qa", str(qa_id), 0, doc.url, doc.title, doc.text, sha, now),
            )
            cid = cur.lastrowid
    if embedder is not None:
        vec = embedder.passages([text])[0].astype("float32").tobytes()
        with kb._lock:
            kb.db.execute("UPDATE chunk SET vec=?, model=? WHERE id=?", (vec, embedder.name, cid))
    return True
