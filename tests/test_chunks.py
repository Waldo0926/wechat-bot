"""The chunk index (wxbot/chunks.py) and hybrid search (wxbot/retrieve.py), with a fake Monash Hub and a
fake embedder: no model is downloaded and nothing leaves the machine."""
import asyncio
import copy
import json
import sys

import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from wxbot import __main__ as cli, chunks, config, embed, rerank
from wxbot.chunks import MAX_CHARS, OVERLAP, build, guide_text, split_text
from wxbot.kb import KB
from wxbot.retrieve import Retriever

# Words that mean one thing to the fake model: a question and a passage that share a group are close,
# however they are written. That is what a real model adds over the word overlap.
CONCEPTS = [("签证", "visa", "续签", "emgs"), ("学费", "缴费", "fees", "交钱"), ("宿舍", "住宿", "accommodation"),
            ("延期", "extension", "特殊考虑")]


class FakeEmbedder:
    name = "fake-v1"

    def __init__(self):
        self.calls = 0

    def _vec(self, text):
        t = text.lower()
        v = np.array([1.0 if any(w in t for w in g) else 0.0 for g in CONCEPTS] + [0.1], dtype=np.float32)
        return v / np.linalg.norm(v)

    def passages(self, texts):
        self.calls += len(texts)
        return np.vstack([self._vec(t) for t in texts])

    def query(self, text):
        return self._vec(text)


GUIDES = {
    "student-visa-renewal": {"translation": {"locale": "zh", "machine": True, "reviewed": False, "stale": False},
                             "last_changed": "2026-10-01", "url": "https://www.monash.edu.my/visa-renewal",
                             "title": "学生签证续签",
                             "blocks": [{"type": "heading", "text": "学生签证续签"},
                                        {"type": "paragraph", "spans": [{"text": "签证到期前三个月在 EMGS 网站提交续签申请。"}]},
                                        {"type": "paragraph", "spans": [{"text": "Bring your passport to the office."}]},
                                        {"type": "list", "items": [[{"text": "护照"}], [{"text": "EMGS"}]]}]},
    "english-only": {"translation": None, "last_changed": "2026-10-01", "url": "https://www.monash.edu/x",
                     "title": "English only", "blocks": [{"type": "paragraph", "spans": [{"text": "x" * 200}]}]},
    "staff-only": {"translation": {"locale": "zh"}, "requires_sign_in": True, "last_changed": "2026-10-01",
                   "url": "https://www.monash.edu/y", "title": "需要登录", "blocks": []},
}
FAQ = [{"slug": "pay-fees", "question": "学费怎么交？", "answer": "在 WES 里用 Flywire 或银行转账缴费。",
        "official_url": "https://www.monash.edu.my/fees"},
       {"slug": "english", "question": "What is WAM?", "answer": "Weighted average mark.", "official_url": None}]


def fake_hub(guides, faq, details):
    async def listing(request):
        offset, limit = int(request.query.get("offset", 0)), int(request.query.get("limit", 50))
        rows = [{"slug": s, **{k: v for k, v in g.items() if k != "blocks"}} for s, g in guides.items()]
        return web.json_response({"total": len(rows), "results": rows[offset:offset + limit]})

    async def detail(request):
        slug = request.match_info["slug"]
        details.append(slug)
        g = guides[slug]
        return web.json_response({"slug": slug, **g})

    async def faq_list(request):
        return web.json_response({"total": len(faq), "results": faq})

    app = web.Application()
    app.router.add_get("/guides", listing)
    app.router.add_get("/guides/{slug}", detail)
    app.router.add_get("/faq", faq_list)
    return app


