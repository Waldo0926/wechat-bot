"""Admin-only natural-language command, help, and smart knowledge-intake parser.

NEVER called for non-admin users. Read-only queries and help questions answer directly; every
mutating intent (edit/append/trim/delete Q&A, update phrasings, smartly merge/add knowledge notes,
mute/block/unblock, update welcome, reply to pending) returns a preview proposal so the owner
confirms with "1" (or "2" for alternative) before anything is written.
"""
from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING, Any

import aiohttp

from . import config, llm
from .kb import KB

if TYPE_CHECKING:
    from .rag import Rag

log = logging.getLogger(__name__)

READ_CMDS = {"待答", "黑名单", "统计", "看", "查", "列表", "未命中", "同义词", "关注语", "管理员", "管理", "建议", "历史"}
WRITE_CMDS = {"答", "忽略", "不转", "拉黑", "解除", "关注语", "同义词", "也问", "不问", "删文", "删数据", "采纳", "驳回", "回滚", "复查"}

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
    (re.compile(r"(改|修改|编辑|补充|追加|去掉|替换).{0,6}(答案|问答|知识|内容|链接|问法|触发词)"),
     "修改 / 补充问答与问法：\n"
     "· 改 编号 新答案 [| 链接] —— 整条替换答案（注意：改 用来改答案，不是改问法）\n"
     "· 也问 编号 另一种问法 —— 给问答增加触发问法\n"
     "· 不问 编号 问法 —— 去掉一种问法\n"
     "· 也可以直接说「给 #12 补充 xxx」「把 #12 的问法改成 xxx」，确认后生效，改错回「撤销」"),
    (re.compile(r"(新增|添加|教|记).{0,6}(问答|知识|一条)"),
     "新增问答：\n"
     "· 教 问题 | 答案 [| 链接]\n"
     "· 或者直接发一段话，我会自动找相关的旧问答看是补充还是新增，并帮你整理问法，确认后再存"),
    (re.compile(r"待答|忽略|跳过|回复(问题|待答|用户)"),
     "处理待答问题：\n"
     "· 待答 —— 查看所有没答上来的问题和编号\n"
     "· 答 编号 答案 [| 链接]（或直接发「编号 答案」）—— 回复提问人并记住这组问答\n"
     "· 忽略 编号（支持多个或范围：忽略 12-20、忽略 全部）—— 跳过待答"),
    (re.compile(r"同义词"),
     "同义词命令：\n"
     "· 同义词 —— 查看现有同义词\n"
     "· 同义词 签证=visa=EMGS —— 把几个词视为同一个词（不是按编号加问法，加问法用「也问 编号 问法」）\n"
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
    (re.compile(r"未命中|统计|查|试|列表|收录|建议|采纳|驳回"),
     "查看与调试命令：\n"
     "· 列表 [页码] / 看 编号 —— 浏览或查看问答详情\n"
     "· 查 关键词 / 试 问题 —— 看知识库匹配分数或模拟完整回答\n"
     "· 建议 / 采纳 P编号 / 驳回 P编号 —— 查看并处理优化建议\n"
     "· 未命中 [天数] / 统计 —— 查看近期未答上的问题和使用统计\n"
     "· 收录 公众号文章链接（或直接发链接）—— 收录马莫百科文章"),
]

_ASK_HELP_GENERAL = re.compile(
    r"(有哪些|有什么|忘了|忘记|看看|查看|给我看|发一下|发我).{0,4}(指令|命令|功能|用法)"
    r"|(指令|命令)(有哪些|有什么|列表|大全|怎么用|是什么)"
    r"|^(怎么管理|管理怎么用|管理指令|管理命令|指令|命令|怎么用|机器人怎么用|你能帮我管理什么|忘记怎么用了|忘了怎么用)[?？吗呢呀啊]*$"
)
_ASK_HELP_HOW = re.compile(r"(怎么|如何|咋|忘了怎么|忘记怎么).{0,12}(拉黑|屏蔽|不理|不转|黑名单|解封|解除|取消拉黑|"
                           r"删问答|删掉问答|删除问答|删文|删数据|改答案|修改答案|改问答|改问法|改触发词|补充答案|加问答|新增问答|教机器人|"
                           r"加问法|加同义词|同义词|关注语|欢迎语|看待答|忽略待答|回待答|回复待答|加管理员|配对|未命中|统计|收录)")

