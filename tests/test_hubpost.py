"""收录 puts the post on Monash Hub: page parsing, the cover, and the GitHub calls against a fake API."""
import asyncio
import base64
import io
import json

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from wxbot import config, hubpost

PAGE = """<html><head><meta property="og:image" content="https://img.example/og.jpg"/></head><body>
<script>var nickname = htmlDecode("马莫百科"); var ct = "1797493382";
var cdn_url_235_1 = "https://img.example/cover.jpg";</script>
<strong class="profile_nickname" id="js_name">马莫百科</strong></body></html>"""


def _jpeg(w, h):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (w, h), "navy").save(out, "JPEG")
    return out.getvalue()


def test_article_meta_reads_cover_account_and_time():
    meta = hubpost.article_meta(PAGE)
    assert meta == {"cover_url": "https://img.example/cover.jpg", "account": "马莫百科", "published": 1797493382}


def test_topic_guess_and_named_topic():
    assert hubpost.guess_topic("学生签证快到期？续签完整指南") == "visa"
    assert hubpost.guess_topic("Monash Malaysia国际交换完整指南") == "exchange"
    assert hubpost.guess_topic("新生入境、报到、缴费、选课全流程指南") == "arrival"
    assert hubpost.guess_topic("学位证什么时候拿到？毕业新规细则") == "policy"
    assert hubpost.topic_from_words(" 签证") == "visa"
    assert hubpost.topic_from_words("visa") == "visa"
    assert hubpost.topic_from_words("随便") is None


def test_cover_is_cropped_to_the_site_size():
    from PIL import Image
    for size in [(1280, 544), (900, 383), (800, 800)]:
        assert Image.open(io.BytesIO(hubpost.make_cover(_jpeg(*size)))).size == hubpost.COVER_SIZE


def test_posts_stay_newest_first_and_unique():
    posts = [{"url": "a", "date": "2026-10-17"}, {"url": "b", "date": "2026-09-01"}]
    out = hubpost.add_post(posts, {"url": "c", "date": "2026-12-17"})
    assert [p["url"] for p in out] == ["c", "a", "b"]
    assert [p["url"] for p in hubpost.add_post(out, {"url": "a", "date": "2026-10-17"})] == ["c", "a", "b"]


def _fake_github(state):
    posts = [{"url": "https://mp.weixin.qq.com/s/old", "date": "2026-10-17", "title": "旧", "topic": "policy"}]

    async def handle(request):
        path, method = request.path, request.method
        body = await request.json() if request.can_read_body else None
        state["calls"].append((method, path, body))
        if path.endswith("/git/ref/heads/main"):
            return web.json_response({"object": {"sha": "base"}})
        if "/contents/" in path:
            raw = json.dumps(posts, ensure_ascii=False).encode()
            return web.json_response({"content": base64.b64encode(raw).decode()})
        if path.endswith("/git/commits/base"):
            return web.json_response({"tree": {"sha": "tree0"}})
        if path.endswith("/git/blobs"):
            return web.json_response({"sha": "blob1"})
        if path.endswith("/git/trees"):
            state["tree"] = body
            return web.json_response({"sha": "tree1"})
        if path.endswith("/git/commits"):
            return web.json_response({"sha": "c1"})
        if path.endswith("/git/refs"):
            return web.json_response({})
        if path.endswith("/pulls"):
            return web.json_response({"number": 7, "html_url": "https://github.com/x/pull/7"})
        if "/check-runs" in path:
            return web.json_response({"check_runs": state["runs"]})
        if path.endswith("/merge"):
            state["merged"] = True
            return web.json_response({"merged": True})
        if path == "/cover.jpg":
            return web.Response(body=_jpeg(1280, 544), content_type="image/jpeg")
        return web.Response(status=404)
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handle)
    return app


def test_publish_and_merge_against_a_fake_github(monkeypatch):
    state = {"calls": [], "runs": [{"name": "CI", "status": "completed", "conclusion": "success"}]}
    told = []

    async def go():
        async with TestServer(_fake_github(state)) as server, aiohttp.ClientSession() as http:
            base = f"http://127.0.0.1:{server.port}"
            monkeypatch.setattr(config, "GITHUB_TOKEN", "t")
            monkeypatch.setattr(hubpost.GitHub, "__init__", _init_with(base))
            page = PAGE.replace("https://img.example/cover.jpg", f"{base}/cover.jpg")
            art = {"title": "马莫百科｜学生签证续签", "digest": "续签时间・材料"}
            got = await hubpost.publish(http, "https://mp.weixin.qq.com/s/NewPost", art, page)
            again = await hubpost.publish(http, "https://mp.weixin.qq.com/s/old", art, page)

            async def notify(text):
                told.append(text)
            await hubpost.merge_when_green(http, got["number"], got["sha"], notify, every=0, limit=5)
            return got, again
    got, again = asyncio.run(go())
    assert got["status"] == "opened" and got["number"] == 7
    assert got["post"] == {"url": "https://mp.weixin.qq.com/s/NewPost", "date": "2026-12-17",
                           "title": "马莫百科｜学生签证续签", "topic": "visa", "summary": "续签时间・材料",
                           "cover": "/img/mamo/post-newpost.jpg"}
    files = {t["path"]: t for t in state["tree"]["tree"]}
    listed = json.loads(files["frontend/data/mamo-posts.json"]["content"])
    assert [p["url"] for p in listed] == ["https://mp.weixin.qq.com/s/NewPost", "https://mp.weixin.qq.com/s/old"]
    assert files["frontend/public/img/mamo/post-newpost.jpg"]["sha"] == "blob1"
    assert again == {"status": "exists"}
    assert state.get("merged") and told == ["✅ 网站已合并，十分钟左右部署上线"]


def test_failed_checks_are_left_to_the_owner(monkeypatch):
    state = {"calls": [], "runs": [{"name": "test", "status": "completed", "conclusion": "failure"}]}
    told = []

    async def go():
        async with TestServer(_fake_github(state)) as server, aiohttp.ClientSession() as http:
            monkeypatch.setattr(config, "GITHUB_TOKEN", "t")
            monkeypatch.setattr(hubpost.GitHub, "__init__", _init_with(f"http://127.0.0.1:{server.port}"))

            async def notify(text):
                told.append(text)
            await hubpost.merge_when_green(http, 7, "c1", notify, every=0, limit=5)
    asyncio.run(go())
    assert not state.get("merged") and "没通过" in told[0]


def test_other_accounts_are_not_put_on_the_hub():
    async def go():
        async with aiohttp.ClientSession() as http:
            return await hubpost.publish(http, "https://mp.weixin.qq.com/s/x", {"title": "t"},
                                         PAGE.replace("马莫百科", "别的号"))
    assert asyncio.run(go()) == {"status": "other_account", "account": "别的号"}


def _init_with(base):
    original = hubpost.GitHub.__init__

    def init(self, http, token, repo, api="https://api.github.com"):
        original(self, http, token, repo, base)
        self.api = base.rstrip("/")
        self.repo = "x"
    return init