@pytest.fixture
def kb(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    qa = kb.add_qa("学费怎么交", "在 WES 的 Fees 页面缴费，截止日期见官网。", "https://www.monash.edu.my/fees")
    kb.add_phrase(qa, "交学费")
    kb.add_qa("宿舍怎么申请", "去 Sunway 或 Monash Residence 官网申请住宿。")
    body = "\n".join(f"第{i}段：新生报到要带护照、录取信和证件照片，先在 WES 完成选课再去报到。" * 3 for i in range(8))
    kb.upsert_article("https://mp.weixin.qq.com/s/arrive", "新生报到指南", "报到流程", body, None)
    return kb


def run_build(kb, monkeypatch, guides=GUIDES, faq=FAQ, embedder=None, **kw):
    details = []

    async def go():
        async with TestServer(fake_hub(guides, faq, details)) as server:
            monkeypatch.setattr(config, "HUB_API", f"http://127.0.0.1:{server.port}")
            import aiohttp
            async with aiohttp.ClientSession() as http:
                return await build(kb, http, embedder, **kw)
    return asyncio.run(go()), details


def test_split_text_packs_paragraphs_with_the_title_and_an_overlap():
    text = "\n".join("这是一段关于选课的说明，句子不长。" * 6 for _ in range(10))
    parts = split_text("选课指南", text)
    assert len(parts) > 1
    for p in parts:
        title, body = p.split("\n", 1)
        assert title == "选课指南" and len(body) <= MAX_CHARS + OVERLAP + 1
    for a, b in zip(parts, parts[1:]):
        assert b.split("\n", 1)[1].startswith(a.split("\n", 1)[1][-OVERLAP:])
    # A paragraph longer than a chunk is cut after a sentence, not in the middle of one.
    long = split_text("t", "很长的一句话。" * 200)
    assert all(p.endswith("。") for p in long[:-1])


def test_guide_text_leaves_out_english_the_hub_has_no_chinese_for():
    text = guide_text(GUIDES["student-visa-renewal"]["blocks"])
    assert "EMGS 网站提交续签申请" in text and "· 护照" in text and "· EMGS" in text
    assert "passport" not in text


def test_build_indexes_every_source_and_embeds_once(kb, monkeypatch):
    emb = FakeEmbedder()
    report, details = run_build(kb, monkeypatch, embedder=emb)
    total = report["total"]
    assert total["qa"] == 2 and total["article"] >= 2
    assert total["hub_guide"] == 1          # untranslated and sign-in pages are not cited
    assert total["hub_faq"] == 1            # the English-only answer is not either
    assert details == ["student-visa-renewal"]
    assert report["embedded"] == emb.calls == sum(total.values())
    qa_text = kb.db.execute("SELECT text FROM chunk WHERE source='qa' AND ref_id='1'").fetchone()[0]
    assert qa_text.startswith("问：学费怎么交 / 交学费\n答：")

    # Nothing changed: no page is fetched again and nothing is embedded again.
    report, details = run_build(kb, monkeypatch, embedder=emb)
    assert details == [] and report["embedded"] == 0
    assert report["qa"] == {"added": 0, "changed": 0, "removed": 0}

    # A changed answer is embedded again; a deleted article leaves the index.
    kb.update_qa(1, "在 WES 里缴费。")
    kb.delete_article(1)
    report, _ = run_build(kb, monkeypatch, embedder=emb)
    assert report["qa"]["changed"] == 1 and report["embedded"] == 1
    assert report["article"]["removed"] >= 2 and report["total"]["article"] == 0


def test_a_changed_hub_page_is_fetched_again_and_a_full_run_fetches_all(kb, monkeypatch):
    run_build(kb, monkeypatch)
    guides = {**GUIDES, "student-visa-renewal": {**GUIDES["student-visa-renewal"], "last_changed": "2026-10-20"}}
    _, details = run_build(kb, monkeypatch, guides=guides)
    assert details == ["student-visa-renewal"]
    _, details = run_build(kb, monkeypatch, guides=guides, full=True)
    assert details == ["student-visa-renewal"]


def test_every_hub_page_is_read_again_once_a_week(kb, monkeypatch):
    # The Hub translates a page after its English, so its listing can stay the same while its Chinese grows.
    monkeypatch.setattr(chunks, "_week", lambda: "2026-W43")
    run_build(kb, monkeypatch)
    _, details = run_build(kb, monkeypatch)
    assert details == []
    monkeypatch.setattr(chunks, "_week", lambda: "2026-W44")
    _, details = run_build(kb, monkeypatch)
    assert details == ["student-visa-renewal"]


def test_a_hub_page_translated_again_is_read_again(kb, monkeypatch):
    run_build(kb, monkeypatch)
    guides = copy.deepcopy(GUIDES)
    guides["student-visa-renewal"]["translation"]["updated"] = "2026-10-26T12:00:00+00:00"
    _, details = run_build(kb, monkeypatch, guides=guides)
    assert details == ["student-visa-renewal"]

def test_hub_down_keeps_the_hub_chunks(kb, monkeypatch):
    run_build(kb, monkeypatch)
    monkeypatch.setattr(config, "HUB_API", "http://127.0.0.1:9")

    async def go():
        import aiohttp
        async with aiohttp.ClientSession() as http:
            return await build(kb, http, None)
    report = asyncio.run(go())
    assert report["hub_guide"] == "hub unreachable, kept" and report["total"]["hub_guide"] == 1
    assert report["total"]["hub_faq"] == 1


def test_hybrid_search_finds_by_meaning_what_the_words_miss(kb, monkeypatch):
    run_build(kb, monkeypatch, embedder=FakeEmbedder())
    question = "visa 快过期了"
    lexical = Retriever(kb).search(question)
    assert not any(h.source == "hub_guide" for h in lexical)
    hits = Retriever(kb, FakeEmbedder()).search(question)
    assert hits[0].source == "hub_guide" and hits[0].url == "https://www.monash.edu.my/visa-renewal"
    assert hits[0].cos > 0.9 and hits[0].lex is None


def test_searching_with_another_vector_model_than_the_index_says_so_in_the_log(kb, monkeypatch, caplog):
    run_build(kb, monkeypatch, embedder=FakeEmbedder())

    class Other(FakeEmbedder):
        name = "fake-v2"

    with caplog.at_level("WARNING", logger="wxbot.retrieve"):
        Retriever(kb, FakeEmbedder()).search("学费怎么交")
        assert not caplog.records
        hits = Retriever(kb, Other()).search("visa 快过期了")
    assert "the rest were made with fake-v1" in caplog.text and "WXBOT_EMBED_MODEL" in caplog.text
    assert all(h.cos is None for h in hits)


def test_hybrid_search_ranks_what_both_lists_agree_on_first(kb, monkeypatch):
    run_build(kb, monkeypatch, embedder=FakeEmbedder())
    hits = Retriever(kb, FakeEmbedder()).search("学费怎么交")
    assert hits[0].lex is not None and hits[0].cos is not None
    assert {h.source for h in hits[:2]} == {"qa", "hub_faq"}


class FakeReranker:
    """Puts one given chunk first and keeps the order of the rest, so the order it gives is known."""
    name = "fake-reranker"

    def __init__(self, text):
        self.text = text
        self.seen = []

    def scores(self, question, passages):
        self.seen.append(len(passages))
        return np.array([1.0 if p == self.text else -k for k, p in enumerate(passages)], dtype=np.float32)


def test_a_reranker_reorders_what_the_search_found_and_adds_nothing(kb, monkeypatch):
    run_build(kb, monkeypatch, embedder=FakeEmbedder())
    plain = Retriever(kb, FakeEmbedder()).search("学费怎么交")
    last = plain[-1]
    fake = FakeReranker(last.text)
    hits = Retriever(kb, FakeEmbedder(), fake).search("学费怎么交")
    assert hits[0].id == last.id and hits[0].rerank == 1.0
    assert {h.id for h in hits} == {h.id for h in plain} and fake.seen == [len(plain)]
    monkeypatch.setattr(config, "RERANK_POOL", 1)
    assert [h.id for h in Retriever(kb, FakeEmbedder(), fake).search("学费怎么交")] == [h.id for h in plain]


class FakeReply:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *args):
        return json.dumps(self.data).encode()


