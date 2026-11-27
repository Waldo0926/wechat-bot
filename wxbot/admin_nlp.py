"""Admin-only natural-language command & help parser (rules first, optional LLM fallback).

NEVER called for non-admin users. Read-only queries and help questions answer directly; every
mutating intent (edit/append/trim/delete Q&A, mute/block/unblock, update welcome, reply to pending)
returns a confirmation proposal so the owner confirms with "1" before anything is written.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import aiohttp

from . import config, llm
from .kb import KB

log = logging.getLogger(__name__)

READ_CMDS = {"待答", "黑名单", "统计", "看", "查", "列表", "未命中", "同义词", "关注语", "管理员", "管理", "建议"}
WRITE_CMDS = {"答", "忽略", "不转", "拉黑", "解除", "关注语", "同义词", "也问", "不问", "删文", "删数据", "采纳", "驳回"}

TOPIC_HELP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"拉黑|屏蔽|不理|不转|黑名单|解封|解除|取消拉黑"),
     "屏蔽 / 不转人工命令：\n"
     "· 不转 编号 —— 机器人能答的照常答，答不上来不再转给你，也不再提人工\n"
     "· 拉黑 编号 —— 彻底忽略此人的所有消息，机器人完全不回复（私聊和群聊联动）\n"
     "· 黑名单 —— 查看当前名单\n"
     "· 解除 序号（或 解除 #待答编号）—— 恢复正常服务"),
    (re.compile(r"删(除|掉)?(问答|知识)?|删文|删数据"),
     "删除相关命令：\n"
     "· 删 编号 —— 删除一组问答（也可以直接说「把 #12 删掉」）\n"
     "· 删文 编号 —— 移除一篇收录的文章\n"
     "· 删数据 编号 —— 删除待答 #编号 提问人的所有记录\n"
     "· 不问 编号 问法 —— 去掉某组问答里的某一种问法"),
    (re.compile(r"(改|修改|编辑|补充|追加|去掉|替换).{0,6}(答案|问答|知识|内容|链接)"),
     "修改 / 补充问答：\n"
     "· 改 编号 新答案 [| 链接] —— 整条替换答案\n"
     "· 也问 编号 另一种问法 —— 给问答增加同义问法\n"
     "· 不问 编号 问法 —— 去掉一种问法\n"
     "· 也可以直接说「给 #12 补充 xxx」「把 #12 里的旧链接删掉」，确认后生效，改错回「撤销」"),
    (re.compile(r"(新增|添加|教|记).{0,6}(问答|知识|一条)"),
     "新增问答：\n"
     "· 教 问题 | 答案 [| 链接]\n"
     "· 或者直接发一句话：「问题？答案」「标题：内容」或完整陈述，机器人会自动记下，记错回「撤销」"),
    (re.compile(r"待答|忽略|跳过|回复(问题|待答|用户)"),
     "处理待答问题：\n"
     "· 待答 —— 查看所有没答上来的问题和编号\n"
     "· 答 编号 答案 [| 链接]（或直接发「编号 答案」）—— 回复提问人并记住这组问答\n"
     "· 忽略 编号（支持多个或范围：忽略 12-20、忽略 全部）—— 跳过待答"),
    (re.compile(r"同义词"),
     "同义词命令：\n"
     "· 同义词 —— 查看现有同义词\n"
     "· 同义词 签证=visa=EMGS —— 把几个词视为同一个词\n"
     "· 同义词 删 visa —— 移除一个词"),
    (re.compile(r"关注语|欢迎语"),
     "关注语命令：\n"
     "· 关注语 —— 查看当前公众号关注自动回复\n"
     "· 关注语 新内容 —— 更新关注语"),
    (re.compile(r"管理员|配对"),
     "管理员命令：\n"
     "· 管理员 —— 查看当前管理员\n"
     "· 管理员 配对 —— 生成一个 10 分钟有效的一次性配对码\n"
     "· 管理员 删 序号 —— 删除配对加入的管理员"),
    (re.compile(r"未命中|统计|查|试|列表|收录"),
     "查看与调试命令：\n"
     "· 列表 [页码] / 看 编号 —— 浏览或查看问答详情\n"
     "· 查 关键词 / 试 问题 —— 看知识库匹配分数或模拟完整回答\n"
     "· 未命中 [天数] / 统计 —— 查看近期未答上的问题和使用统计\n"
     "· 收录 公众号文章链接（或直接发链接）—— 收录马莫百科文章"),
]

_ASK_HELP_GENERAL = re.compile(
    r"(有哪些|有什么|忘了|忘记|看看|查看|给我看|发一下|发我).{0,4}(指令|命令|功能|用法)"
    r"|(指令|命令)(有哪些|有什么|列表|大全|怎么用|是什么)"
    r"|^(怎么管理|管理怎么用|管理指令|管理命令|指令|命令|怎么用|机器人怎么用|你能帮我管理什么|忘记怎么用了|忘了怎么用)[?？吗呢呀啊]*$"
)
_ASK_HELP_HOW = re.compile(r"(怎么|如何|咋|忘了怎么|忘记怎么).{0,12}(拉黑|屏蔽|不理|不转|黑名单|解封|解除|取消拉黑|"
                           r"删问答|删掉问答|删除问答|删文|删数据|改答案|修改答案|改问答|补充答案|加问答|新增问答|教机器人|"
                           r"加问法|加同义词|同义词|关注语|欢迎语|看待答|忽略待答|回待答|回复待答|加管理员|配对|未命中|统计|收录)")

_SHOW_PENDING = re.compile(r"^(看看|查看|查一下|列出|有哪些|还有哪些|还有多少|帮我看下?)待答[吗呢?？]*$")
_SHOW_PROPOSALS = re.compile(r"^(看看|查看|查一下|列出|有哪些|还有哪些|帮我看下?)(优化)?建议[吗呢?？]*$")
_APPROVE_PROP = re.compile(r"^(?:全部采纳|全部同意|同意全部|采纳所有)$|^(?:同意|通过|接受)\s*(?:建议\s*)?([Pp#]?\d+|全部)$")
_REJECT_PROP = re.compile(r"^(?:全部驳回|全部拒绝|拒绝全部|驳回所有)$|^(?:拒绝|不要)\s*(?:建议\s*)?([Pp#]?\d+|全部)$")
_SHOW_BLACKLIST = re.compile(r"^(看看|查看|查一下|列出|有哪些|帮我看下?)?(黑名单|屏蔽列表)[里中有哪些人吗呢?？]*$|^(我)?(拉黑|屏蔽|不转)了(谁|哪些人)[?？吗呢]*$")
_SHOW_STATS = re.compile(r"^(看看|查看|查一下|帮我看下?)(统计|数据|使用情况)[?？吗呢]*$")
_SHOW_SYNONYMS = re.compile(r"^(看看|查看|查一下|有哪些)(同义词)[?？吗呢]*$")
_SHOW_WELCOME = re.compile(r"^(看看|查看|查一下|当前)(关注语|欢迎语)(是什么)?[?？吗呢]*$")
_SHOW_QA = re.compile(r"^(?:看看|查看|看下|看一下|查一下)?(?:第\s*|#)(\d+)\s*(?:条|号)?(?:问答|答案)?(?:是什么|的内容)?[?？吗呢]*$")

_DEL_QA = re.compile(r"^(?:帮我)?(?:把|将)?\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答|这条问答|这组问答)?\s*(?:删掉|删除|删了|移除掉?)$"
                     r"|^(?:帮我)?(?:删掉|删除|删了)\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答)?$")
_APPEND_QA = re.compile(r"^(?:帮我)?(?:给|在|往)?\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答|答案)?(?:后面)?\s*(?:补充|追加|加上|补一句|加一句)[：:\s]*(.+)$", re.S)
_UPDATE_QA = re.compile(r"^(?:帮我)?(?:把|将)\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答|答案)?(?:的答案)?\s*(?:改成|改为|换成|修改成|修改为)[：:\s]*(.+)$", re.S)
_MUTE_ID = re.compile(r"^(?:帮我)?(?:把)?\s*(?:待答\s*)?#?(\d+)\s*(?:号|那个人|这位|这个用户|用户)?\s*(?:彻底)?(?:拉黑|屏蔽|不理|以后别理了?|别理了?)$")
_NO_FWD_ID = re.compile(r"^(?:帮我)?(?:把)?\s*(?:待答\s*)?#?(\d+)\s*(?:号|那个人|这位|这个用户|用户)?\s*(?:设为不转|不转给我|以后别转给我了?|别转给我了?|不要转给我)$")
_UNBLOCK_ID = re.compile(r"^(?:帮我)?(?:把)?(?:黑名单)?(?:里)?(?:第\s*)?(#?\d+)\s*(?:个|条|位|号)?\s*(?:解封|解除|取消拉黑|放出来|恢复正常)$")

# Used to decide whether to invoke the optional admin LLM. Must stay narrow enough that normal
# student questions (which the owner often sends to test the bot) go straight to Brain.answer().
_ADMIN_SIGNAL = re.compile(
    r"指令|命令|黑名单|屏蔽列表|拉黑|屏蔽|解封|解除|取消拉黑|不转给我|别转给我|别理他|别理这|待答|关注语|欢迎语|同义词|管理员|"
    r"知识库|问答|删掉|删除|去掉|移除|改成|改为|换成|修改成|修改为|补充一句|补一句|加一句|追加|跳过|忽略|"
    r"#\d+|第\s*\d+\s*条"
)


def rule_intent(text: str) -> dict[str, Any] | None:
    """Fast, model-free intent recognition for common admin questions and shorthand requests."""
    s = text.strip()
    if not s:
        return None
    if _ASK_HELP_GENERAL.search(s):
        return {"action": "help", "topic": "all"}
    if _ASK_HELP_HOW.search(s):
        for pat, body in TOPIC_HELP:
            if pat.search(s):
                return {"action": "help", "reply": body + "\n\n发「管理」可看完整命令列表。"}
        return {"action": "help", "topic": "all"}

    if _SHOW_PENDING.match(s):
        return {"action": "run", "cmd": "待答", "rest": ""}
    if _SHOW_PROPOSALS.match(s):
        return {"action": "run", "cmd": "建议", "rest": ""}
    m = _APPROVE_PROP.match(s)
    if m:
        arg = m.group(1) or "全部"
        return {"action": "confirm_cmd", "cmd": "采纳", "rest": arg, "summary": f"采纳优化建议 {arg}"}
    m = _REJECT_PROP.match(s)
    if m:
        arg = m.group(1) or "全部"
        return {"action": "confirm_cmd", "cmd": "驳回", "rest": arg, "summary": f"驳回优化建议 {arg}"}
    if _SHOW_BLACKLIST.match(s):
        return {"action": "run", "cmd": "黑名单", "rest": ""}
    if _SHOW_STATS.match(s):
        return {"action": "run", "cmd": "统计", "rest": ""}
    if _SHOW_SYNONYMS.match(s):
        return {"action": "run", "cmd": "同义词", "rest": ""}
    if _SHOW_WELCOME.match(s):
        return {"action": "run", "cmd": "关注语", "rest": ""}
    m = _SHOW_QA.match(s)
    if m:
        return {"action": "run", "cmd": "看", "rest": m.group(1)}

    m = _DEL_QA.match(s)
    if m:
        return {"action": "confirm_delete_qa", "id": int(m.group(1) or m.group(2))}
    m = _APPEND_QA.match(s)
    if m and m.group(2).strip():
        return {"action": "confirm_append_qa", "id": int(m.group(1)), "addition": m.group(2).strip()}
    m = _UPDATE_QA.match(s)
    if m and m.group(2).strip():
        return {"action": "confirm_update_qa", "id": int(m.group(1)), "answer": m.group(2).strip(), "url": None}
    m = _MUTE_ID.match(s)
    if m:
        pid = m.group(1)
        return {"action": "confirm_cmd", "cmd": "拉黑", "rest": pid, "summary": f"彻底拉黑待答 #{pid} 的提问人"}
    m = _NO_FWD_ID.match(s)
    if m:
        pid = m.group(1)
        return {"action": "confirm_cmd", "cmd": "不转", "rest": pid, "summary": f"将待答 #{pid} 的提问人设为「不转人工」"}
    m = _UNBLOCK_ID.match(s)
    if m:
        arg = m.group(1)
        return {"action": "confirm_cmd", "cmd": "解除", "rest": arg, "summary": f"解除 {arg} 的屏蔽/不转限制"}
    return None


def looks_like_admin_request(text: str) -> bool:
    return bool(_ADMIN_SIGNAL.search(text))


def llm_configured() -> bool:
    return config.ADMIN_NLP and bool(config.ADMIN_LLM_KEY or config.LLM_KEY)


def _admin_llm_opts() -> dict[str, Any]:
    """Use WXBOT_ADMIN_LLM_* if set, otherwise share WXBOT_LLM_*."""
    use_override = bool(config.ADMIN_LLM_KEY or config.ADMIN_LLM_BASE or config.ADMIN_LLM_MODEL)
    extra: dict[str, Any] | None = None
    if config.ADMIN_LLM_EXTRA:
        try:
            extra = json.loads(config.ADMIN_LLM_EXTRA)
        except ValueError:
            extra = {}
    elif use_override:
        extra = {}
    return {
        "base": config.ADMIN_LLM_BASE or config.LLM_BASE,
        "key": config.ADMIN_LLM_KEY or config.LLM_KEY,
        "model": config.ADMIN_LLM_MODEL or config.LLM_MODEL,
        "extra": extra,
        "timeout": config.ADMIN_LLM_TIMEOUT,
    }


def _context_snapshot(kb: KB, text: str) -> str:
    """Compact snapshot of the KB rows relevant to the owner's natural-language request."""
    qa_ids: list[int] = []
    for n in re.findall(r"#?(\d+)", text):
        i = int(n)
        if kb.get_qa(i) and i not in qa_ids:
            qa_ids.append(i)
    for m in kb.match_qa(text, limit=5):
        if m.id not in qa_ids:
            qa_ids.append(m.id)
    qas = []
    for i in qa_ids[:6]:
        row = kb.get_qa(i)
        if row:
            qas.append({"id": i, "phrases": kb.phrases(i)[:3], "answer": row["answer"], "url": row["url"]})
    pendings = [
        {"id": r["id"], "question": r["question"].replace("\n", " / ")[:80]}
        for r in kb.open_pending(10)
    ]
    rules = [
        {"index": i, "mode": r["mode"], "sample": r["sample"] or ""}
        for i, r in enumerate(kb.list_user_rules(), 1)
    ]
    return json.dumps({"matched_qa": qas, "open_pending": pendings, "blacklist": rules}, ensure_ascii=False)