_SHOW_PENDING = re.compile(r"^(看看|查看|查一下|列出|有哪些|还有哪些|还有多少|帮我看下?)待答[吗呢?？]*$")
_SHOW_PROPOSALS = re.compile(r"^(看看|查看|查一下|列出|有哪些|还有哪些|帮我看下?)(优化)?建议[吗呢?？]*$")
_APPROVE_PROP = re.compile(r"^(?:全部采纳|全部同意|同意全部|采纳所有)$|^(?:同意|通过|接受)\s*(?:建议\s*)?([Pp#]?\d+|全部)$")
_REJECT_PROP = re.compile(r"^(?:全部驳回|全部拒绝|拒绝全部|驳回所有)$|^(?:拒绝|不要)\s*(?:建议\s*)?([Pp#]?\d+|全部)$")
_SHOW_BLACKLIST = re.compile(r"^(看看|查看|查一下|列出|有哪些|帮我看下?)?(黑名单|屏蔽列表)[里中有哪些人吗呢?？]*$|^(我)?(拉黑|屏蔽|不转)了(谁|哪些人)[?？吗呢]*$")
_SHOW_STATS = re.compile(r"^(看看|查看|查一下|帮我看下?)(统计|数据|使用情况)[?？吗呢]*$")
_SHOW_SYNONYMS = re.compile(r"^(看看|查看|查一下|有哪些)(同义词)[?？吗呢]*$")
_SHOW_WELCOME = re.compile(r"^(看看|查看|查一下|当前)(关注语|欢迎语)(是什么)?[?？吗呢]*$")
# 「#12 的历史」「看看 12 号的旧版本」: the old versions kept in qa_revision.
_SHOW_HISTORY = re.compile(r"^(?:看看|查看|看下|看一下|查一下)?(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答)?\s*的?(?:历史|旧版本|改动记录|修改记录)[?？吗呢]*$")
_ROLLBACK = re.compile(r"^(?:帮我)?(?:把|将)?\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答)?\s*(?:回滚|换回(?:上一版|原来的|之前的)|恢复(?:成)?(?:上一版|原来的|之前的))$")
_SHOW_QA = re.compile(r"^(?:看看|查看|看下|看一下|查一下)?(?:第\s*|#)(\d+)\s*(?:条|号)?(?:问答|答案)?(?:是什么|的内容)?[?？吗呢]*$")

_DEL_QA = re.compile(r"^(?:帮我)?(?:把|将)?\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答|这条问答|这组问答)?\s*(?:删掉|删除|删了|移除掉?)$"
                     r"|^(?:帮我)?(?:删掉|删除|删了)\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答)?$")
_APPEND_QA = re.compile(r"^(?:帮我)?(?:给|在|往)?\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答|答案)?(?:后面)?\s*(?:补充|追加|加上|补一句|加一句)[：:\s]*(.+)$", re.S)
_UPDATE_QA = re.compile(r"^(?:帮我)?(?:把|将)\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:问答|答案)?(?:的答案)?\s*(?:改成|改为|换成|修改成|修改为)[：:\s]*(.+)$", re.S)
_SET_PHRASE = re.compile(r"^(?:帮我)?(?:把|将)\s*(?:第\s*|#)?(\d+)\s*(?:条|号)?(?:的)?(?:问法|触发词|问题)\s*(?:改成|改为|换成|修改成|设为)[：:\s]*(.+)$", re.S)
_MUTE_ID = re.compile(r"^(?:帮我)?(?:把)?\s*(?:待答\s*)?#?(\d+)\s*(?:号|那个人|这位|这个用户|用户)?\s*(?:彻底)?(?:拉黑|屏蔽|不理|以后别理了?|别理了?)$")
_NO_FWD_ID = re.compile(r"^(?:帮我)?(?:把)?\s*(?:待答\s*)?#?(\d+)\s*(?:号|那个人|这位|这个用户|用户)?\s*(?:设为不转|不转给我|以后别转给我了?|别转给我了?|不要转给我)$")
_UNBLOCK_ID = re.compile(r"^(?:帮我)?(?:把)?(?:黑名单)?(?:里)?(?:第\s*)?(#?\d+)\s*(?:个|条|位|号)?\s*(?:解封|解除|取消拉黑|放出来|恢复正常)$")

