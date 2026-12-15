"""A chat model behind an OpenAI-compatible endpoint (POST {base}/chat/completions), with plain aiohttp.

Zhipu (glm-4-flash, GLM-4.7-Flash), Groq and most others speak this protocol, so WXBOT_LLM_BASE, _KEY and
_MODEL pick the provider and nothing else knows which it is. Only free models are used (AGENTS.md).
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path

import aiohttp

from . import config

log = logging.getLogger(__name__)


class LLMError(Exception):
    pass


class RateLimited(LLMError):
    """HTTP 429. Still an LLMError, so everything that already copes with a failed call is unchanged."""

    def __init__(self, message: str, retry_after: float):
        super().__init__(message)
        self.retry_after = retry_after


# What the provider said about each model's quota on its last reply (Groq sends x-ratelimit-* headers), and
# how many 429s there have been. Only eval reads these: it has to tell "the model got it wrong" from "the
# free tier said wait", and stop before it uses up the requests the live bot needs for the day.
QUOTA: dict[str, dict[str, float]] = {}
RATE_LIMITED = 0
LAST_RETRY_AFTER = 0.0
# Groq also caps tokens a day per model (200000 on the free tier) and says nothing about it in the headers
# until the cap is reached. Eval sets this file, and every call it makes adds a line, so all its processes
# together can see how much of the day they have used.
USAGE_LOG: Path | None = None


def note_usage(model: str, tokens: int) -> None:
    if USAGE_LOG is not None and tokens:
        USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with USAGE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": round(time.time()), "model": model, "tokens": tokens}) + "\n")


def used_today(model: str, now: float | None = None) -> int:
    """Tokens the eval processes used on this model in the last 24 hours."""
    if USAGE_LOG is None or not USAGE_LOG.exists():
        return 0
    since = (now or time.time()) - 86400
    total = 0
    for line in USAGE_LOG.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("model") == model and d.get("at", 0) > since:
            total += int(d.get("tokens") or 0)
    return total


def _seconds(value: str | None) -> float | None:
    """'2.5', '7.66s', '2m59.56s', '1h2m3s' as seconds."""
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        pass
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)", value)
    if not parts:
        return None
    scale = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    return sum(float(n) * scale[u] for n, u in parts)


def _note_quota(model: str, headers) -> None:
    got = {}
    for key, name in (("remaining-requests", "requests"), ("remaining-tokens", "tokens")):
        v = headers.get(f"x-ratelimit-{key}")
        if v is not None and v.isdigit():
            got[name] = float(v)
    reset = _seconds(headers.get("x-ratelimit-reset-requests"))
    if reset is not None:
        got["reset_requests"] = reset
    if got:
        QUOTA.setdefault(model, {}).update(got)


@dataclass
class Reply:
    text: str
    prompt_tokens: int
    completion_tokens: int
    seconds: float


# Reasoning models (qwen3, GLM-4.7) may put their thinking in front of the answer.
_THINK = re.compile(r"<think>.*?</think>", re.S)


def _parse_extra(raw: str, env_name: str) -> dict:
    try:
        extra = json.loads(raw) if raw else {}
    except ValueError:
        raise LLMError(f"{env_name} is not valid JSON")
    return extra if isinstance(extra, dict) else {}


def extra_fields() -> dict:
    return _parse_extra(config.LLM_EXTRA, "WXBOT_LLM_EXTRA")


async def _post_chat(http: aiohttp.ClientSession, messages: list[dict], *, timeout: float,
                     model: str, max_tokens: int, base: str, key: str, extra: dict) -> Reply:
    body = {"model": model, "messages": messages, "temperature": 0, "max_tokens": max_tokens, **extra}
    start = time.monotonic()
    global RATE_LIMITED, LAST_RETRY_AFTER
    try:
        async with http.post(f"{base.rstrip('/')}/chat/completions", json=body,
                             headers={"Authorization": f"Bearer {key}"},
                             timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            _note_quota(body["model"], resp.headers)
            if resp.status == 429:
                RATE_LIMITED += 1
                wait = LAST_RETRY_AFTER = _seconds(resp.headers.get("retry-after")) or 60.0
                raise RateLimited(f"HTTP 429: {(await resp.text())[:200]}", wait)
            if resp.status != 200:
                # The body says why (bad key, rate limit, content filter); never the key itself.
                raise LLMError(f"HTTP {resp.status}: {(await resp.text())[:200]}")
            data = await resp.json(content_type=None)
    except TimeoutError:
        raise
    except (aiohttp.ClientError, ValueError) as exc:
        raise LLMError(f"{type(exc).__name__}: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMError(f"unexpected reply: {str(data)[:200]}")
    try:
        text = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise LLMError(f"unexpected reply: {str(data)[:200]}")
    usage = data.get("usage") or {}
    note_usage(body["model"], int(usage.get("total_tokens") or 0)
               or int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0))
    return Reply(_THINK.sub("", text).strip(), int(usage.get("prompt_tokens") or 0),
                 int(usage.get("completion_tokens") or 0), time.monotonic() - start)


async def chat(http: aiohttp.ClientSession, messages: list[dict], *, timeout: float, model: str | None = None,
               max_tokens: int = 300, base: str | None = None, key: str | None = None,
               extra: dict | None = None) -> Reply:
    """base, key and extra default to the WXBOT_LLM_* settings (eval's judge passes its own)."""
    use_default = base is None and key is None
    eff_key = key if key is not None else config.LLM_KEY
    if not eff_key:
        raise LLMError("WXBOT_LLM_KEY is not set")
    eff_base = base or config.LLM_BASE
    eff_model = model or config.LLM_MODEL
    eff_extra = extra_fields() if extra is None else extra
    start = time.monotonic()
    try:
        return await _post_chat(
            http, messages, timeout=timeout, model=eff_model, max_tokens=max_tokens,
            base=eff_base, key=eff_key, extra=eff_extra,
        )
    except LLMError as exc:
        can_fallback = (
            use_default
            and config.LLM_FALLBACK_BASE
            and config.LLM_FALLBACK_MODEL
            and (model is None or model == config.LLM_MODEL)
        )
        left = timeout - (time.monotonic() - start)
        if not can_fallback or left < 0.8:
            raise
        fb_key = config.LLM_FALLBACK_KEY or "ollama"
        fb_extra = _parse_extra(config.LLM_FALLBACK_EXTRA, "WXBOT_LLM_FALLBACK_EXTRA")
        log.warning("llm primary failed (%s); falling back to %s (%.1fs left)", exc, config.LLM_FALLBACK_MODEL, left)
        return await _post_chat(
            http, messages, timeout=left, model=config.LLM_FALLBACK_MODEL, max_tokens=max_tokens,
            base=config.LLM_FALLBACK_BASE, key=fb_key, extra=fb_extra,
        )
