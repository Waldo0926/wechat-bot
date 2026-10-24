"""Sentence vectors for the chunk index, from a small local model. Optional: without fastembed
(pip install -r requirements-rag.txt) or with WXBOT_EMBED_MODEL=off, search is lexical only.

fastembed runs the ONNX export on the CPU: BAAI/bge-small-zh-v1.5 is about 90 MB on disk and a few
hundred MB in memory, and a short question takes milliseconds. No service, no key, no cost.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Protocol

from . import config

log = logging.getLogger(__name__)

# bge-*-zh is trained with this instruction in front of short queries (not passages). fastembed's
# query_embed does not add it.
BGE_ZH_QUERY = "为这个句子生成表示以用于检索相关文章："


class Embedder(Protocol):
    name: str

    def passages(self, texts: list[str]) -> Any:
        """float32 array, one unit-length row per text."""

    def query(self, text: str) -> Any:
        """float32 vector of unit length."""


def _unit(rows: Any) -> Any:
    import numpy as np
    rows = np.asarray(rows, dtype=np.float32)
    norms = np.linalg.norm(rows, axis=-1, keepdims=True)
    return rows / np.where(norms == 0, 1, norms)


class FastEmbedder:
    def __init__(self, name: str, cache_dir: str):
        from fastembed import TextEmbedding
        self.name = name
        self.model = TextEmbedding(name, cache_dir=cache_dir)
        self.prefix = BGE_ZH_QUERY if "bge" in name.lower() and "zh" in name.lower() else ""

    def passages(self, texts: list[str]) -> Any:
        return _unit(list(self.model.embed(texts, batch_size=16)))

    def query(self, text: str) -> Any:
        return _unit(list(self.model.embed([self.prefix + text]))[0])


_cache: dict[str, Embedder | None] = {}


def load(name: str | None = None) -> Embedder | None:
    """The configured model, loaded once per process; None when vectors are off or unavailable."""
    name = config.EMBED_MODEL if name is None else name
    if not name or name.lower() == "off":
        return None
    if name not in _cache:
        try:
            config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
            # The services may write only to data/ (ProtectSystem=strict); the download cache goes there too.
            os.environ.setdefault("HF_HOME", str(config.MODELS_DIR / "hf"))
            _cache[name] = FastEmbedder(name, str(config.MODELS_DIR))
            log.info("embedder: %s", name)
        except ImportError:
            log.warning("fastembed is not installed (requirements-rag.txt): chunk search is lexical only")
            _cache[name] = None
        except Exception as exc:
            # A failed download must not stop mamo-sync; the next run tries again.
            log.warning("embedder %s could not load: %s", name, exc)
            return None
    return _cache[name]
