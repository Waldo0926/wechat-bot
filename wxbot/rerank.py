"""Second look at the chunks the hybrid search found: a cross-encoder reads the question and each chunk
together and scores how well the chunk answers it. Optional, off unless WXBOT_RERANK_MODEL is set.

Why: on the 1081 answerable eval questions (2026-12) the right page was in the first 5 chunks for 70% of
them but in the first 20 for 83%. The model is only shown 5, so for one question in eight the answer was
found and then thrown away. The hybrid search ranks by words and by one vector per chunk made without
the question; a cross-encoder sees both at once, which is what it is better at.

Same set up as embed.py: an ONNX export run with onnxruntime on the CPU, downloaded once into data/models.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from . import config

log = logging.getLogger(__name__)

MAX_TOKENS = 512
BATCH = 8
_cache: dict[str, "OnnxReranker | None"] = {}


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
        self.tokenizer.enable_truncation(MAX_TOKENS)
        self.tokenizer.enable_padding()
        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = min(4, os.cpu_count() or 1)   # leave cores for the Hub on the same VPS
        self.session = onnxruntime.InferenceSession(os.path.join(path, model_file), opts,
                                                    providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def scores(self, question: str, passages: list[str]) -> Any:
        """One score per passage, higher is a better answer. Only the order means anything."""
        import numpy as np
        out = []
        for i in range(0, len(passages), BATCH):
            enc = self.tokenizer.encode_batch([(question, p) for p in passages[i:i + BATCH]])
            feed = {"input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                    "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
                    "token_type_ids": np.array([e.type_ids for e in enc], dtype=np.int64)}
            logits = self.session.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
            out.append(np.asarray(logits, dtype=np.float32).reshape(len(enc), -1)[:, 0])
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)


def load(name: str | None = None) -> OnnxReranker | None:
    """The configured reranker, loaded once per process; None when it is off or cannot load."""
    name = config.RERANK_MODEL if name is None else name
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