_SYSTEM = """你是马莫百科微信机器人的【管理员意图解析器】，只服务管理员本人，把管理员随口说的话翻译成严格的一个 JSON 对象。
绝对不要输出 JSON 以外的任何文字，不要加 Markdown 代码块。

你可以返回的 JSON 格式只有以下 7 种：
1. 管理员在问怎么用机器人/忘了指令：
   {"action": "help", "reply": "简短中文说明，给出对应命令和例子"}
2. 管理员想做只读查询（cmd 只能是 待答/黑名单/统计/看/查/列表/未命中/同义词/关注语/管理员）：
   {"action": "run", "cmd": "看", "rest": "12"}
3. 管理员想修改、补充、删减某条已有问答的内容（必须基于上下文里 matched_qa 的原答案，生成改后的完整 answer；url 不改就填 null）：
   {"action": "confirm_update_qa", "id": 12, "answer": "修改后的完整答案", "url": null}
4. 管理员想删除某条已有问答：
   {"action": "confirm_delete_qa", "id": 12}
5. 管理员想新增一条问答：
   {"action": "confirm_add_qa", "question": "问题", "answer": "答案", "url": null}
6. 管理员想执行其他写命令（cmd 只能是 答/忽略/不转/拉黑/解除/关注语/同义词/也问/不问/删文/删数据）：
   {"action": "confirm_cmd", "cmd": "拉黑", "rest": "42", "summary": "一句简短中文说明要做什么"}
7. 如果这句话其实只是普通学生提问（比如测试「FIT2102 有期末考试吗」），或者信息不足无法判断，返回：
   {"action": "pass"}

规则：
- 只引用上下文里真实存在的 id，绝不要编造编号。如果找不到对应问答，用 {"action": "help", "reply": "没找到对应的问答，可以发「查 关键词」确认编号"}。
- 局部删减/修改某条问答时，保留原答案里没要求改动的部分。
"""


