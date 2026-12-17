"""Put a new 马莫百科 post on Monash Hub when the owner sends the article link.

The post list lives in the monash-hub repository (frontend/data/mamo-posts.json), which the website, the
mainland site and the mini program all read. Personal 订阅号 lost the publish-list API in July 2025 and the
article links are not searchable, so the link the owner sends is the one moment we learn about a post.

What happens: read the article page (title, digest, date, cover), make the 720x306 cover the site uses,
commit both to a branch through the GitHub API, open a pull request, and merge it once CI is green. Merging
to main deploys the Hub, the same as a pull request opened by hand. Needs WXBOT_GITHUB_TOKEN, a
fine-grained token for the monash-hub repository with Contents and Pull requests set to read and write.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from . import config

log = logging.getLogger(__name__)

POSTS_PATH = "frontend/data/mamo-posts.json"
COVER_DIR = "frontend/public/img/mamo"
COVER_SIZE = (720, 306)          # 2.35:1, the size of the covers already on the site
ACCOUNT = "马莫百科"

# Same keys and labels as the Hub's /mamo filter chips (frontend/data/mamo.ts, MAMO_TOPICS).
TOPICS = {
    "policy": ["政策", "政策变化", "政策制度"],
    "arrival": ["新生", "新生入学", "入学"],
    "visa": ["签证", "签证与证件", "签证办理", "证件"],
    "exchange": ["交换", "国际交换"],
    "tools": ["系统", "网站与系统", "实用系统", "工具"],
}
TOPIC_LABEL = {"policy": "政策变化", "arrival": "新生入学", "visa": "签证与证件", "exchange": "国际交换",
               "tools": "网站与系统"}
# First match wins, so the narrower topics come before policy.
_GUESS = [
    ("exchange", r"交换|exchange"),
    ("visa", r"签证|续签|入台证|EMGS|准证|i-?kad|护照|visa"),
    ("arrival", r"新生|入境|报到|入学|O-?Week|开学|宿舍"),
    ("tools", r"系统|网站|Moodle|工具|App|邮箱"),
    ("policy", r"."),
]


def topic_from_words(text: str) -> str | None:
    """A topic the owner named after the link, e.g. 「收录 <链接> 签证」."""
    text = text.strip()
    for key, words in TOPICS.items():
        if text == key or text in words:
            return key
    return None


def guess_topic(title: str, digest: str = "") -> str:
    text = f"{title} {digest}"
    return next(key for key, pattern in _GUESS if re.search(pattern, text, re.I))


def article_meta(page: str) -> dict[str, Any]:
    """Cover, account name and publish date from an mp.weixin.qq.com page (title and digest come from mamo)."""
    def var(name: str) -> str:
        m = re.search(rf'var\s+{name}\s*=\s*(?:htmlDecode\()?"([^"]*)"', page)
        return m.group(1) if m else ""
    m = re.search(r'<meta\s+property="og:image"\s+content="([^"]+)"', page)
    cover = var("cdn_url_235_1") or var("msg_cdn_url") or (m.group(1) if m else "")
    named = re.search(r'id="js_name">\s*([^<]+?)\s*<', page)
    account = var("nickname") or (named.group(1) if named else "")
    ct = var("ct")
    return {"cover_url": cover.replace("\\x26amp;", "&").replace("&amp;", "&"), "account": account.strip(),
            "published": int(ct) if ct.isdigit() else None}


def make_cover(data: bytes) -> bytes:
    from PIL import Image          # Pillow comes with qrcode[pil]
    im = Image.open(io.BytesIO(data)).convert("RGB")
    w, h = im.size
    want = COVER_SIZE[0] / COVER_SIZE[1]
    if w / h > want:                                   # too wide: trim the sides
        nw = round(h * want)
        im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    elif w / h < want:                                 # too tall: trim top and bottom
        nh = round(w / want)
        im = im.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    out = io.BytesIO()
    im.resize(COVER_SIZE, Image.Resampling.LANCZOS).save(out, "JPEG", quality=85)
    return out.getvalue()


def slug(url: str) -> str:
    m = re.search(r"/s/([\w-]+)", url)
    key = m.group(1) if m else re.sub(r"\W", "", url)[-16:]
    return "post-" + re.sub(r"[^a-z0-9-]", "", key.lower())[:20]


def add_post(posts: list[dict[str, Any]], post: dict[str, Any]) -> list[dict[str, Any]]:
    """Newest first, the order the file and the account keep."""
    out = [p for p in posts if p.get("url") != post["url"]] + [post]
    return sorted(out, key=lambda p: p.get("date", ""), reverse=True)


def dump(posts: list[dict[str, Any]]) -> str:
    return json.dumps(posts, ensure_ascii=False, indent=2) + "\n"


class GitHub:
    def __init__(self, http: aiohttp.ClientSession, token: str, repo: str, api: str = "https://api.github.com"):
        self.http, self.repo, self.api = http, repo, api.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28"}

    async def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        url = f"{self.api}/repos/{self.repo}{path}"
        async with self.http.request(method, url, json=body, headers=self.headers,
                                     timeout=aiohttp.ClientTimeout(total=30)) as resp:
            data = await resp.json(content_type=None) if resp.status != 204 else {}
            if resp.status >= 300:
                raise RuntimeError(f"GitHub {method} {path}: {resp.status} {str(data)[:200]}")
            return data


async def publish(http: aiohttp.ClientSession, url: str, art: dict[str, Any], page: str,
                  topic: str | None = None) -> dict[str, Any]:
    """Open the pull request that adds this post. Returns {"status": "exists"|"opened", ...}."""
    meta = article_meta(page)
    if meta["account"] and meta["account"] != ACCOUNT:
        return {"status": "other_account", "account": meta["account"]}
    gh = GitHub(http, config.GITHUB_TOKEN, config.HUB_REPO)
    main = await gh.call("GET", "/git/ref/heads/main")
    base_sha = main["object"]["sha"]
    current = await gh.call("GET", f"/contents/{POSTS_PATH}?ref={base_sha}")
    posts = json.loads(base64.b64decode(current["content"]).decode("utf-8"))
    if any(p.get("url") == url for p in posts):
        return {"status": "exists"}

    when = meta["published"] or art.get("published_at") or time.time()
    post: dict[str, Any] = {
        "url": url,
        "date": time.strftime("%Y-%m-%d", time.gmtime(int(when) + 8 * 3600)),   # Malaysia and China time
        "title": art["title"],
        "topic": topic or guess_topic(art["title"], art.get("digest") or ""),
        "summary": (art.get("digest") or "").strip(),
    }
    tree: list[dict[str, Any]] = []
    if meta["cover_url"]:
        try:
            async with http.get(meta["cover_url"], timeout=aiohttp.ClientTimeout(total=30)) as resp:
                resp.raise_for_status()
                cover = make_cover(await resp.read())
            name = f"{slug(url)}.jpg"
            blob = await gh.call("POST", "/git/blobs", {"content": base64.b64encode(cover).decode(),
                                                         "encoding": "base64"})
            tree.append({"path": f"{COVER_DIR}/{name}", "mode": "100644", "type": "blob", "sha": blob["sha"]})
            post["cover"] = f"/img/mamo/{name}"
        except Exception as exc:          # a post without a cover still shows, as a plain tile
            log.info("cover for %s skipped: %s", url, exc)
    tree.append({"path": POSTS_PATH, "mode": "100644", "type": "blob", "content": dump(add_post(posts, post))})

    base_commit = await gh.call("GET", f"/git/commits/{base_sha}")
    new_tree = await gh.call("POST", "/git/trees", {"base_tree": base_commit["tree"]["sha"], "tree": tree})
    message = f"Add the {post['date']} 马莫百科 post"
    commit_body: dict[str, Any] = {"message": message, "tree": new_tree["sha"], "parents": [base_sha]}
    if config.GIT_AUTHOR_NAME and config.GIT_AUTHOR_EMAIL:
        commit_body["author"] = {"name": config.GIT_AUTHOR_NAME, "email": config.GIT_AUTHOR_EMAIL}
    commit = await gh.call("POST", "/git/commits", commit_body)
    branch = f"mamo/{slug(url)}"
    await gh.call("POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
    pr = await gh.call("POST", "/pulls", {
        "title": message, "head": branch, "base": "main",
        "body": f"{post['title']}\n\n{url}\n\nAdded from the article link sent to the wechat-bot.",
    })
    return {"status": "opened", "number": pr["number"], "url": pr["html_url"], "sha": commit["sha"],
            "post": post}


async def merge_when_green(http: aiohttp.ClientSession, number: int, sha: str,
                           notify: Callable[[str], Awaitable[Any]], *, every: float = 60,
                           limit: float = 40 * 60) -> None:
    """Wait for the pull request's checks, then merge it. Anything but a clean pass is left to the owner."""
    gh = GitHub(http, config.GITHUB_TOKEN, config.HUB_REPO)
    link = f"https://github.com/{config.HUB_REPO}/pull/{number}"
    deadline = time.monotonic() + limit
    seen_runs = False
    while time.monotonic() < deadline:
        await asyncio.sleep(every)
        try:
            runs = (await gh.call("GET", f"/commits/{sha}/check-runs?per_page=100")).get("check_runs") or []
        except Exception as exc:
            log.info("check-runs for #%s: %s", number, exc)
            continue
        seen_runs = seen_runs or bool(runs)
        if not runs or any(r.get("status") != "completed" for r in runs):
            continue
        bad = [r.get("name") for r in runs if r.get("conclusion") not in ("success", "skipped", "neutral")]
        if bad:
            await notify(f"网站那边的检查没通过（{', '.join(map(str, bad))}），这篇先没合并，看一下：{link}")
            return
        try:
            await gh.call("PUT", f"/pulls/{number}/merge", {"merge_method": "squash", "sha": sha})
        except Exception as exc:
            await notify(f"检查都过了，但自动合并失败（{str(exc)[:80]}），手动合并一下：{link}")
            return
        await notify("✅ 网站已合并，十分钟左右部署上线")
        return
    what = "检查还没跑完" if seen_runs else "没等到检查开始"
    await notify(f"{what}，这篇先没合并，看一下：{link}")