def test_a_remote_reranker_gives_its_scores_in_the_order_the_passages_were_sent(monkeypatch):
    sent = []

    def answer(req, timeout):
        sent.append((json.loads(req.data), timeout))
        # The service sorts by score, not by the order it got the documents in.
        return FakeReply({"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.2}]})
    monkeypatch.setattr(rerank.urllib.request, "urlopen", answer)
    r = rerank.RemoteReranker("http://gpu:11436/v1/rerank", "BAAI/bge-reranker-v2-m3", 1.5)
    assert r.scores("签证怎么续", ["图书馆", "续签要交护照"]) == [0.2, 0.9]
    body, timeout = sent[0]
    assert body == {"query": "签证怎么续", "documents": ["图书馆", "续签要交护照"], "top_n": 2,
                    "model": "BAAI/bge-reranker-v2-m3"} and timeout == 1.5


def test_when_the_remote_reranker_fails_the_local_one_answers_and_the_remote_one_rests(monkeypatch):
    calls = []

    def broken(req, timeout):
        calls.append(1)
        raise OSError("500 out of memory")
    monkeypatch.setattr(rerank.urllib.request, "urlopen", broken)
    local = FakeReranker("续签要交护照")
    both = rerank.FirstThatAnswers([rerank.RemoteReranker("http://gpu/v1/rerank", "m", 1.0), local])
    first = both.scores("签证怎么续", ["图书馆", "续签要交护照"])
    assert list(first) == [-0.0, 1.0] and local.seen == [2]
    both.scores("签证怎么续", ["图书馆", "续签要交护照"])
    assert len(calls) == 1 and local.seen == [2, 2]       # not asked again within RETRY_AFTER


def test_a_remote_reply_missing_a_score_counts_as_a_failure(monkeypatch):
    monkeypatch.setattr(rerank.urllib.request, "urlopen",
                        lambda req, timeout: FakeReply({"results": [{"index": 0, "relevance_score": 0.5}]}))
    assert rerank.RemoteReranker("http://gpu/v1/rerank", "m", 1.0).scores("q", ["a", "b"]) is None


def test_with_no_reranker_answering_the_search_keeps_its_own_order(kb, monkeypatch):
    run_build(kb, monkeypatch, embedder=FakeEmbedder())
    plain = Retriever(kb, FakeEmbedder()).search("学费怎么交")

    class Silent:
        def scores(self, question, passages):
            return None
    hits = Retriever(kb, FakeEmbedder(), Silent()).search("学费怎么交")
    assert [h.id for h in hits] == [h.id for h in plain] and all(h.rerank is None for h in hits)


def test_load_puts_the_remote_reranker_in_front_of_the_local_one(monkeypatch):
    monkeypatch.setattr(config, "RERANK_URL", "http://gpu/v1/rerank")
    monkeypatch.setattr(rerank, "_local", lambda name: None)
    assert isinstance(rerank.load(), rerank.RemoteReranker)
    local = FakeReranker("x")
    monkeypatch.setattr(rerank, "_local", lambda name: local)
    both = rerank.load()
    assert isinstance(both, rerank.FirstThatAnswers) and both.rerankers[1] is local
    monkeypatch.setattr(config, "RERANK_URL", "")
    assert rerank.load() is local


def test_one_page_gets_at_most_two_places(kb, monkeypatch):
    run_build(kb, monkeypatch)
    hits = Retriever(kb).search("新生报到要带护照和录取信", limit=5)
    assert sum(h.url == "https://mp.weixin.qq.com/s/arrive" for h in hits) == 2


def test_remote_reranker_uses_wider_diversified_pool(kb, monkeypatch):
    run_build(kb, monkeypatch, embedder=FakeEmbedder())
    seen = []

    def fake_urlopen(req, timeout):
        body = json.loads(req.data)
        seen.append(len(body["documents"]))
        return FakeReply({"results": [{"index": i, "relevance_score": float(len(body["documents"]) - i)}
                                      for i in range(len(body["documents"]))]})
    monkeypatch.setattr(rerank.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(config, "RERANK_POOL", 2)
    monkeypatch.setattr(config, "RERANK_REMOTE_POOL", 10)
    r = rerank.RemoteReranker("http://gpu/v1/rerank", "m", 1.5)
    hits = Retriever(kb, FakeEmbedder(), r).search("新生报到要带护照和录取信", limit=5)
    assert seen and seen[0] > 2 and len(hits) <= 5


def test_split_guide_preserves_headings_table_headers_and_intro_lists():
    blocks = [
        {"type": "heading", "text": "课程考核材料"},
        {"type": "paragraph", "spans": [{"text": "这是一段关于补充学习的说明文字。" * 24}]},
        {"type": "paragraph", "spans": [{"text": "你必须为课程考核提交以下文件："}]},
        {"type": "list", "items": [
            [{"text": "合作院校课程的教学大纲。"}],
            [{"text": "学科协调员的批准邮件。"}],
            [{"text": "最新学位课程地图。"}],
        ]},
        {"type": "heading", "text": "学费一览"},
        {"type": "table", "columns": ["学位", "马来西亚学生", "国际学生"], "rows": [
            [f"第{i}个本科学位课程名称测试", f"RM{40000 + i * 1000}", f"RM{50000 + i * 1000}"] for i in range(1, 22)
        ]},
    ]
    parts = chunks.split_guide("补充学习指南", blocks)
    assert len(parts) >= 3
    # Colon intro and all 3 bullet items stay together in one chunk.
    list_chunk = [p for p in parts if "你必须为课程考核提交以下文件：" in p]
    assert len(list_chunk) == 1
    assert "教学大纲" in list_chunk[0] and "最新学位课程地图" in list_chunk[0]
    # Split table chunks every single one repeats the table header row.
    table_chunks = [p for p in parts if "第20个本科学位" in p or "第1个本科学位" in p]
    assert len(table_chunks) >= 2
    assert all("学位 | 马来西亚学生 | 国际学生" in c for c in table_chunks)


def test_retriever_default_bilingual_synonyms(kb):
    chunks.Chunks(kb).sync("hub_guide", [chunks.Doc(
        "hub_guide", "overload", 0, "https://www.monash.edu.my/overload",
        "Overload application", "Overload application\n学生可以通过 SORS 提交 overload 申请修读 5 门课。"
    )])
    hits = Retriever(kb).search("想超负荷修读5门课怎么申请", limit=3)
    assert hits and hits[0].ref_id == "overload"


def test_remote_reranker_filters_off_topic_and_tail_noise_chunks(kb, monkeypatch):
    run_build(kb, monkeypatch, embedder=FakeEmbedder())

    def all_low(req, timeout):
        n = len(json.loads(req.data)["documents"])
        return FakeReply({"results": [{"index": i, "relevance_score": 0.01} for i in range(n)]})
    monkeypatch.setattr(rerank.urllib.request, "urlopen", all_low)
    r = rerank.RemoteReranker("http://gpu/v1/rerank", "m", 1.5)
    assert Retriever(kb, FakeEmbedder(), r).search("新生报到要带护照和录取信", limit=5) == []

    def mixed(req, timeout):
        n = len(json.loads(req.data)["documents"])
        return FakeReply({"results": [{"index": i, "relevance_score": 0.9 if i == 0 else 0.001} for i in range(n)]})
    monkeypatch.setattr(rerank.urllib.request, "urlopen", mixed)
    hits = Retriever(kb, FakeEmbedder(), r).search("新生报到要带护照和录取信", limit=5)
    assert len(hits) == 1 and hits[0].rerank == 0.9


def test_search_sees_a_new_index_without_a_restart(kb, monkeypatch):
    r = Retriever(kb)
    assert r.search("宿舍怎么申请") == []
    run_build(kb, monkeypatch)
    assert r.search("宿舍怎么申请")[0].source == "qa"


def test_search_in_a_thread_does_not_share_the_rules_connection(kb, monkeypatch):
    # Brain.answer searches in a thread while the rules read the same database; through one sqlite3
    # connection that failed on the VPS with "bad parameter or other API misuse".
    import threading
    run_build(kb, monkeypatch)
    r = Retriever(kb)
    assert r._db is not kb.db
    errors = []

    def searching():
        try:
            for _ in range(30):
                kb.kv_set("synonyms", "")          # what the rules can do meanwhile: a new index to load
                r.search("宿舍怎么申请")
        except Exception as exc:                   # noqa: BLE001
            errors.append(exc)
    t = threading.Thread(target=searching)
    t.start()
    while t.is_alive():
        kb.match_qa("宿舍怎么申请")
    t.join()
    assert errors == []
    assert r.search("宿舍怎么申请")[0].source == "qa"


def test_cli_index_and_search(kb, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "kb.sqlite")
    monkeypatch.setattr(embed, "load", lambda name=None: None)
    monkeypatch.setattr(sys, "argv", ["wxbot", "search", "宿舍"])
    cli.main()
    assert "run `python -m wxbot index` first" in capsys.readouterr().out
    run_build(kb, monkeypatch)
    cli.main()
    out = capsys.readouterr().out
    assert out.startswith("1. [qa 2]") and "宿舍怎么申请" in out


def test_import_qa_updates_a_built_index(kb, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "kb.sqlite")
    monkeypatch.setattr(embed, "load", lambda name=None: None)
    f = tmp_path / "qa.json"
    f.write_text('[{"phrases": ["图书馆几点关门"], "answer": "晚上十点"}]', encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["wxbot", "import-qa", str(f)])
    cli.main()
    assert "index:" not in capsys.readouterr().out      # not built yet: left alone
    run_build(kb, monkeypatch)
    f.write_text('[{"phrases": ["自习室在哪"], "answer": "图书馆二楼"}]', encoding="utf-8")
    cli.main()
    assert "index: {'added': 1" in capsys.readouterr().out
    assert chunks.Chunks(kb).count("qa") == 4


def test_onnx_embedder_pools_cls_adds_the_bge_query_instruction_and_normalises(monkeypatch, tmp_path):
    """onnxruntime, tokenizers and huggingface_hub replaced by stand-ins: the wiring, not the model."""
    import types
    seen = {}

    class Enc:
        def __init__(self, text):
            self.ids, self.attention_mask, self.type_ids = [len(text), 1], [1, 1], [0, 0]

    class Tokenizer:
        @staticmethod
        def from_file(path):
            seen["tokenizer"] = path
            return Tokenizer()

        def enable_truncation(self, n):
            seen["max"] = n

        def enable_padding(self):
            pass

        def encode_batch(self, texts):
            seen.setdefault("texts", []).extend(texts)
            return [Enc(t) for t in texts]

    class Session:
        def __init__(self, path, opts, providers):
            seen["model"] = path

        def get_inputs(self):
            return [types.SimpleNamespace(name="input_ids"), types.SimpleNamespace(name="attention_mask")]

        def run(self, outputs, feed):
            seen["feed"] = sorted(feed)
            n = feed["input_ids"].shape[0]
            # (batch, tokens, dim): the first token is [CLS]
            return [np.tile(np.array([[[3.0, 4.0], [9.0, 9.0]]], dtype=np.float32), (n, 1, 1))]

    def snapshot_download(repo, cache_dir, allow_patterns):
        seen["repo"], seen["files"] = repo, allow_patterns
        return str(tmp_path)

    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace(
        SessionOptions=lambda: types.SimpleNamespace(), InferenceSession=Session))
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=snapshot_download))
    monkeypatch.setitem(sys.modules, "tokenizers", types.SimpleNamespace(Tokenizer=Tokenizer))
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(embed, "_cache", {})
    e = embed.load("BAAI/bge-small-zh-v1.5")
    assert seen["repo"] == "Qdrant/bge-small-zh-v1.5" and seen["files"] == ["model_optimized.onnx", "tokenizer.json"]
    assert np.allclose(e.query("签证"), [0.6, 0.8])
    assert seen["texts"][-1] == embed.BGE_ZH_QUERY + "签证"
    assert seen["feed"] == ["attention_mask", "input_ids"]      # only the inputs the model has
    assert e.passages(["a"] * 20).shape == (20, 2) and seen["max"] == 512
    assert embed.load("off") is None and embed.load("BAAI/bge-small-zh-v1.5") is e


