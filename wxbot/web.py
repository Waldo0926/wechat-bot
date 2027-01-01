"""POST /web/ask: the same answers as the 公众号, for Monash Hub's "Ask" panel.

Monash Hub's backend calls this with a bearer token (WXBOT_WEB_SECRET); a browser never does. The reply is
Brain.answer's, with the two WeChat-only lines taken off: 「回复人工」, which means nothing on a web page, and
"Monash Hub 上查看更多", which would send a reader on Monash Hub to Monash Hub.

With "forward": true, a question nothing answers goes into the owner's 待答 list like one from the 公众号, and
comes back as route "forwarded". There is no push to a browser or the App, so they ask again with "replies":
true and the same visitor id, and get what the owner has written back in the last OUTBOX_DAYS.

Visitor ids are hashed before they are logged, and logged as "web:<hash>", so the log never holds what the
website sent and a web visitor is never confused with a 公众号 openid.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging

from aiohttp import web

from . import config
from .brain import SIGN_OFF_REPLY, Brain, ask_owner_tail, is_about_me, is_greeting, sign_off, HUMAN_HOW, human_request
from .kb import KB

log = logging.getLogger(__name__)

PREFIX = "web:"
MAX_QUESTION = 500
MORE_ON_HUB = "📘 Monash Hub 上查看更多："


def visitor_id(raw: str) -> str:
    return PREFIX + hashlib.sha256(raw.encode()).hexdigest()[:16]


def for_web(reply: str) -> str:
    """Drop the lines that only make sense inside WeChat."""
    reply = reply.removesuffix(ask_owner_tail())
    lines = [line for line in reply.split("\n") if not line.startswith(MORE_ON_HUB)]
    return "\n".join(lines).strip()


class WebAPI:
    def __init__(self, brain: Brain, kb: KB, secret: str | None = None):
        self.brain = brain
        self.kb = kb
        self.secret = config.WEB_SECRET if secret is None else secret

    def install(self, app: web.Application) -> None:
        if self.secret:
            app.router.add_post("/web/ask", self.ask)

    def _authorised(self, request: web.Request) -> bool:
        given = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        return bool(given) and hmac.compare_digest(given, self.secret)

    async def ask(self, request: web.Request) -> web.Response:
        if not self._authorised(request):
            return web.json_response({"error": "unauthorised"}, status=401)
        try:
            body = await request.json()
            question = str(body.get("question", "")).strip()[:MAX_QUESTION]
            raw_visitor = str(body.get("visitor", "")).strip()[:64]
            wants_replies = body.get("replies") is True
            may_forward = body.get("forward") is True
            shows_replies = "forward" in body
            wants_person = body.get("human") is True
        except (ValueError, AttributeError):
            return web.json_response({"error": "bad request"}, status=400)
        if wants_replies and raw_visitor:
            return self._replies(visitor_id(raw_visitor))
        if not question or not raw_visitor:
            return web.json_response({"error": "bad request"}, status=400)

        user = visitor_id(raw_visitor)
        if self.brain._rate_limited(user):
            return web.json_response({"error": "too many questions"}, status=429)
        # "谢谢" gets the same short line as in WeChat. "你好" and "你是谁" come back as route "intro" with no
        # reply: the panel introduces itself in the reader's language, and the WeChat introduction talks
        # about the 公众号 the reader is not in.
        asked = human_request(question)
        if wants_person or asked is not None:
            return self._to_owner(user, question if asked is None else asked, wants_person or shows_replies)
        done = sign_off(question)
        if done:
            self.kb.log(user, question, "chat", done)
            return web.json_response({"route": "chat", "reply": SIGN_OFF_REPLY[done]})
        if is_greeting(question) or is_about_me(question):
            self.kb.log(user, question, "intro")
            return web.json_response({"route": "intro", "reply": None})

        try:
            reply, route, detail = await asyncio.wait_for(self.brain.answer(question), config.WEB_TIMEOUT)
        except asyncio.TimeoutError:
            log.warning("web: answer took over %.1fs", config.WEB_TIMEOUT)
            reply, route, detail = None, "timeout", ""
        self.kb.log(user, question, route, detail)
        if route == "miss" and may_forward and self.brain.forward_web(user, question, detail):
            return web.json_response({"route": "forwarded", "reply": None})
        if route in ("miss", "hub_down", "timeout") or not reply:
            return web.json_response({"route": route, "reply": None})
        return web.json_response({"route": route, "reply": for_web(reply)})

    def _to_owner(self, user: str, question: str, can_show: bool) -> web.Response:
        """转人工: nothing is looked up. A bare one asks for the question first."""
        if not question or not can_show:
            self.kb.log(user, question or "转人工", "human")
            return web.json_response({"route": "human", "reply": HUMAN_HOW})
        # 「没解决？转给作者」 sends the question again, so an answer to the same question came just before.
        self.kb.log(user, question, "human", self.kb.after_answer(user, question))
        if self.brain.forward_web(user, question, asked=True):
            return web.json_response({"route": "forwarded", "reply": None})
        return web.json_response({"route": "human", "reply": "这条没有转出去。一天最多转 %d 条，写清楚一点再试，"
                                  "或者直接加微信 MonashGuide" % config.PENDING_DAILY})

    def _replies(self, user: str) -> web.Response:
        found = self.kb.web_replies(user, config.OUTBOX_DAYS * 86400)
        return web.json_response({"replies": [{"at": at, "text": for_web(text)} for at, text in found],
                                  "waiting": self.kb.has_open_pending(user)})
