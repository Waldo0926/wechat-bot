"""马莫百科 公众号 message server (developer mode, plaintext).

A personal subscription account can only answer *passively*: the reply goes in the HTTP response
to the user's message, within 5 seconds. Nothing can be pushed later, so anything addressed to a
公众号 user outside that window (Waldo's answer to a forwarded question) waits in the outbox and
is prepended to the reply to their next message.

User ids are namespaced "mp:<openid>" so they never collide with iLink ids.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import time
import xml.etree.ElementTree as ET
from typing import Awaitable, Callable

from aiohttp import web

from . import config
from .brain import Brain, Out, intro, intro_short
from .kb import KB

log = logging.getLogger(__name__)

PREFIX = "mp:"
REPLY_BUDGET_S = 4.0          # WeChat gives up (and retries) after 5s
MAX_REPLY_BYTES = 2000        # text replies are capped at 2048 bytes


def signature_ok(token: str, signature: str, timestamp: str, nonce: str) -> bool:
    if not (token and signature and timestamp and nonce):
        return False
    expected = hashlib.sha1("".join(sorted([token, timestamp, nonce])).encode()).hexdigest()
    return hmac.compare_digest(expected, signature)


def fit_bytes(text: str, limit: int = MAX_REPLY_BYTES) -> str:
    """Trim to the byte limit without losing link lines: body lines are shortened first."""
    if len(text.encode()) <= limit:
        return text
    lines = text.split("\n")
    links = [i for i, l in enumerate(lines) if "http" in l]
    budget = limit - sum(len(lines[i].encode()) + 1 for i in links) - len("…".encode())
    out, used = [], 0
    for i, line in enumerate(lines):
        if i in links:
            out.append(line)
            continue
        size = len(line.encode()) + 1
        if used + size <= budget:
            out.append(line)
            used += size
        elif used < budget:
            room = budget - used
            clipped = line.encode()[:max(room - 1, 0)].decode(errors="ignore")
            out.append(clipped + "…")
            used = budget
    text = "\n".join(out)
    return text.encode()[:limit].decode(errors="ignore")


def reply_xml(to: str, frm: str, content: str) -> str:
    content = fit_bytes(content).replace("]]>", "]] >")
    return (f"<xml><ToUserName><![CDATA[{to}]]></ToUserName><FromUserName><![CDATA[{frm}]]></FromUserName>"
            f"<CreateTime>{int(time.time())}</CreateTime><MsgType><![CDATA[text]]></MsgType>"
            f"<Content><![CDATA[{content}]]></Content></xml>")


def default_welcome() -> str:
    return "欢迎关注马莫百科！"


class MPServer:
    def __init__(self, brain: Brain, kb: KB, forward: Callable[[list[Out]], Awaitable[None]]):
        self.brain = brain
        self.kb = kb
        self.forward = forward        # delivers messages meant for someone other than the sender
        self.inflight: dict[str, asyncio.Task[str]] = {}
        self.done: dict[str, tuple[float, str]] = {}

    # WeChat retries the same message up to 3 times; all attempts must get one answer.
    async def _once(self, key: str, make: Callable[[], Awaitable[str]]) -> str:
        now = time.time()
        if len(self.done) > 1000:
            self.done = {k: v for k, v in self.done.items() if now - v[0] < 120}
        if key in self.done:
            return self.done[key][1]
        task = self.inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(make())
            self.inflight[key] = task
            task.add_done_callback(lambda t: self._finish(key, t))
        return await asyncio.shield(task)

    def _finish(self, key: str, task: asyncio.Task[str]) -> None:
        self.inflight.pop(key, None)
        if not task.cancelled() and task.exception() is None:
            self.done[key] = (time.time(), task.result())

    async def answer_text(self, user: str, text: str) -> str:
        outs = await self.brain.handle(user, text)
        mine = [o.text for o in outs if o.to == user]
        others = [o for o in outs if o.to != user]
        if others:
            asyncio.ensure_future(self.forward(others))
        queued = self.kb.take_outbox(user)
        return "\n\n".join(queued + mine)

    async def handle(self, request: web.Request) -> web.Response:
        q = request.query
        if not signature_ok(config.MP_TOKEN, q.get("signature", ""), q.get("timestamp", ""), q.get("nonce", "")):
            log.warning("mp: bad signature from %s", request.headers.get("X-Real-IP") or request.remote)
            return web.Response(status=403, text="forbidden")
        if request.method == "GET":                      # URL verification in the 公众号 backend
            return web.Response(text=q.get("echostr", ""))
        try:
            root = ET.fromstring(await request.text())
        except ET.ParseError:
            return web.Response(status=400, text="bad xml")
        f = {child.tag: (child.text or "") for child in root}
        openid, account = f.get("FromUserName", ""), f.get("ToUserName", "")
        user = PREFIX + openid
        mtype = f.get("MsgType", "")
        key = f.get("MsgId") or f"{openid}:{f.get('CreateTime')}:{f.get('Event', '')}"

        async def make() -> str:
            if mtype == "event":
                if f.get("Event") == "subscribe":
                    self.kb.touch_contact(user, None)
                    welcome = self.kb.kv_get("mp_welcome")
                    if not welcome:
                        return f"{default_welcome()}\n\n{intro()}"
                    return f"{welcome}\n\n{intro_short()}"
                return ""
            text = f.get("Content", "") if mtype == "text" else f.get("Recognition", "") if mtype == "voice" else ""
            text = text.strip()
            self.kb.touch_contact(user, None)
            if not text:
                return "目前我只看得懂文字消息，把问题打字发给我吧 🙂"
            return await self.answer_text(user, text)

        try:
            reply = await asyncio.wait_for(self._once(key, make), REPLY_BUDGET_S)
        except asyncio.TimeoutError:
            log.warning("mp: reply to %s took over %.1fs", openid[:8], REPLY_BUDGET_S)
            reply = "我还在查，稍等几秒再发一次这个问题试试 🙏"
        except Exception:
            log.exception("mp: handling message failed")
            reply = ""
        log.info("mp inbound type=%s event=%s from=%s replied=%s", mtype, f.get("Event", ""), openid[:8], bool(reply))
        if not reply:
            return web.Response(text="success")
        return web.Response(text=reply_xml(openid, account, reply), content_type="application/xml")

    def app(self) -> web.Application:
        app = web.Application(client_max_size=64 * 1024)
        app.router.add_route("GET", "/mp", self.handle)
        app.router.add_route("POST", "/mp", self.handle)
        app.router.add_route("GET", "/health", lambda r: web.Response(text="ok"))
        return app


async def start(server: MPServer) -> web.AppRunner:
    runner = web.AppRunner(server.app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", config.MP_PORT).start()
    log.info("mp server on 127.0.0.1:%d", config.MP_PORT)
    return runner