def test_tools_docs_indexes_public_mdx_and_skips_private(kb, monkeypatch, tmp_path):
    docs_dir = tmp_path / "tools-docs"
    (docs_dir / "study-kit").mkdir(parents=True)
    (docs_dir / "_partials").mkdir(parents=True)
    (docs_dir / "private-tools.md").write_text("---\ntitle: Private\n---\nSecret internal tool.", encoding="utf-8")
    (docs_dir / "_partials" / "note.md").write_text("---\ntitle: Draft\n---\nHidden draft content.", encoding="utf-8")
    (docs_dir / "study-kit" / "install.mdx").write_text(
        "---\n"
        "title: 安装 Study Kit\n"
        "description: 一条命令装好 uv 和 monash 命令。\n"
        "---\n\n"
        "import { Tabs, TabItem } from '@astrojs/starlight/components';\n\n"
        "## 一条命令\n\n"
        "<Tabs>\n"
        '<TabItem label="macOS" icon="apple">\n'
        "```bash\n"
        "curl -LsSf https://docs.sxwen.com/study-kit/install.sh | sh\n"
        "```\n"
        "</TabItem>\n"
        "</Tabs>\n"
        "| 工具 | 入口 |\n"
        "| --- | --- |\n"
        "| **Ed Web** | [打开](https://monashed.secureview.tech/app/)<br />免安装 |\n"
        "<LinkCard title=\"下一步\" description=\"设置\" href=\"/zh-cn/study-kit/setup/\" />\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(config, "TOOLS_DOCS_DIR", docs_dir)
    monkeypatch.setattr(config, "TOOLS_DOCS_URL", "https://docs.sxwen.com/zh-cn")
    docs = chunks.tools_docs()
    assert len(docs) == 1
    d = docs[0]
    assert d.source == "tools_docs" and d.ref_id == "study-kit/install"
    assert d.url == "https://docs.sxwen.com/zh-cn/study-kit/install/"
    assert "import " not in d.text and "<Tabs>" not in d.text and "```" not in d.text
    assert "macOS：" in d.text
    assert "curl -LsSf https://docs.sxwen.com/study-kit/install.sh | sh" in d.text
    assert "Ed Web | 打开（https://monashed.secureview.tech/app/）；免安装" in d.text
    assert "Private" not in d.text

    report = asyncio.run(build(kb, None, FakeEmbedder(), sources=("tools_docs",)))
    assert report["tools_docs"]["added"] == 1
    r = Retriever(kb, FakeEmbedder())
    hits = r.search("怎么安装 Study Kit")
    assert hits and hits[0].source == "tools_docs" and hits[0].url == d.url


def test_rerank_prob_flag_and_expanded_synonyms(kb, monkeypatch):
    chunks.Chunks(kb).sync("hub_guide", [
        chunks.Doc("hub_guide", "lang", 0, "https://www.monash.edu.my/lang",
                   "语言班安排", "语言班安排\n语言班在开课前两周安排分班测试。"),
        chunks.Doc("hub_guide", "lang2", 0, "https://www.monash.edu.my/lang-fee",
                   "语言班费用", "语言班费用\n语言班按周缴纳学费。"),
        chunks.Doc("hub_guide", "prohib", 0, "https://www.monash.edu.my/prohib",
                   "课程互斥规定", "课程互斥规定\n存在互斥关系的课程不能同时修读或重复计分。"),
        chunks.Doc("hub_guide", "cover", 0, "https://www.monash.edu.my/cover",
                   "作业封面页", "作业封面页\n提交作业前需附上填写完整的封面页。"),
        chunks.Doc("hub_guide", "login", 0, "https://www.monash.edu.my/panopto",
                   "Panopto 登录", "Panopto 登录\n使用学生邮箱账号登录 Panopto 观看录播。"),
        chunks.Doc("hub_guide", "plan", 0, "https://www.monash.edu.my/plan",
                   "Course plan guide", "Course plan guide\nUse Course Map to plan units across semesters."),
    ])
    plain_r = Retriever(kb)
    assert plain_r.search("语言版什么时候测试")[0].ref_id == "lang"
    assert plain_r.search("prohibition 是什么意思")[0].ref_id == "prohib"
    assert plain_r.search("cover page 是什么")[0].ref_id == "cover"
    assert plain_r.search("怎么登陆 Panopto")[0].ref_id == "login"
    assert plain_r.search("在哪里做选课规划")[0].ref_id == "plan"

    # Local ndarray reranker marks rerank_prob=False even when scores fall in [0, 1].
    class LocalArrayReranker:
        def scores(self, question, passages):
            return np.array([0.8 if i == 0 else 0.1 for i in range(len(passages))], dtype=np.float32)

    local_hits = Retriever(kb, None, LocalArrayReranker()).search("语言班", limit=3)
    assert len(local_hits) >= 2 and all(h.rerank is not None and h.rerank_prob is False for h in local_hits)

    # Remote sigmoid list reranker marks rerank_prob=True.
    monkeypatch.setattr(rerank.urllib.request, "urlopen", lambda req, timeout: FakeReply({
        "results": [{"index": i, "relevance_score": 0.9 if i == 0 else 0.2}
                    for i in range(len(json.loads(req.data)["documents"]))]
    }))
    remote = rerank.RemoteReranker("http://gpu/v1/rerank", "m", 1.5)
    remote_hits = Retriever(kb, None, remote).search("语言班", limit=3)
    assert len(remote_hits) >= 2 and all(h.rerank is not None and h.rerank_prob is True for h in remote_hits)


def test_real_eval_bilingual_synonyms(kb):
    chunks.Chunks(kb).sync("hub_guide", [
        chunks.Doc("hub_guide", "dates", 0, "https://www.monash.edu.my/principal-dates",
                   "Principal Dates", "Principal Dates\n查看每学期假期与大学关闭日期。"),
        chunks.Doc("hub_guide", "letter", 0, "https://sors.monash.edu.my",
                   "International Student Letter", "International Student Letter\n在 SORS 申请学生信函。"),
        chunks.Doc("hub_guide", "mfa", 0, "https://www.monash.edu/esolutions/accounts-passwords/mfa-china",
                   "MFA China", "MFA\n在中国设置多因素认证的说明。"),
        chunks.Doc("hub_guide", "lost", 0, "https://www.monash.edu.my/security/home/lost-and-found",
                   "失物招领", "失物招领\n前往校园安保部认领遗失物品。"),
        chunks.Doc("hub_guide", "refund", 0, "https://www.monash.edu/students/admin/fees/refunds-remission-credit/apply-refund",
                   "退款", "退款\n多付费用可申请退款。"),
        chunks.Doc("hub_guide", "endorse", 0, "https://www.monash.edu.my/lets-begin/prepare-to-arrive/student-pass-endorsement",
                   "Student Pass Endorsement", "背书流程\n提交护照办理签证背书。"),
    ])
    plain_r = Retriever(kb)
    assert plain_r.search("圣诞假期什么时候")[0].ref_id == "dates"
    assert plain_r.search("怎么开学生证明")[0].ref_id == "letter"
    assert plain_r.search("ok ta 短信验证收不到")[0].ref_id == "mfa"
    assert plain_r.search("在教室丢了东西怎么办")[0].ref_id == "lost"
    assert plain_r.search("多交的费用怎么处理")[0].ref_id == "refund"
    assert plain_r.search("签注需要多久")[0].ref_id == "endorse"