# Used to decide whether to invoke the optional admin LLM. Must stay narrow enough that normal
# student questions (which the owner often sends to test the bot) go straight to Brain.answer().
_ADMIN_SIGNAL = re.compile(
    r"指令|命令|黑名单|屏蔽列表|拉黑|屏蔽|解封|解除|取消拉黑|不转给我|别转给我|别理他|别理这|待答|关注语|欢迎语|同义词|管理员|"
    r"知识库|问答|触发词|问法|补充问法|优化建议|删掉|删除|去掉|移除|改成|改为|换成|修改成|修改为|补充一句|补一句|加一句|追加|跳过|忽略|"
    r"#\d+|第\s*\d+\s*条|\bP\d+\b"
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
    m = _SHOW_HISTORY.match(s)
    if m:
        return {"action": "run", "cmd": "历史", "rest": m.group(1)}
    m = _ROLLBACK.match(s)
    if m:
        return {"action": "confirm_cmd", "cmd": "回滚", "rest": m.group(1),
                "summary": f"把 #{m.group(1)} 换回上一个旧版本"}
    m = _SHOW_QA.match(s)
    if m:
        return {"action": "run", "cmd": "看", "rest": m.group(1)}

    m = _SET_PHRASE.match(s)
    if m and m.group(2).strip():
        phrases = [p.strip() for p in re.split(r"[/／、，,\n]+", m.group(2)) if p.strip()]
        if phrases:
            return {"action": "confirm_set_phrases", "id": int(m.group(1)), "phrases": phrases, "replace": True}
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


def looks_like_admin_request(text: str, quoted: str = "") -> bool:
    return bool(_ADMIN_SIGNAL.search(text) or re.search(r"#\d+|P\d+|记住了 #\d+", quoted or ""))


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


def _collect_qa_ids(kb: KB, text: str, quoted: str = "", rag_inst: Rag | None = None) -> list[int]:
    """Gather candidate existing Q&A ids from explicit #ids, P-proposals, phrasing match, full-text answer
    match, and (when available) semantic RAG search over Q&A chunks."""
    qa_ids: list[int] = []

    def add(i: int) -> None:
        if i not in qa_ids and kb.get_qa(i):
            qa_ids.append(i)

    combined = f"{text}\n{quoted}".strip()
    for n in re.findall(r"#(\d+)", combined):
        add(int(n))
    for n in re.findall(r"\b[Pp](\d+)\b", combined):
        p = kb.get_proposal(int(n))
        if p:
            add(p["qa_id"])
            if p["other_qa_id"]:
                add(p["other_qa_id"])
    for n in re.findall(r"(?:^|\D)(\d{1,5})(?:\D|$)", text):
        add(int(n))
    for m in kb.match_qa(text, limit=5):
        add(m.id)
    for i in kb.search_qa_full(text, limit=5):
        add(i)
    if rag_inst is not None:
        try:
            for h in rag_inst.retriever.search(text, limit=5, sources=("qa",)):
                if h.ref_id.isdigit():
                    add(int(h.ref_id))
        except Exception:
            pass
    return qa_ids[:8]


def _context_snapshot(kb: KB, text: str, quoted: str = "", rag_inst: Rag | None = None) -> str:
    """Compact snapshot of the KB rows relevant to the owner's natural-language request."""
    qas = []
    for i in _collect_qa_ids(kb, text, quoted, rag_inst):
        row = kb.get_qa(i)
        if row:
            qas.append({"id": i, "phrases": kb.phrases(i)[:5], "answer": row["answer"], "url": row["url"]})
    pendings = [
        {"id": r["id"], "question": r["question"].replace("\n", " / ")[:80]}
        for r in kb.open_pending(10)
    ]
    proposals = [
        {"id": f"P{r['id']}", "kind": r["kind"], "qa_id": r["qa_id"], "reason": r["reason"][:100]}
        for r in kb.open_proposals(10)
    ]
    rules = [
        {"index": i, "mode": r["mode"], "sample": r["sample"] or ""}
        for i, r in enumerate(kb.list_user_rules(), 1)
    ]
    return json.dumps({
        "matched_qa": qas,
        "open_proposals": proposals,
        "open_pending": pendings,
        "blacklist": rules,
    }, ensure_ascii=False)


_REAL_CMDS_SPEC = (
    "本机器人真实存在的管理命令（绝对禁止编造不存在的命令格式，比如绝没有「同义词 编号 xxx」或「改 编号 触发词 xxx」）：\n"
    "- 教 问题 | 答案 [| 链接] —— 新增问答\n"
    "- 也问 编号 另一种问法 —— 给已有问答增加触发问法\n"
    "- 不问 编号 问法 —— 删除已有问答的某一种问法\n"
    "- 改 编号 新答案 [| 链接] —— 替换答案正文（注意：改 永远改的是答案，不是问法！）\n"
    "- 删 编号 / 看 编号 —— 删除 / 查看问答\n"
    "- 同义词 词1=词2 —— 添加全局同义词（不带编号）\n"
    "- 建议 / 采纳 P编号 / 驳回 P编号 —— 查看或处理优化建议\n"
    "- 不转 编号 / 拉黑 编号 / 黑名单 / 解除 序号 —— 按用户屏蔽\n"
    "- 待答 / 答 编号 答案 / 忽略 编号 —— 处理待答"
)

_SYSTEM = f"""你是马莫百科微信机器人的【管理员意图解析器】，只服务管理员本人，把管理员随口说的话翻译成严格的一个 JSON 对象。
绝对不要输出 JSON 以外的任何文字，不要加 Markdown 代码块。

{_REAL_CMDS_SPEC}

你可以返回的 JSON 格式只有以下 8 种：
1. 管理员在问怎么用机器人/忘了指令（reply 只能提及上面真实存在的命令，绝不能编造命令）：
   {{"action": "help", "reply": "简短中文说明"}}
2. 管理员想做只读查询（cmd 只能是 待答/黑名单/统计/看/查/列表/未命中/同义词/关注语/管理员/建议）：
   {{"action": "run", "cmd": "看", "rest": "12"}}
3. 管理员想修改、补充、删减某条已有问答的答案（必须基于 matched_qa 的原答案生成融合后的完整 answer；url 不改填 null；如果顺带值得补充触发问法可填 add_phrases 数组，并给 alt_phrases 供另存新问答备用）：
   {{"action": "confirm_update_qa", "id": 12, "answer": "修改或补充后的完整答案", "add_phrases": ["问法1"], "alt_phrases": ["新问答主问法", "新问答问法2"], "url": null}}
4. 管理员想修改或补充某条已有问答的触发问法/问题（例如「为什么 #116 是这样问呢，应该提到 i-Kad 就回复」「把 #116 的问法改成…」）：
   {{"action": "confirm_set_phrases", "id": 116, "phrases": ["怎么续 i-Kad", "i-Kad 续签", "i-Kad 过期会怎样"], "replace": true}}
   （replace=true 表示替换全部问法，replace=false 表示在原有问法后追加）
5. 管理员想删除某条已有问答：
   {{"action": "confirm_delete_qa", "id": 12}}
6. 管理员想新增一条全新问答（phrases 必须是 2-4 条自然、简短的学生常见问法，绝对不要截断答案前几个字当问题；如果 matched_qa 里有相近的旧问答可填 related_id）：
   {{"action": "confirm_add_qa", "phrases": ["非一年签证怎么续 i-Kad", "i-Kad 怎么续签", "i-Kad 过期会怎样"], "answer": "完整答案", "url": null, "related_id": null}}
7. 管理员想执行其他写命令（cmd 只能是 答/忽略/不转/拉黑/解除/关注语/同义词/也问/不问/删文/删数据/采纳/驳回）：
   {{"action": "confirm_cmd", "cmd": "拉黑", "rest": "42", "summary": "一句简短中文说明要做什么"}}
8. 如果这句话其实只是普通学生提问（比如管理员在测试「FIT2102 有期末考试吗」），返回：
   {{"action": "pass"}}

关键规则：
- 只引用上下文 matched_qa / open_proposals / open_pending 里真实存在的 id，绝不要编造编号。
- 当管理员发来一段补充信息（比如提到 P1、续签、i-Kad 等）且 matched_qa 里已有同一主题的问答（如 #11「签证怎么续签」）时，优先返回 confirm_update_qa 把新信息融合进旧问答并加上新触发问法，不要盲目当成全新问答。
- 当管理员问「为什么 #N 是这样问的，应该提到 X 就回复」时，不要只口头回答，直接返回 confirm_set_phrases 帮他把问法改好等他回 1 确认！
"""

_NOTE_SYSTEM = """你是马莫百科微信机器人的【知识整理助手】，只服务管理员本人。
管理员刚随手发来一段知识/补充说明。请你对照上下文里现有的 matched_qa 和 open_proposals，判断这条内容应该怎么处理，并只返回一个 JSON 对象（不要任何解释或 Markdown）：

优先原则：
1. 如果管理员说的内容**属于某个已有问答（matched_qa）同一主题的补充、细节或修正**（比如已有 #11「签证怎么续签」，管理员发了关于续签包含 i-Kad 或续 i-Kad 流程的补充），返回：
   {"action": "confirm_update_qa", "id": 11, "answer": "把原答案和管理员的新内容自然整合后的完整答案（保留原答案里有价值的信息，不要丢）", "add_phrases": ["学生会怎么问这件事1", "问法2"], "alt_phrases": ["如果另存新问答时的主问法", "问法2"], "url": null}
2. 如果管理员说的内容**是一个独立的新知识点**，返回：
   {"action": "confirm_add_qa", "phrases": ["自然简短的学生问法1", "问法2", "问法3"], "answer": "管理员发的完整知识内容（去掉多余前缀如 P1 补充问法等，保留全部干货）", "url": null, "related_id": 相近旧问答id或null}
   （严禁直接截断答案前十几个字当问法！问法必须是学生真会打出来的问题，比如「非一年签证怎么续 i-Kad」「i-Kad 过期没续会怎样」）
3. 如果这句话不是知识（只是问句在测试机器人），返回：{"action": "pass"}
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


def _clean_phrases(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(str(x).strip() for x in raw if isinstance(x, str) and x.strip()))[:5]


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
    if act == "confirm_set_phrases" and isinstance(data.get("id"), int):
        phrases = _clean_phrases(data.get("phrases"))
        if phrases:
            return {"action": "confirm_set_phrases", "id": data["id"], "phrases": phrases,
                    "replace": bool(data.get("replace", True))}
    if act == "confirm_update_qa" and isinstance(data.get("id"), int) and isinstance(data.get("answer"), str) and data["answer"].strip():
        url = data.get("url")
        return {
            "action": "confirm_update_qa",
            "id": data["id"],
            "answer": data["answer"].strip(),
            "add_phrases": _clean_phrases(data.get("add_phrases")),
            "alt_phrases": _clean_phrases(data.get("alt_phrases")),
            "url": str(url).strip() if isinstance(url, str) and url.strip() else None,
        }
    if act == "confirm_add_qa" and isinstance(data.get("answer"), str) and data["answer"].strip():
        phrases = _clean_phrases(data.get("phrases"))
        if not phrases and isinstance(data.get("question"), str) and data["question"].strip():
            phrases = [data["question"].strip()]
        if phrases:
            url = data.get("url")
            rel = data.get("related_id")
            return {
                "action": "confirm_add_qa",
                "question": phrases[0],
                "phrases": phrases,
                "answer": data["answer"].strip(),
                "url": str(url).strip() if isinstance(url, str) and url.strip() else None,
                "related_id": rel if isinstance(rel, int) else None,
            }
    if act == "confirm_cmd" and data.get("cmd") in WRITE_CMDS and isinstance(data.get("rest"), str):
        summary = str(data.get("summary") or f"{data['cmd']} {data['rest']}").strip()
        return {"action": "confirm_cmd", "cmd": data["cmd"], "rest": data["rest"].strip(), "summary": summary}
    return None


async def llm_intent(http: aiohttp.ClientSession | None, kb: KB, text: str, *,
                     quoted: str = "", rag_inst: Rag | None = None) -> dict[str, Any] | None:
    """Optional LLM fallback for flexible admin phrasings (partial edits, phrase fixes, fuzzy deletes, etc.)."""
    if not http or not llm_configured() or not looks_like_admin_request(text, quoted):
        return None
    opts = _admin_llm_opts()
    ctx = _context_snapshot(kb, text, quoted, rag_inst)
    user_msg = f"当前知识库片段：\n{ctx}\n"
    if quoted:
        user_msg += f"\n管理员引用的上一条消息：{quoted[:300]}\n"
    user_msg += f"\n管理员说：{text}"
    messages = [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": user_msg}]
    try:
        res = await llm.chat(http, messages, max_tokens=600, **opts)
    except Exception as exc:
        log.info("admin_nlp llm skipped: %s", exc)
        return None
    return _validate(_extract_json(res.text))


async def analyze_owner_note(http: aiohttp.ClientSession | None, kb: KB, text: str, *,
                             quoted: str = "", rag_inst: Rag | None = None) -> dict[str, Any] | None:
    """When the owner sends a plain knowledge statement, search existing Q&As (phrasings + answers + RAG)
    and ask the LLM whether to enrich an existing Q&A or create a new one with clean student phrasings."""
    if not http or not llm_configured():
        return None
    opts = _admin_llm_opts()
    ctx = _context_snapshot(kb, text, quoted, rag_inst)
    user_msg = f"当前知识库相关条目：\n{ctx}\n"
    if quoted:
        user_msg += f"\n管理员引用的消息：{quoted[:300]}\n"
    user_msg += f"\n管理员发来的知识/补充：{text}"
    messages = [{"role": "system", "content": _NOTE_SYSTEM}, {"role": "user", "content": user_msg}]
    try:
        res = await llm.chat(http, messages, max_tokens=600, **opts)
    except Exception as exc:
        log.info("admin_nlp note analysis skipped: %s", exc)
        return None
    return _validate(_extract_json(res.text))