def _extract_json(raw: str) -> dict[str, Any] | None:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _validate(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if not data:
        return None
    act = data.get("action")
    if act == "pass":
        return None
    if act == "help" and isinstance(data.get("reply"), str) and data["reply"].strip():
        return {"action": "help", "reply": data["reply"].strip()}
    if act == "run" and data.get("cmd") in READ_CMDS:
        return {"action": "run", "cmd": data["cmd"], "rest": str(data.get("rest") or "").strip()}
    if act == "confirm_delete_qa" and isinstance(data.get("id"), int):
        return {"action": "confirm_delete_qa", "id": data["id"]}
    if act == "confirm_update_qa" and isinstance(data.get("id"), int) and isinstance(data.get("answer"), str) and data["answer"].strip():
        url = data.get("url")
        return {"action": "confirm_update_qa", "id": data["id"], "answer": data["answer"].strip(),
                "url": str(url).strip() if isinstance(url, str) and url.strip() else None}
    if (act == "confirm_add_qa" and isinstance(data.get("question"), str) and data["question"].strip()
            and isinstance(data.get("answer"), str) and data["answer"].strip()):
        url = data.get("url")
        return {"action": "confirm_add_qa", "question": data["question"].strip(), "answer": data["answer"].strip(),
                "url": str(url).strip() if isinstance(url, str) and url.strip() else None}
    if act == "confirm_cmd" and data.get("cmd") in WRITE_CMDS and isinstance(data.get("rest"), str):
        summary = str(data.get("summary") or f"{data['cmd']} {data['rest']}").strip()
        return {"action": "confirm_cmd", "cmd": data["cmd"], "rest": data["rest"].strip(), "summary": summary}
    return None


async def llm_intent(http: aiohttp.ClientSession | None, kb: KB, text: str) -> dict[str, Any] | None:
    """Optional LLM fallback for flexible admin phrasings (partial edits, fuzzy deletes, etc.)."""
    if not http or not llm_configured() or not looks_like_admin_request(text):
        return None
    opts = _admin_llm_opts()
    ctx = _context_snapshot(kb, text)
    messages = [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": f"当前知识库片段：\n{ctx}\n\n管理员说：{text}"},
    ]
    try:
        res = await llm.chat(http, messages, max_tokens=500, **opts)
    except Exception as exc:
        log.info("admin_nlp llm skipped: %s", exc)
        return None
    return _validate(_extract_json(res.text))
