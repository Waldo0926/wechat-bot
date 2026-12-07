"""Second look at the chunks the hybrid search found: a cross-encoder reads the question and each chunk
together and scores how well the chunk answers it. Optional, off unless WXBOT_RERANK_MODEL is set.

Why: on the 1081 answerable eval questions (2026-12) the right page was in the first 5 chunks for 70% of
them but in the first 20 for 83%. The model is only shown 5, so for one question in eight the answer was
found and then thrown away. The hybrid search ranks by words and by one vector per chunk made without
the question; a cross-encoder sees both at once, which is what it is better at.

Same set up as embed.py: an ONNX export run with onnxruntime on the CPU, downloaded once into data/models.

A bigger reranker can also run on another machine (WXBOT_RERANK_URL, any service that takes {query, documents}
and gives back one score per document). That machine can be rebooted, busy or out of GPU memory, so a call
that fails or is slower than WXBOT_RERANK_TIMEOUT falls back to the local model when one is set, else the
search keeps its own order, and the remote one is left alone for RETRY_AFTER seconds so every question
does not wait for the same timeout again.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.request
from typing import Any

from . import config

log = logging.getLogger(__name__)

BATCH = 8
RETRY_AFTER = 60.0        # seconds a failed remote reranker is skipped
ALERT_AFTER = 3           # consecutive failures (each after RETRY_AFTER) before logging WARNING to alerts
MAX_CHARS = 2000          # of one passage sent to the remote reranker; it cuts to its own limit anyway
_cache: dict[str, "OnnxReranker | None"] = {}


class RemoteReranker:
    """A reranker behind HTTP, e.g. bge-reranker-v2-m3 on a GPU box. scores() gives None when it fails."""

    def __init__(self, url: str, model: str, timeout: float):
        self.url = url
        self.model = model
        self.timeout = timeout
        self.name = f"{model}@{url}"
        self._skip_until = 0.0
        self._failures = 0
        self._lock = threading.Lock()

    def scores(self, question: str, passages: list[str]) -> list[float] | None:
        if time.monotonic() < self._skip_until:
            return None
        body = {"query": question, "documents": [p[:MAX_CHARS] for p in passages], "top_n": len(passages),
                "model": self.model}
        req = urllib.request.Request(self.url, json.dumps(body, ensure_ascii=False).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.load(r)
            # Cohere and Jina style: results (or data) of {index, relevance_score}, sorted by score not by index.
            out: list[float | None] = [None] * len(passages)
            for item in data.get("results") or data.get("data") or []:
                score = item.get("relevance_score", item.get("score"))
                out[int(item["index"])] = float(score)
            if any(s is None for s in out):
                raise ValueError(f"{out.count(None)} of {len(passages)} documents came back without a score")
            with self._lock:
                self._failures = 0
            return out
        except Exception as exc:              # noqa: BLE001  a timeout, a 500, a reply in another shape
            with self._lock:
                if time.monotonic() >= self._skip_until:
                    self._failures += 1
                    emit = log.warning if self._failures >= ALERT_AFTER else log.info
                    emit("reranker %s failed (%s; %d in a row), skipped for %.0f s",
                         self.url, exc, self._failures, RETRY_AFTER)
                self._skip_until = time.monotonic() + RETRY_AFTER
            return None


class FirstThatAnswers:
    """Asks each reranker in turn and keeps the first scores it gets; None when none of them answers."""

    def __init__(self, rerankers: list):
        self.rerankers = rerankers
        self.name = " then ".join(r.name for r in rerankers)

    def scores(self, question: str, passages: list[str]):
        for r in self.rerankers:
            s = r.scores(question, passages)
            if s is not None:
                return s
        return None


class OnnxReranker:
    """A BERT-style cross-encoder: question and passage go in as one pair, one logit comes out."""

    def __init__(self, name: str, cache_dir: str):
        import onnxruntime
        from huggingface_hub import snapshot_download
        from tokenizers import Tokenizer
        repo, model_file = name.split(":", 1)
        # Big models keep their weights next to the graph in model.onnx_data.
        path = snapshot_download(repo, cache_dir=cache_dir,
                                 allow_patterns=[model_file, model_file + "_data", "tokenizer.json"])
        self.name = name
        self.tokenizer = Tokenizer.from_file(os.path.join(path, "tokenizer.json"))
        self.tokenizer.enable_truncation(config.RERANK_TOKENS)
        self.tokenizer.enable_padding()
        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = min(4, os.cpu_count() or 1)   # leave cores for the Hub on the same VPS
        self.session = onnxruntime.InferenceSession(os.path.join(path, model_file), opts,
                                                    providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def scores(self, question: str, passages: list[str]) -> Any:
        """One score per passage, higher is a better answer. Only the order means anything."""
        import numpy as np
        # When acting as fallback behind a remote GPU reranker, passages may be up to RERANK_REMOTE_POOL (30).
        # Cap local CPU inference to RERANK_POOL (10) and keep the tail in its RRF order behind the scored prefix.
        cap = max(1, config.RERANK_POOL)
        head = passages[:cap]
        out = []
        for i in range(0, len(head), BATCH):
            enc = self.tokenizer.encode_batch([(question, p) for p in head[i:i + BATCH]])
            feed = {"input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                    "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
                    "token_type_ids": np.array([e.type_ids for e in enc], dtype=np.int64)}
            logits = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
            out.append(np.asarray(logits, dtype=np.float32).reshape(len(enc), -1)[:, 0])
        scored = np.concatenate(out) if out else np.zeros(0, dtype=np.float32)
        if len(passages) <= cap:
            return scored
        floor = float(np.min(scored)) - 1.0 if len(scored) else 0.0
        tail = np.array([floor - (j + 1) * 1e-3 for j in range(len(passages) - cap)], dtype=np.float32)
        return np.concatenate([scored, tail])


def load(name: str | None = None):
    """The configured reranker: the remote one when WXBOT_RERANK_URL is set, with the local model (if any)
    behind it; None when both are off or the local one cannot load and there is no remote one."""
    local = _local(config.RERANK_MODEL if name is None else name)
    if not config.RERANK_URL:
        return local
    remote = RemoteReranker(config.RERANK_URL, config.RERANK_URL_MODEL, config.RERANK_TIMEOUT)
    return FirstThatAnswers([remote, local]) if local is not None else remote


def _local(name: str) -> OnnxReranker | None:
    """The local ONNX reranker, loaded once per process; None when it is off or cannot load."""
    if not name or name.lower() == "off":
        return None
    if name not in _cache:
        try:
            config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
            os.environ.setdefault("HF_HOME", str(config.MODELS_DIR / "hf"))
            _cache[name] = OnnxReranker(name, str(config.MODELS_DIR))
            log.info("reranker: %s", name)
        except ImportError:
            log.warning("onnxruntime/tokenizers are not installed (requirements-rag.txt): no reranking")
            _cache[name] = None
        except Exception as exc:
            log.warning("reranker %s could not load: %s", name, exc)
            return None
    return _cache[name]
