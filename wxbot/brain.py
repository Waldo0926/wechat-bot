"""What the bot says. Pure logic: no WeChat I/O here, so it can be exercised from the CLI and tests."""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiohttp

from . import admin_nlp, chunks, config, crosscheck, hub, hubpost, mamo, teach, triage, websearch
from .kb import KB, Match, clear_lead, contexts, denies, person_key, squeeze, tokens, without_context
from .rag import top_note
from .retrieve import Retriever
from .tasks import spawn

if TYPE_CHECKING:
    from .rag import Rag

log = logging.getLogger(__name__)

# Monash Hub lists every 马莫百科 post by topic (选课, 签证, 交换...), which also works outside the 公众号.
MAMO_ARCHIVE = f"📚 马莫百科往期文章（按主题分类）：{config.HUB_SITE}/mamo"
GREETINGS = {"你好", "您好", "hi", "hello", "在吗", "在不在", "帮助", "help", "菜单", "你是谁", "?", "？", "嗨", "哈喽"}
_UNIT_CODE = re.compile(r"(?<![A-Za-z])([A-Za-z]{3,4})\s?-?\s?(\d{4})(?!\d)")
# Words that look like a unit prefix in front of a year: "Nov 2026", "Sem 2026", "Year 2027". Monash
# Hub checks prefixes against its database; we cannot, and a false code would make answer() ignore
# a taught Q&A ("Nov 2026 什么时候考试").
NOT_PREFIXES = {"JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "SEPT", "OCT", "NOV", "DEC",
                "JUNE", "JULY", "YEAR", "TERM", "SEM", "WEEK", "DAY", "PAGE", "ROOM", "TEL", "FAX", "CODE",
                "PIN", "WIN", "MAC", "IOS", "TOP", "FROM", "TILL", "SINCE", "INTO", "ONTO", "AND", "THE", "FOR"}


# Questions about the bot itself ("你能干什么", "你是什么大模型"): the answer is the introduction, not a
# question for the owner. Short questions only, so "你能帮我查 FIT2102 吗" still goes to the knowledge.
_YOU = r"(你|您|机器人|小助手|助手|bot)"
_ABOUT_ME = re.compile(
    _YOU + r"(都|还)?(能|会|可以)(干|做|帮|回答|答|查|问)?(些)?(什么|啥|哪些)"
    r"|" + _YOU + r"(是|叫)(谁|什么|啥|哪个)|" + _YOU + r"是(不是)?(真人|人|ai|机器人|大模型|gpt|chatgpt)"
    r"|" + _YOU + r"(有)?(什么|哪些)功能|什么(大)?模型", re.I)
# A bare "怎么用" / "能问什么" with nothing else in it is about the bot too.
_ABOUT_SHORT = re.compile(r"^(怎么用|如何使用|使用说明|能问什么|可以问什么|问什么|有什么功能|有哪些功能|功能介绍|能干嘛|能干什么)$")


# Greetings that come in pairs or with a 请问 and nothing else ("你好在吗", "老师您好，请问") still get the
# introduction instead of going to the owner as a question.
_GREETING_RUN = re.compile(r"^(?:" + "|".join(sorted(map(re.escape, GREETINGS | {
    "老师", "老师好", "学长", "学长好", "学姐", "学姐好", "同学", "打扰了", "打扰一下", "请问", "早上好", "下午好", "晚上好", "哈啰", "嗨嗨"}), key=len, reverse=True))
    + r"|[\s,，、!！.。~?？呀啊呢嘛哦])+$")


# "好的谢谢学长", "看到了", "拜拜", "没事了我去问问": the end of a conversation, not a question for the owner
# (owner, 2026-10-24: forwarding these is annoying). A thank-you gets "不客气", a goodbye "拜拜", the rest a short line.
# The misses export (wxbot/study.py, 2026-12) showed many more ways of saying it that still went to the owner:
# "好嘟感谢学长", "OK谢谢，不好意思", "非常感谢你的耐心回答", "感谢，我的问题已经解决了", "神医[强]", "[Worship]".
_THANKS = ("谢谢", "谢啦", "谢了", "多谢", "感谢", "感激不尽", "感激", "感恩", "辛苦了", "辛苦", "蟹蟹", "thanks", "thank you", "thankyou",
           "thx", "ty", "3q", "tks", "麻烦了", "麻烦你了", "麻烦您了", "神医", "大神")
_BYES = ("拜拜", "再见", "晚安", "回见", "下次见", "下次再问", "改天再问", "早点休息", "早点睡", "byebye", "bye", "886", "88",
         "good night", "night")
_ACKS = ("好的", "好滴", "好嘞", "好哒", "好吧", "好呢", "好啊", "好", "行吧", "行", "ok", "okay", "okk", "欧克", "嗯嗯", "嗯", "收到",
         "看到了", "看到啦", "看到", "知道了", "知道啦", "知道", "明白了", "明白啦", "明白", "懂了", "了解了", "了解", "可以",
         "没问题", "没事了", "没事", "不用了", "算了", "没有了", "没了", "解决了", "搞定了", "搞定", "清楚了", "原来如此",
         "这样啊", "这样", "哈哈哈", "哈哈", "666", "牛", "厉害", "太好了", "好耶", "棒", "nice", "great", "cool", "got it",
         "试试", "看看", "问问", "再说", "等等", "等你", "等回复", "等消息", "进去了", "真的", "一样", "不重要", "好嘟", "有了",
         "不客气", "不客氣", "没关系", "嘿嘿", "嘻嘻", "hhhh", "hhh", "hh")
_FILLERS = ("你", "您", "学长", "学姐", "老师", "同学", "小助手", "助手", "机器人", "大佬", "哥", "姐", "宝", "啦", "了", "呀",
            "啊", "哦", "噢", "喔", "呢", "哈", "嘿", "非常", "太", "很", "超", "真的", "那", "那就", "就", "先", "们", "我",
            "我们", "去", "再", "一下", "回复", "消息", "的", "啦啦", "so much", "very much", "much", "a lot", "lot", "you",
            "u", "all", "guys", "哇", "诶", "欸", "耶", "ww", "w", "不好意思", "确实", "都", "已经", "问题", "耐心", "回答", "解答")
_SIGN_OFF = re.compile(r"^(?:" + "|".join(sorted({re.escape(w.replace(" ", "")) for w in _THANKS + _BYES + _ACKS + _FILLERS},
                                                  key=len, reverse=True)) + r")+$")
_HELLO = re.compile(r"(你|您|大家|老师|学长|学姐|早上|上午|中午|下午|晚上)好")
_WX_EMOJI = re.compile(r"\[[^\[\]]{1,4}\]|\[[A-Za-z]{2,12}\]")   # WeChat's own emoji: "[抱拳]", "[强]", "[Worship]"
SIGN_OFF_REPLY = {"thanks": "不客气 😊 还有问题随时问我。", "bye": "拜拜 👋 有问题随时来问我。",
                  "ok": "好的 😊 还有问题随时问我。"}


def sign_off(text: str) -> str | None:
    """"thanks", "bye" or "ok" for a message that only thanks, says goodbye or acknowledges; None otherwise."""
    if len(text) > 30 or "?" in text or "？" in text:
        return None
    core = re.sub(r"[\W_]+", "", _WX_EMOJI.sub("", text.lower()))
    if not core:
        return "ok" if text.strip() else None          # only emoji: 👍, [抱拳]
    if _HELLO.search(core) or not _SIGN_OFF.match(core):
        return None
    for kind, words in (("thanks", _THANKS), ("bye", _BYES), ("ok", _ACKS)):
        if any(w.replace(" ", "") in core for w in words):
            return kind
    return None


def is_greeting(text: str) -> bool:
    low = text.lower().strip(" !！。.~?？")
    return low in GREETINGS or len(low) < 2 or bool(_GREETING_RUN.match(low))


def is_about_me(text: str) -> bool:
    low = text.lower().strip(" !！。.~?？")
    return len(low) <= 16 and not codes_in(low) and bool(_ABOUT_ME.search(low) or _ABOUT_SHORT.match(low))


def unit_codes(text: str) -> set[str]:
    return {f"{a.upper()}{b}" for a, b in _UNIT_CODE.findall(text) if a.upper() not in NOT_PREFIXES}


def codes_in(text: str) -> set[str]:
    """Unit and degree codes: what a question is specifically about."""
    return unit_codes(text) | set(hub.course_codes(text)) | set(hub.aos_codes(text))


# Asking for a person: 转人工, 找作者, 我要人工客服... With something after it ("转人工 宿舍怎么申请") that part is
# the question to pass on. 学长 and 作者 need a verb in front, on their own they are only how people say hello.
_HUMAN = re.compile(
    r"^(?:请|麻烦|帮我|给我|我要|我想|我需要)*\s*"
    r"(?:(?:转接?|找|接|换|联系|呼叫)\s*(?:给\s*)?(?:一下\s*)?(?:人工|真人|作者|waldo|学长)|人工|真人)"
    r"(?:\s*(?:客服|服务|回复|回答|处理))?(?:\s*(?:吧|呗|啊|呀|谢谢))*", re.I)
_HUMAN_SEP = " \t\n:：,，.。!！?？~-"


def human_request(text: str) -> str | None:
    """None when this does not ask for a person, otherwise what came with the request ("" for none)."""
    text = text.strip()
    m = _HUMAN.match(text)
    if not m:
        return None
    rest = text[m.end():]
    if rest and rest[0] not in _HUMAN_SEP:
        return None                      # 「人工智能专业怎么样」 is a question about a course
    return rest.strip(_HUMAN_SEP)


HUMAN_HOW = "想问作者本人的话，把问题写在「转人工」后面一起发，比如：转人工 宿舍怎么申请"
FORGET = {"删除我的数据", "删除我的记录", "删掉我的数据", "删掉我的记录"}
HUMAN_WAIT_S = 600
HUB_DOWN = "查询服务暂时连不上 🙏 请过几分钟再发一次这个问题。"


def ask_owner_tail() -> str:
    """The line under a partial answer in WeChat. The website drops it: 「人工」 means nothing there."""
    return "\n\n如果没解决你的问题，回复「人工」我帮你转给 " + config.OWNER_NAME + "。"
# What a 公众号 reply may spend in Brain.answer when the rules already have something to say: mp.REPLY_BUDGET_S
# is 4 s and the rest is WeChat, the outbox and the XML.
# From this score up the question and the phrasing are the same words, so a 没有 or 不用 in only one of
# them reverses the meaning instead of rewording it.
OPPOSITE_FROM = 0.9
# Monash Hub's cards: the next key dates, a degree's or a unit's overview. They answer "什么时候" and "这门课
# 是什么", but the eval questions written from the official pages (2026-12) showed them sent for "公共假期关门的
# 日期在哪里能看到", "药物科学学士的认证机构是哪家" and "选 AMG5751 要先做什么": 50 of 64 such answers were
# wrong, and the RAG answer was never asked. With a word like these that the card does not have, the RAG answer
# goes first and the card is sent only when there is none.
CARDS = ("key_dates", "course_overview", "handbook_overview", "handbook_offering")
BEYOND_CARD = ("怎么", "怎样", "如何", "在哪", "哪里", "能不能", "可不可以", "能否", "是否", "要不要", "需不需要", "为什么",
               "认证", "学费", "年费", "费用", "多少钱", "雅思", "ielts", "托福", "toefl", "入学要求", "英语要求", "申请",
               "报名", "先修", "前置", "免修", "学分转换", "credit transfer", "奖学金")
# Additional terms that degree/unit overview cards rarely cover; RAG runs first and falls back to the card.
BEYOND_OVERVIEW = ("什么时候", "啥时候", "几月", "几号", "多少", "哪些", "哪几", "哪家", "主修", "辅修",
                   "必修", "通识", "实习", "准备", "论文", "最高", "入学", "开学", "allocate", "选课",
                   "荣誉", "honours", "做什么", "学什么", "多久", "谁教", "老师", "教授", "说明会",
                   "meeting", "计入", "错过", "方式", "教室")
# Additional terms that the generic upcoming key_dates list does not answer.
BEYOND_KEY_DATES = ("调整", "加课", "通识", "新生", "法学", "jd", "第一学期", "第二学期", "课表", "census",
                    "re-enrol", "重新注册", "续注册", "退课", "换课", "改选", "成绩", "挂科", "wes",
                    "开放", "提前", "邮件", "会不会",
                    "语言班", "meb", "开学典礼", "圣诞", "寒假", "暑假", "长假", "十月", "10月")
_LATIN_TERM = re.compile(r"(?<![A-Za-z])[A-Za-z]{2,}(?![A-Za-z])")
_CJK_WORD = re.compile(r"[\u4e00-\u9fff]{2,}")
_GENERIC_LATIN = frozenset({
    "monash", "malaysia", "australia", "student", "pass", "campus", "university", "mum", "sunway", "visa",
    "english", "chinese", "study", "course", "unit", "exam", "final", "quiz", "master", "bachelor", "degree",
    "year", "semester", "letter", "email", "pdf", "online", "gpa", "wam", "the", "and", "for", "with", "from",
    "this", "that", "how", "what", "when", "where", "which", "can", "could", "should", "would", "will", "are",
    "was", "were", "does", "did", "have", "has", "not", "you", "your", "our", "its", "any", "all",
})
_GENERIC_CN_TOPIC = frozenset({
    "怎么", "怎样", "如何", "什么", "哪里", "哪儿", "多少", "几个", "哪些", "哪个", "可以", "能否", "能不能",
    "需要", "想要", "应该", "请问", "一下", "比较", "大概", "一般", "通常", "如果", "要是", "还是", "或者",
    "因为", "所以", "但是", "不过", "已经", "现在", "目前", "具体", "详细", "相关", "问题", "情况", "方面",
    "东西", "地方", "方式", "方法", "操作", "办理", "申请", "查询", "查看", "提交", "准备", "注意", "要求",
    "规定", "政策", "信息", "内容", "意思", "区别", "影响", "时候", "时间", "日期", "多久", "最晚", "最早",
    "提前", "截止", "开始", "结束", "之前", "之后", "以后", "以前", "期间", "之内", "以内", "以上", "以下",
    "低于", "高于", "超过", "不到", "不够", "学生", "同学", "学校", "大学", "专业", "课程", "学位", "项目",
    "系统", "官网", "页面", "网站", "链接", "入口", "联系", "咨询", "服务", "老师", "这边", "你们", "我们",
    "他们", "自己", "别人", "马莫", "地址", "具体地址", "时间表", "看到", "才能", "到底", "不要", "不会",
    "几门", "前要", "啥时候", "条件", "材料",
})


def beyond_card(question: str, card) -> bool:
    """Whether a Hub card is likely not the answer: the question asks something the card says nothing of."""
    if card.answer_type not in CARDS:
        return False
    if card.answer_type == "handbook_overview" and len(codes_in(question)) >= 2:
        return True
    q, text = question.lower(), card.text.lower()
    words = BEYOND_CARD + (BEYOND_KEY_DATES if card.answer_type == "key_dates" else BEYOND_OVERVIEW)
    return any(w in q and w not in text for w in words)


def _qa_misses_topic(kb: KB, question: str, qa_id: int, score: float) -> bool:
    """True when the question names a specific English acronym/term (CGPA, OSHC, Allocate, Caulfield, CAN)
    or (for non-near-exact matches) a specific Chinese topic noun (代办, 公平, 折扣, 住宿, 交换, 编号) that
    appears in neither the matched Q&A's phrasings nor its answer. Demotes to 'check' so RAG tries first and
    still falls back to the Q&A if RAG has nothing."""
    row = kb.get_qa(qa_id)
    if not row:
        return False
    phrases = [r["text"] for r in kb.db.execute("SELECT text FROM qa_phrase WHERE qa_id=?", (qa_id,))]
    blob = kb.rewrite(" ".join(phrases + [row["answer"]])).lower()

    raw_caps = {w.lower() for w in _LATIN_TERM.findall(question) if w.isupper() and len(w) >= 3}
    rw = kb.rewrite(question)
    latin_terms = {w.lower() for w in _LATIN_TERM.findall(rw) if w.lower() not in _GENERIC_LATIN} | (
        raw_caps - {"mum", "pdf", "gpa", "wam", "faq", "the", "and", "for"}
    )
    if any(t not in blob for t in latin_terms):
        return True

    if score >= 0.85:
        return False
    import jieba
    from .kb import STOPWORDS, _FRAME_CHARS, without_context
    clean_q = kb.rewrite(without_context(question)).lower()
    for w in jieba.lcut(clean_q):
        w = w.strip()
        if not _CJK_WORD.fullmatch(w):
            continue
        if w in STOPWORDS or w in _GENERIC_CN_TOPIC or set(w) <= _FRAME_CHARS:
            continue
        if w not in blob:
            return True
    return False


# Topics whose specific schedules are not in the main semester key_dates card; suppress the card on RAG unsure.
UNCOVERED_KEY_DATES = ("语言班", "meb", "开学典礼")


def _card_level(question: str, card) -> str:
    if card.answer_type == "key_dates" and hub.only_asks_date(question):
        return "sure"
    if card.answer_type == "key_dates" and beyond_card(question, card):
        if any(w in question.lower() for w in UNCOVERED_KEY_DATES):
            return "guess"
        return "check"
    return "check" if beyond_card(question, card) else "sure"


# Short requests can share only "申请" with the taught graduation Q&A. Resolve
# explicit transcript requests before fuzzy matching, even if the Hub is down.
_TRANSCRIPT = r"(?:(?:正式|官方|非正式|电子|紙質|纸质)?(?:成绩单|學業成績單|成績單|学业成绩单)|(?:academic\s+)?transcripts?)"
_TRANSCRIPT_ACTION = r"(?:申请|申請|办理|辦理|开具?|開具?|下载|下載|查看|查询|查詢|打印|列印|补办|補辦)"
_TRANSCRIPT_HOW = r"(?:怎么|怎麼|如何|怎样|怎樣|在哪里|在哪裡|在哪|哪里|哪裡|到哪|去哪)"
_TRANSCRIPT_REQUEST = re.compile(
    rf"(?:请问[，,\s]*)?(?:(?:monash(?:\s+malaysia)?|马莫|马来西亚校区|毕业后|在读期间)\s*(?:的)?\s*)?"
    rf"(?:(?:我?(?:想|要|想要|需要))?\s*{_TRANSCRIPT_HOW}?\s*{_TRANSCRIPT_ACTION}\s*{_TRANSCRIPT}"
    rf"|{_TRANSCRIPT}\s*{_TRANSCRIPT_HOW}?\s*(?:{_TRANSCRIPT_ACTION}|办|辦|查|弄)"
    rf"|(?:how\s+(?:(?:can|do)\s+i|to)\s+)?(?:order|get|download|request|apply\s+for)\s+"
    rf"(?:(?:an?|my|the|official)\s+)*{_TRANSCRIPT})"
    rf"(?:\s*(?:呢|呀|啊|吗|嗎))?",
    re.IGNORECASE,
)
_TRANSCRIPT_REPLY = (
    "Monash Malaysia 成绩单（Academic Transcript）\n"
    "• 在读生申请正式成绩单：用 Monash 账号登录 SORS，进入 Course → Academic Transcript 提交申请。\n"
    "https://sors.monash.edu.my/sites/student-online-forms/course/academic-transcript\n"
    "• 校友或已退学的学生：发邮件到 mum.studentadmin@monash.edu 申请。\n"
    "• 只想查看非正式成绩记录：登录 WES 查看 Unofficial Academic Record。\n"
    "🔗 https://www.monash.edu.my/student-services/student-admin/document-identity/academic-record-transcript"
)


# Topics the owner answers himself (his words, 2026-11: GWP, Level 1, Level 3 and MPU3999 go to him). Leaving them
# untaught was not enough: the RAG answer and the web search could still quote an official page about them. They
# are checked before anything else, so they always reach him, and the miss screen does not hold them back.
FORWARD_TOPICS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GWP", re.compile(r"(?<![a-z])gwp(?![a-z])", re.I)),
    ("MPU3999", re.compile(r"mpu\s*-?\s*3999", re.I)),
    # Only about which or how many units: "Level 1" is also a floor (Monash Connect, Building 3, Level 1).
    ("Level 1 / Level 3", re.compile(
        r"level\s*[13](?!\d).{0,12}(课|门|unit|学分|credit|上限|最多|几|限制|cap|要求|规定)"
        r"|(课|门|unit|学分|credit|上限|最多|几门|限制).{0,12}level\s*[13](?!\d)", re.I | re.S)),
    ("Consulting / collaboration", re.compile(
        r"一对一.{0,6}(咨询|服务|辅导|规划)|付费咨询|(?:承接|商务|推广|商业).{0,4}合作|合作需求", re.I)),
)
FORWARD_DETAIL = "forward_topic:"


def forward_topic(question: str) -> str | None:
    """The name of the owner-only topic this question is about, or None."""
    return next((name for name, pattern in FORWARD_TOPICS if pattern.search(question)), None)


_MONASH_REF = re.compile(r"monash|莫纳什|蒙纳士|蒙纳什|马莫", re.I)
# Lookarounds, not \b, which finds no boundary between "nottingham" and "大学".
_OTHER_UNI = re.compile(
    r"诺丁汉|泰莱|思特雅|英迪|亚太科技|拉曼|双威大学|马来亚大学|博特拉|理科大学"
    r"|(?<![a-z0-9])(?:nottingham|taylor'?s?|ucsi|inti|sunway\s+university)(?![a-z0-9])",
    re.I,
)
_POLICY_ASK = re.compile(r"学术不端|违规|违纪|处分|算不算|后果|政策|规定")
_PROXY_REQ = re.compile(
    r"(?:帮|替)(?:我|忙)?(?:代)?(?:签(?:到|一下|个到|一下课|课)?|打卡"
    r"|写(?:一下|下|个|篇|份|这个|这篇|这份|这道|这次|我的|给(?:老师|教授|导师)的)*(?:作业|论文|essay|assignment|quiz|考试|测验|报告|代码|邮件|简历)"
    r"|润色(?:一下)?简历|(?:给|发)(?:老师|教授|导师).{0,6}邮件)"
    r"|(?:^|帮我|替我|能不能|可以)代(?:签(?:到|一下|个到|课)?|写|考|做|打卡)",
    re.I,
)
_PERSONAL_LOOKUP = re.compile(
    r"(?:帮我|能不能(?:帮我)?|可以(?:帮我)?|麻烦(?:帮我)?)(?:查(?:一下|查|看)?|看(?:一下|看)?)"
    r"(?:我(?:的|这学期|上次|现在)?|自己(?:的)?)(?:(?:考试|作业)(?:的)?)?(?:申请|签证|offer|成绩|成绩单|分数|学号|学费|缴费|学生证|宿舍|gpa|wam|进度|状态)"
    r"|我(?:的|申请的)?(?:那个|这学期|这周|上次|现在)?(?:的)?(?:申请|签证|offer|成绩|作业分数|考试分数|学生证|学费|宿舍申请|gpa|wam)"
    r".{0,8}(?:批了吗|通过了吗|下来了吗|出来了吗|交成功了吗|办好了没|是多少|到哪一步|还是\s*pending|显示什么|有没有出|状态怎么)",
    re.I,
)
_STAFF_GOSSIP = re.compile(
    r"(?:哪个|哪位)(?:老师|教授|导师).{0,8}(?:好说话|给分|松|严|难搞|好不好|怎么样|不用怎么考)|(?:下学期|这学期).{0,12}谁教",
    re.I,
)


def out_of_scope(question: str) -> str | None:
    """Requests that cannot be answered from Monash knowledge (other universities, personal account
    status lookups, or proxy actions like signing attendance / writing assignments / emailing staff)."""
    if _OTHER_UNI.search(question) and not _MONASH_REF.search(question) and not codes_in(question):
        return "other_uni"
    if _PROXY_REQ.search(question) and not _POLICY_ASK.search(question):
        return "proxy"
    if _PERSONAL_LOOKUP.search(question):
        return "personal"
    if _STAFF_GOSSIP.search(question):
        return "staff_gossip"
    return None


MP_BUDGET_S = 3.5


@dataclass
class Out:
    to: str
    text: str
    mention_owner: bool = False     # in a WeChat group: also @ the owner (a question only he can answer)
    note: str = ""                  # the 待答 note to send him privately when he cannot be @-ed there


def intro(group: bool = False, allow_forward: bool = True) -> str:
    how = "在群里 @我 加上你的问题就行，比如：" if group else "直接把问题发给我，比如："
    tail = (f"\n\n答不上来的我会转给作者 {config.OWNER_NAME}。想直接找真人，发「转人工」加上你的问题，比如：转人工 学分减免被拒了怎么办\n"
            "着急的话加微信 MonashGuide。") if allow_forward else ""
    return (
        "你好，这里是「马莫百科」微信公众号的问答助手 🤖\n"
        "由马莫在读学生维护，不是 Monash 官方账号。\n\n"
        f"{how}\n"
        "· FIT2102 有期末考试吗\n"
        "· 怎么申请特殊考虑\n"
        "· 学生签证怎么续签\n"
        "· 从机场怎么去学校\n\n"
        "课程、学位、学费、签证、日期和校园生活都可以问。答案来自学校手册、Monash 官网和马莫百科写过的内容，附链接，重要的事请点开原文核对。"
        f"{tail}\n"
        f"📘 Monash Hub：{config.HUB_SITE}"
    )


def intro_short(allow_forward: bool = True) -> str:
    """Tacked onto a custom 关注语, which already invites questions - just say who answers and what to ask."""
    tail = f"答不上来的会转给作者 {config.OWNER_NAME}，想直接找真人就发「转人工」加上你的问题。\n" if allow_forward else ""
    return ("🤖 自动问答已开启。这里是「马莫百科」微信公众号的问答助手，由马莫在读学生维护，不是 Monash 官方账号。可以直接问，比如：\n"
            "· FIT2102 有期末考试吗\n"
            "· 学生签证怎么续签\n"
            f"{tail}"
            f"📘 Monash Hub：{config.HUB_SITE}")


def _no_forward_reply() -> str:
    """Self-service reply for users the owner opted not to receive forwards from: no mention of the owner."""
    return f"这个问题我暂时答不上来 🙏 可以去 Monash Hub 查查：{config.HUB_SITE}\n{MAMO_ARCHIVE}"


ADMIN_HELP = """管理命令（只有你能用）：
教 问题 | 答案 [| 链接]  —— 新增问答
也问 编号 另一种问法    —— 给问答加同义问法
不问 编号 问法          —— 去掉一种问法（第一种不能去）
改 编号 新答案 [| 链接]  —— 修改答案
删 编号 / 看 编号        —— 删除 / 查看问答
历史 编号              —— 这组问答改过、删过的旧版本（最多留 20 个）
回滚 编号 [序号]         —— 换回「历史」里的某个旧版本，删掉的问答也能这样恢复
复查 编号 日期或多久     —— 到时候在 22:00 汇总里提醒你复查（复查 12 2027-02-01、复查 12 3个月、复查 12 不用）；只发「复查」看列表
删数据 编号            —— 删掉待答 #编号 那位提问人留下的所有记录（对方要求时用）
不转 编号              —— 不再把待答 #编号 这位用户转给你（机器人能答的照常答，不再提人工）
拉黑 编号              —— 彻底忽略待答 #编号 这位用户的所有消息，机器人完全不回复
黑名单 / 解除 序号      —— 查看不转人工与拉黑名单 / 解除限制恢复正常
列表 [页码]             —— 所有问答，每页 20 组
查 关键词              —— 看知识库里会匹配到什么
试 问题                —— 模拟回答并显示命中来源
待答                  —— 没答上来的问题
答 编号 答案 [| 链接]    —— 回复提问人，并把这组问答记住
                        （也可以直接发「编号 答案」，或引用待答通知直接写答案）
忽略 编号 [编号 …]      —— 跳过待答问题，可以一次写多个（忽略 12 13 14、忽略 12-20），「忽略 全部」全部跳过
直接发一句话            —— 不用命令：「问题？答案」「标题：内容」或者一句完整的陈述，我会自己记成问答；
                        和已有的问答是同一件事时，回一个数字选择替换、补充还是另存；回「撤销」收回刚记的
记 一句话               —— 强制把这句记下来（句子里有“什么”“怎么”被当成提问时用）
收录 文章链接 [分类]     —— 马莫百科文章加进知识库，并自动上 Monash Hub、国内站和小程序
                        （直接发链接也行；分类可写 政策 新生 签证 交换 系统，不写就自动判断）
删文 编号              —— 移除一篇文章
关注语 [新内容]         —— 查看 / 设置公众号的关注自动回复
统计                  —— 知识库和使用情况
未命中 [天数]           —— 近几天没答上、差一点命中的问题（默认 7 天）
建议 / 采纳 / 驳回      —— 查看优化建议；「采纳 P编号」「采纳 全部」生效，「驳回 P编号」跳过
同义词 [词=词=词]       —— 查看 / 添加同义词（如 同义词 签证=visa=EMGS）；「同义词 删 visa」移除一个词
管理员                —— 查看管理员；「管理员 配对」给新管理员一个配对码，「管理员 删 序号」删掉一个"""

_CMD = re.compile(
    r"^[/#]?(教|记|也问|不问|改|删数据|删文|删|看|历史|回滚|复查|查|试|待答|答|忽略|收录|关注语|统计|列表|未命中|同义词|管理员|管理帮助|管理|"
    r"不转此人|不转发|不转|拉黑|屏蔽列表|屏蔽|不理|黑名单|取消拉黑|解除|解封|优化建议|建议|采纳|驳回)"
    r"(?:\s+|$|(?=[#Pp]?\d))(.*)$", re.S)
_ID = re.compile(r"^#?(\d+)\s*(.*)$", re.S)
# Said without a space, so _CMD does not see the command in it.
_IGNORE_ALL = re.compile(r"^(全部忽略|忽略全部|忽略所有|都忽略|全都忽略|全部跳过)$")
SKIP_WORDS = {"忽略", "跳过", "不用回", "不回", "不用管", "不管"}
QUOTE_RULE_CMDS = {"不转", "不转此人", "不转发", "拉黑", "屏蔽", "不理"}
UNDO = {"撤销", "撤回", "撤销刚才的"}
CHOICE_TTL_S = 600
_ENDS_ASKING = re.compile(r"([?？]|吗|呢|么|嘛)\s*$")
_PENDING_NOTE = re.compile(r"待答\s*#(\d+)")
# The bare "12 answer" shortcut needs a space after the number: "3门课挂了怎么办" is a question.
_ID_THEN_ANSWER = re.compile(r"^#?(\d+)\s+(\S.*)$", re.S)
# A new admin proves it with a code an admin asked for (issue #4): nobody has to read a user id out of the log.
_PAIR = re.compile(r"^配对\s*(\d{6})$")
PAIR_TTL_S = 600
PAIR_MAX_TRIES = 5


def _split_answer(rest: str) -> tuple[str, str | None]:
    parts = [p.strip() for p in re.split(r"\s*[|｜]\s*", rest)]
    if len(parts) >= 2 and re.match(r"https?://", parts[-1]):
        return " | ".join(parts[:-1]).strip(), parts[-1]
    return rest.strip(), None


def _short(user_id: str) -> str:
    if user_id.startswith("web:"):
        return "网站/App 访客 " + user_id[4:10]
    if user_id.startswith("mp:"):
        return "公众号用户 " + user_id[3:11]
    if user_id.startswith("pc:"):
        body = user_id[3:]
        return ("微信群 " + body.split("@")[0][-6:] + " 的 " + body.split("|", 1)[1][:12]) if "|" in body \
            else "MonashGuide 私聊 " + body[:12]
    return user_id.split("@")[0][:10]


def _short_person(person: str) -> str:
    """Short label for a normalised person_key (used in 黑名单 and block confirmations)."""
    if person.startswith("web:"):
        return "网站/App 访客 " + person[4:10]
    if person.startswith("mp:"):
        return "公众号用户 " + person[3:11]
    if person.startswith("pc:"):
        return "微信用户 " + person[3:15]
    return person.split("@")[0][:10]


def _waited(created_at: float, now: float | None = None) -> str:
    """How long a pending question has waited; over 3 days it is flagged (issue #5)."""
    days = int(((now or time.time()) - created_at) // 86400)
    return "今天" if days < 1 else f"{days} 天前" + (" ⏰" if days > 3 else "")


def saved_admins(kb: KB) -> list[str]:
    """Admins added with a pairing code (the kv row bot.admins_for also reads); the QR scanner is not in it."""
    return [a for a in kb.kv_get("admins").split(",") if a]


def _unpushed(user_id: str) -> str:
    """For the owner, when a reply cannot be sent now."""
    if user_id.startswith("web:"):
        return "对方是在网站或 App 上问的，下次打开提问时会看到"
    return "对方是公众号用户，没法主动推送，他下次发消息时会看到"


def _in_group(user_id: str) -> bool:
    return user_id.startswith("pc:") and "|" in user_id


def _is_private(user_id: str) -> bool:
    """A private chat with the MonashGuide account (pc:<wxid>), not a group and not the 公众号."""
    return user_id.startswith("pc:") and "|" not in user_id


# "进群", "能拉我进群吗", "群二维码过期了": asking to be put in the group. Short lines only, so "群里说的
# 那个 deadline 是哪天" is still a question about something else.
_JOIN = re.compile(r"(进|加|拉|入)(个|下|一下)?(我)?(进)?群|互助群|新生群|群(二维码|满)|群码")
JOIN_MAX_CHARS = 20
JOIN_REPLY = "请稍等，{owner} 看到后会邀请你进群～"
# One note to the owner per person a day, however many times they ask.
JOIN_NOTE_EVERY_S = 86400


def asks_to_join(text: str) -> bool:
    text = text.strip()
    return len(text) <= JOIN_MAX_CHARS and bool(_JOIN.search(text))


def _can_push(user_id: str) -> bool:
    """A personal 订阅号 can only answer inside the 5s window of a user's own message, and a web visitor
    only sees a reply when they open the Ask panel again."""
    return not user_id.startswith(("mp:", "web:"))


def _conflict_note(taken: list[tuple[str, int]], show: int = 3) -> str:
    """What a new phrasing would take from other pairs, for the owner."""
    lines = "；".join(f"「{q[:24]}」本来答 #{was}" if was > 0 else f"「{q[:24]}」" for q, was in taken[:show])
    more = f" 等 {len(taken)} 个问题" if len(taken) > show else ""
    return f"加上这个问法后，{lines}{more}会改成匹配到这一条"


class _UndoLog:
    """The last change each admin can take back with 「撤销」, as a list such as ["restore", 12, answer, url].
    Kept in kv: every deploy restarts the bot, and an 撤销 the next morning found nothing in memory."""

    def __init__(self, kb: KB):
        self.kb = kb

    def __setitem__(self, user_id: str, step: tuple) -> None:
        self.kb.kv_set(f"undo:{user_id}", json.dumps(list(step), ensure_ascii=False))

    def pop(self, user_id: str, default=None):
        raw = self.kb.kv_get(f"undo:{user_id}")
        if not raw:
            return default
        self.kb.kv_set(f"undo:{user_id}", "")
        try:
            return json.loads(raw)
        except ValueError:
            return default


# 「复查 12 2027-02-01」「复查 12 3个月」「复查 12 不用」
_REVIEW_DATE = re.compile(r"^(?:(\d{4})[-./年])?(\d{1,2})[-./月](\d{1,2})日?$")
_REVIEW_SPAN = re.compile(r"^(\d+)\s*(天|日|周|星期|个月|月|年)(?:后)?$")
_REVIEW_OFF = {"不用", "取消", "不复查", "关", "off"}
_SPAN_DAYS = {"天": 1, "日": 1, "周": 7, "星期": 7, "个月": 30, "月": 30, "年": 365}
# A due pair shown in the 22:00 digest but not handled comes back a week later, not every night.
REVIEW_AGAIN_S = 7 * 86400


def review_time(text: str, now: float | None = None) -> float | None:
    """When 「复查 编号 …」 asks to be reminded: a date (this year's date if no year, next year's once it has
    passed) or a span from now. 0 means switch it off; None means it could not be read."""
    text = text.strip().replace(" ", "")
    now = time.time() if now is None else now
    if text.lower() in _REVIEW_OFF:
        return 0
    m = _REVIEW_SPAN.match(text)
    if m:
        return now + int(m.group(1)) * _SPAN_DAYS[m.group(2)] * 86400
    m = _REVIEW_DATE.match(text)
    if not m:
        return None
    year = int(m.group(1)) if m.group(1) else time.localtime(now).tm_year
    try:
        at = time.mktime((year, int(m.group(2)), int(m.group(3)), 9, 0, 0, 0, 0, -1))
    except (OverflowError, ValueError):
        return None
    if not m.group(1) and at < now:
        at = time.mktime((year + 1, int(m.group(2)), int(m.group(3)), 9, 0, 0, 0, 0, -1))
    if time.localtime(at)[1:3] != (int(m.group(2)), int(m.group(3))):
        return None                              # 2-30 and the like
    return at


def _day(at: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(at))


_ACTION_WORDS = {"update": "改答案前", "phrases": "改问法前", "delete": "删除前", "import": "导入覆盖前",
                 "rollback": "回滚前"}


def _history_text(kb: KB, qa_id: int, show: int = 5) -> str:
    """「历史 12」: the old versions of a pair, newest first, numbered the way 「回滚 12 2」 takes them."""
    revs = kb.history(qa_id)
    if not revs:
        return f"#{qa_id} 没有旧版本（改过、删过、导入覆盖过的问答才有）"
    now = "现在：" + (kb.get_qa(qa_id)["answer"][:60] if kb.get_qa(qa_id) else "已删除")
    lines = [f"#{qa_id} 的旧版本（新的在前，共 {len(revs)} 个）", now]
    for i, r in enumerate(revs[:show], 1):
        when = time.strftime("%m-%d %H:%M", time.localtime(r["at"]))
        first = (json.loads(r["phrases"]) or [""])[0]
        lines.append(f"{i}. {when} {_ACTION_WORDS.get(r['action'], r['action'])}\n   问：{first[:30]}\n   答：{r['answer'][:60]}")
    lines.append(f"\n换回某一版发「回滚 {qa_id} 序号」，只发「回滚 {qa_id}」换回第 1 个")
    return "\n".join(lines)


class Brain:
    def __init__(self, kb: KB, http: aiohttp.ClientSession, admins: set[str], rag: Rag | None = None,
                 *, skip_rules: bool = False, suppress_weak_on_unsure: bool = True):
        self.kb = kb
        self.http = http
        self.admins = admins
        self.rag = rag          # the optional RAG answer (WXBOT_RAG=1); None: rules only
        self.skip_rules = skip_rules
        self.suppress_weak_on_unsure = suppress_weak_on_unsure
        # The owner's own WeChat, reached through the MonashGuide account ("pc:<wxid>"). When set, it gets
        # the 待答 notes and can use the admin commands there; ClawBot is then only the alert channel.
        self.owner_pc = f"pc:{config.OWNER_WXID}" if config.OWNER_WXID else ""
        self.last_question: dict[str, tuple[float, str]] = {}
        self.awaiting_human: dict[str, float] = {}   # told to send the question after a bare 「转人工」
        self.recent: dict[str, list[float]] = {}
        self._deferred: list[Out] = []  # messages a command sends to someone else (「答」 replies to the asker)
        self._pairing: tuple[str, float] | None = None   # (code, expires at), kept in memory: a restart voids it
        self._pair_fails = 0
        # What the owner's next digit answers ("回 1 换成新的 …"): in memory, a restart only loses a pending
        # yes or no. How to take back the last change he made: in kv, so it outlives a deploy.
        self._choice: dict[str, dict] = {}
        self._undo = _UndoLog(kb)
        self._who = ""
        # Sends to someone outside the current reply (bot.py sets it to its forward()); used by work that
        # finishes later, such as putting a 收录'd post on Monash Hub.
        self.notify: Callable[[list[Out]], Awaitable[bool]] | None = None

    # -- answering ------------------------------------------------------------------------------
    @staticmethod
    def _with_hub(reply: str, question: str, sep: str = "\n", room: int = config.REPLY_BYTES) -> str:
        """Every answer points to Monash Hub: each official link gets the same page on the Hub under it,
        and a reply with no Hub page at all (an article, a taught answer without a link) gets the Hub's
        homepage. Chinese questions in search URLs become long percent-encoded strings in WeChat.
        Only as many Hub lines as fit
        in one WeChat reply (room): 「怎么转专业」 with its two Hub lines came to 2020 bytes, and WeChat
        cut the end of the answer instead."""
        reply = hub.with_guides(reply, room)
        if config.HUB_SITE in reply:
            return reply
        more = sep + "📘 Monash Hub 上查看更多：" + config.HUB_SITE
        return reply + more if len((reply + more).encode()) <= room else reply

    def _embedder(self):
        return self.rag.retriever.embedder if self.rag is not None else None

    def _sync_qa(self, qa_id: int, *, check_merges: bool = False) -> None:
        chunks.sync_qa_row(self.kb, qa_id, self._embedder())
        if check_merges and config.AUTO_KB:
            websearch.propose_merges(self.kb, qa_id)

    async def _tell_owner(self, text: str) -> None:
        if self.notify is not None:
            await self.notify([Out(t, text) for t in self.note_targets()])

    async def published(self, urls: list[str]) -> None:
        """The 公众号 told us a post went out (mp.PUBLISH_EVENTS): do what 收录 would, and tell the owner."""
        for url in urls:
            canonical = mamo.canonical_url(url)
            if self.kb.db.execute("SELECT 1 FROM article WHERE url=?", (canonical,)).fetchone():
                continue
            try:
                art_id, art = await mamo.add_article(self.http, self.kb, url)
            except Exception as exc:
                log.warning("published post %s not read: %s", url, exc)
                await self._tell_owner(f"公众号刚发了新文章，但我没读到（{str(exc)[:60]}），发链接给我收录一下：{url}")
                continue
            if chunks.built(self.kb):
                await chunks.build(self.kb, None, self._embedder(), sources=("article",))
            await self._tell_owner(f"📰 看到新推文，已自动收录 #{art_id}：{art['title']}")
            if config.GITHUB_TOKEN:
                await self._to_hub(art, None)

    async def _to_hub(self, art: dict[str, Any], topic: str | None) -> None:
        """Open (and, once CI passes, merge) the monash-hub pull request that lists this post."""
        try:
            got = await hubpost.publish(self.http, art["url"], art, art.get("page", ""), topic)
        except Exception as exc:
            log.warning("hubpost failed for %s: %s", art.get("url"), exc)
            await self._tell_owner(f"加到 Monash Hub 没成功：{str(exc)[:120]}")
            return
        if got["status"] == "exists":
            await self._tell_owner("这篇 Monash Hub 上已经有了，不用再加")
            return
        if got["status"] == "other_account":
            await self._tell_owner(f"这篇是「{got['account']}」的文章，只收进了知识库，没有加到 Monash Hub")
            return
        post = got["post"]
        label = hubpost.TOPIC_LABEL.get(post["topic"], post["topic"])
        cover = "带封面" if post.get("cover") else "没取到封面，会显示成纯色卡片"
        text = f"已提交到 Monash Hub：{post['date']}，分类「{label}」，{cover}\n{got['url']}"
        if config.HUB_AUTOMERGE:
            text += "\n检查通过后自动合并上线，分类不对的话合并前在 PR 里改一下 topic"
            spawn(hubpost.merge_when_green(self.http, got["number"], got["sha"], self._tell_owner))
        else:
            text += "\n合并后上线"
        await self._tell_owner(text)

    def _fmt_qa(self, m: Match, *, unsure: bool) -> str:
        row = self.kb.get_qa(m.id)
        text = row["answer"]
        if unsure:
            text = f"你问的是不是「{m.phrase}」？\n{text}"
        if row["url"]:
            text += f"\n🔗 {row['url']}"
        return text

    def _fmt_articles(self, arts: list[Match]) -> str:
        lines = ["“马莫百科”公众号相关文章："]
        for i, m in enumerate(arts, 1):
            row = self.kb.get_article(m.id)
            lines.append(f"{i}. {row['title']}\n{row['url']}")
        return "\n".join(lines)

    async def answer(self, question: str, budget_s: float | None = None, *,
                     allow_auto: bool = True, context: str = "") -> tuple[str | None, str, str]:
        """(reply or None, route, detail). route is official | qa | hub | article | mixed | rag | rag_rewrite | web_rag | ai_life | miss.

        The rules go first. Only when they found nothing or only a weak match, and the question names no
        unit or degree (those are the Handbook's), the RAG mode is asked, if it is on. If local rules and
        local RAG still miss, optional Layer 2 (query rewrite + Tavily official search with verbatim quote
        verification) and Layer 3 (low-risk AI life fallback with disclaimer) may answer.

        context is what the same person sent in the last PENDING_QUIET_S seconds. Only Layer 3 reads it, so a
        question split over several messages is judged for risk as a whole.
        """
        topic = forward_topic(question)
        if topic:
            # An answer he taught himself still goes out; nothing found by the Hub, the model or the web does.
            reply, route, detail, level = await self._rules(question)
            if route == "qa" and level == "sure" and "auto" not in detail:
                return reply, route, detail
            return None, "miss", FORWARD_DETAIL + topic
        oos = out_of_scope(question)
        if oos:
            return None, "miss", f"out_of_scope:{oos}"
        if _TRANSCRIPT_REQUEST.fullmatch(question.strip().rstrip("？?。！!").rstrip()):
            return self._with_hub(_TRANSCRIPT_REPLY, question), "official", "academic_transcript"
        if not context and triage.is_followup_fragment(question):
            return None, "miss", "followup_no_context"

        start = time.monotonic()
        codes = codes_in(question)
        if (not codes and contexts(question) and not tokens(without_context(question))
                and not triage.asks(question) and not self.kb.match_qa(question, limit=1)):
            return None, "miss", "context_only"
        # The passage search starts before the rules, so with a reranker on it runs while they wait for the Hub.
        # Not for a unit code: the rules almost always answer those.
        pending = self.rag.search_soon(question) if self.rag is not None and (not codes or self.skip_rules) else None
        if self.skip_rules:
            reply, route, detail, level = None, "miss", "", "fair"
        else:
            reply, route, detail, level = await self._rules(question)
        if level == "sure":
            return reply, route, detail
        # A question naming a unit is the Handbook's, so the RAG answer is not asked, unless the Hub's card
        # for that unit does not answer it; then the RAG answer must be about that unit too.
        if self.rag is not None and (self.skip_rules or not codes or level == "check"):
            has_answer = route not in ("miss", "hub_down")
            timeout = config.LLM_TIMEOUT
            if has_answer and budget_s is not None:
                timeout = min(timeout, budget_s - (time.monotonic() - start))
            if not (has_answer and timeout < 0.5):
                got = await self.rag.answer(question, timeout, pending)
                if got.text and codes and not self.skip_rules:
                    cited_blob = "\n".join(
                        [got.text] + [f"{h.title} {h.url or ''} {h.text}" for h in got.cited_hits]
                    )
                    if not codes & codes_in(cited_blob):
                        got.text, got.detail = None, f"{got.detail} other unit"
                if got.text:
                    quoted, sep, sources = got.text.partition("\n\n参考：\n")
                    room = config.REPLY_BYTES - len((quoted + sep).encode())
                    return quoted + sep + self._with_hub(sources, question, room=room), "rag", got.detail
                if self.suppress_weak_on_unsure and (got.unsure and level != "check" or level == "guess"):
                    reply, route, detail = None, "miss", f"{detail} | rag {got.detail}".strip()
                elif reply is not None:
                    return reply, route, f"{detail} | rag {got.detail}".strip()
                else:
                    detail = f"{detail} | rag {got.detail}".strip()
            else:
                return reply, route, f"{detail} | rag skipped: no time".strip()

        if route != "miss" or reply is not None:
            return reply, route, detail

        # Layer 2: query rewrite -> local RAG re-search -> Tavily monash.edu.my + monash.edu (verbatim quotes only).
        if self.http is not None and (config.SEARXNG_URL or config.TAVILY_KEY or config.QUERY_REWRITE):
            l2_timeout = config.LLM_TIMEOUT if budget_s is None else min(config.LLM_TIMEOUT, budget_s - (time.monotonic() - start))
            if l2_timeout >= 1.0:
                web_got = await websearch.official_fallback(self.http, self.kb, self.rag, question,
                                                            timeout=l2_timeout)
                if web_got is not None:
                    if allow_auto:
                        websearch.record_auto_learn(self.kb, question, web_got, self._embedder())
                    quoted, sep, sources = web_got.text.partition("\n\n参考：\n")
                    if sep:
                        room = config.REPLY_BYTES - len((quoted + sep).encode())
                        out_text = quoted + sep + self._with_hub(sources, question, room=room)
                    else:
                        out_text = self._with_hub(web_got.text, question)
                    return out_text, web_got.route, web_got.detail + top_note(detail)

        # Layer 3: low-risk everyday life / general AI fallback (clearly labelled, no auto-forward).
        if self.http is not None and config.AI_LIFE:
            l3_timeout = config.LLM_TIMEOUT if budget_s is None else min(config.LLM_TIMEOUT, budget_s - (time.monotonic() - start))
            if l3_timeout >= 0.8:
                life_got = await websearch.life_fallback(self.http, question, timeout=l3_timeout,
                                                         context=context)
                if life_got is not None:
                    if allow_auto:
                        websearch.record_auto_learn(self.kb, question, life_got, self._embedder())
                    tail = ask_owner_tail()
                    body = self._with_hub(life_got.text, question, sep="\n\n",
                                          room=config.REPLY_BYTES - len(tail.encode()))
                    return body + tail, life_got.route, life_got.detail + top_note(detail)

        return None, "miss", detail

    def _with_taught(self, dates: str, question: str) -> str:
        """The dates, then what Waldo taught about the same thing (where to see your own exam time, how to pay)
        when both fit one WeChat reply. An answer that only points at the calendar adds nothing."""
        if any(w in question.lower() for w in hub.AUSTRALIA_WORDS):
            return dates
        qa = self.kb.match_qa(question)
        if not qa or qa[0].score < config.QA_STRONG or not clear_lead(qa, config.QA_MARGIN):
            return dates
        row = self.kb.get_qa(qa[0].id)
        if not row or "principal-dates" in (row["url"] or "") or "Principal Dates 校历" in row["answer"]:
            return dates
        if "Assessment" in row["answer"]:
            dates_shown = dates.replace(hub.EXAM_NOTE + "\n", "")   # the taught answer says it already
        else:
            dates_shown = dates
        both = f"{dates_shown}\n\n{self._fmt_qa(qa[0], unsure=False)}"
        return both if len(self._with_hub(both, question).encode()) <= config.REPLY_BYTES else dates

    async def _rules(self, question: str) -> tuple[str | None, str, str, str]:
        """The model-free answer: (reply or None, route, detail, level). level is "sure" for a strong taught
        answer or a strong Monash Hub answer, which nothing else is asked to improve on; "check" for a Hub card
        that may not answer the question (beyond_card), sent only when the RAG answer has nothing; "guess" for
        a weak taught match ("你问的是不是…") or only the Hub's loosely related pages; "fair" otherwise."""
        hub.guides.refresh_soon(self.http)
        date_kinds = hub.date_kinds(question) or ()
        # "什么时候开学" / "退课截止" ask for nothing but the date, so they get it before the taught answer too.
        # Not 选课: the calendar may have only the Allocate+ dates left, and the taught answer is about WES.
        only_date = bool(date_kinds) and hub.only_asks_date(question) and "选课" not in question
        date_first = only_date or "holiday" in date_kinds or (
            bool(date_kinds) and any(hub.date_scope(question))
        )
        if date_first:
            # "什么时候放假" / "圣诞节放假吗" match taught answers that only name the Principal Dates page. The
            # owner's call (2026-10-28): holiday questions get the days themselves and the Hub's /dates table,
            # so the Hub goes first here; without a holiday the Hub has, the taught answer still comes next.
            dates = await hub.key_dates(self.http, question)
            if isinstance(dates, hub.HubAnswer):
                text = dates.text
                if only_date and "holiday" not in date_kinds:
                    text = self._with_taught(text, question)
                return self._with_hub(text, question), "hub", dates.answer_type, _card_level(question, dates)
        qa = self.kb.match_qa(question)
        top = qa[0] if qa else None
        # A question about a unit is for the Handbook, unless what Waldo taught names that unit:
        # "FIT2004 马来西亚开吗" must not be answered by a Q&A about where the Malaysia campus is.
        codes = codes_in(question)
        if top and codes and not codes & codes_in(top.phrase):
            top = None
        # 没有雅思成绩可以申请吗 against a pair taught as 雅思成绩可以申请吗: the same words, the opposite
        # case. Such a match is offered as a guess ("你问的是不是…"), never given as the answer. Only for a
        # near-identical phrasing: 出勤率不够会怎样 and 出勤率低于80% say the same thing in other words.
        opposite = bool(top) and top.score >= OPPOSITE_FROM and denies(question) != denies(top.phrase)
        if top and top.score >= config.QA_STRONG and clear_lead(qa, config.QA_MARGIN) and not opposite:
            self.kb.hit(top.id)
            row = self.kb.get_qa(top.id)
            body = self._fmt_qa(top, unsure=False)
            level = "check" if _qa_misses_topic(self.kb, question, top.id, top.score) else "sure"
            if row and row["source"] == "auto_ai":
                tail = ask_owner_tail()
                out = self._with_hub(body, question, sep="\n\n", room=config.REPLY_BYTES - len(tail.encode()))
                return out + tail, "qa", f"qa#{top.id} {top.score:.2f} (auto_ai)", level
            return self._with_hub(body, question), "qa", f"qa#{top.id} {top.score:.2f}", level

        # "WES 什么时候开" / "Allocate 什么时候截止": the dates Monash Hub reads from the official date
        # pages, before the FAQ search, which would answer with a page to read instead of the date.
        dates = None if date_first else await hub.key_dates(self.http, question)
        if isinstance(dates, hub.HubAnswer):
            return self._with_hub(dates.text, question), "hub", dates.answer_type, _card_level(question, dates)

        h = await hub.ask(self.http, question)
        hub_down = isinstance(h, hub.HubError)
        if hub_down:
            h = None
        if h and h.strength == "strong":
            return self._with_hub(h.text, question), "hub", h.answer_type, _card_level(question, h)

        arts = [m for m in self.kb.match_articles(question, limit=2) if m.score >= config.ARTICLE_MIN]
        arts = [m for m in arts if m.score >= 0.8 * arts[0].score]
        if top and top.score >= config.QA_WEAK:
            self.kb.hit(top.id)
            reply = self._with_hub(self._fmt_qa(top, unsure=True), question)
            if arts:
                # Not when the two are more than one WeChat reply: it would cut the answer, not the articles.
                both = self._with_hub(self._fmt_qa(top, unsure=True) + "\n\n" + self._fmt_articles(arts), question)
                if len(both.encode()) <= config.REPLY_BYTES:
                    reply = both
            return reply, "qa", f"qa#{top.id} {top.score:.2f} (weak)", "guess"

        parts, route = [], []
        # A clearly matching 马莫百科 article is usually closer than Monash Hub's nearest FAQ,
        # which can be about something else entirely, so it goes first.
        arts_first = bool(arts) and arts[0].score >= config.ARTICLE_LEAD
        if arts_first:
            parts.append(self._fmt_articles(arts))
            route.append("article")
        if h and h.strength == "medium":
            parts.append(h.text)
            route.append("hub")
        if arts and not arts_first:
            parts.append(self._fmt_articles(arts))
            route.append("article")
        if h and h.strength == "weak":
            # The official pages go in after the articles too: their Chinese pages are on Monash Hub.
            parts.append(h.text)
            route.append("hub")
        if parts:
            tail = ask_owner_tail()
            body = self._with_hub("\n\n".join(parts), question, sep="\n\n",
                                  room=config.REPLY_BYTES - len(tail.encode()))
            detail = " ".join(filter(None, [h.answer_type if h else "", f"{len(arts)} articles" if arts else ""]))
            level = (
                "guess" if route == ["hub"] and h.strength == "weak"
                else "check" if route == ["hub"] and h.answer_type == "official_search"
                else "fair"
            )
            return body + tail, "+".join(route), detail, level
        if hub_down:
            # Monash Hub is restarting or unreachable: a passing outage, not a question for Waldo
            # (alerts.py already tells him the Hub is down).
            return HUB_DOWN, "hub_down", "", "fair"
        return None, "miss", "", "fair"

    # -- entry point ------------------------------------------------------------------------------
    def _as_answer(self, text: str, quoted: str) -> str | None:
        """Admin shortcuts for 「答」: quoting a 待答 notification, or "12 answer" where 12 is an
        open pending question. Returns the 「答」 arguments, or None."""
        m = _PENDING_NOTE.search(quoted or "")
        if m:
            return f"{m.group(1)} {text}"
        m = _ID_THEN_ANSWER.match(text)
        if m:
            p = self.kb.get_pending(int(m.group(1)))
            if p and p["status"] == "open":
                return text
        return None

    def is_admin(self, user_id: str) -> bool:
        return user_id in self.admins or bool(self.owner_pc and user_id == self.owner_pc)

    def _is_admin_person(self, user_id: str) -> bool:
        """True if user_id shares a person_key with any admin (prevents blocking the owner from a group)."""
        key = person_key(user_id)
        if self.owner_pc and key == person_key(self.owner_pc):
            return True
        return any(key == person_key(a) for a in self.admins)

    async def handle(self, user_id: str, text: str, quoted: str = "") -> list[Out]:
        text = text.strip()
        is_admin = self.is_admin(user_id)

        if is_admin:
            self._who = user_id
            reply = await self._picked(user_id, text)
            if reply is None and text in UNDO:
                reply = self._undo_last(user_id)
            if reply is not None:
                self.kb.log(user_id, text, "command")
                outs, self._deferred = [Out(user_id, reply)] + self._deferred, []
                return outs
            noted = _PENDING_NOTE.search(quoted or "")
            if _IGNORE_ALL.match(text):
                text = "忽略 全部"
            elif noted and text in SKIP_WORDS:
                text = f"忽略 {noted.group(1)}"         # quoting a note and saying 跳过 skips that one
            elif noted and text in QUOTE_RULE_CMDS:
                text = f"{text} {noted.group(1)}"       # quoting a note and saying 不转/拉黑 acts on that asker
            cmd = _CMD.match(text)
            answer_args = None if cmd else self._as_answer(text, quoted)
            if cmd or answer_args:
                self.kb.log(user_id, text, "command")
                reply = (await self._command(cmd.group(1), cmd.group(2).strip()) if cmd
                         else await self._command("答", answer_args))
                outs, self._deferred = [Out(user_id, reply)] + self._deferred, []
                return outs
            if mamo.ARTICLE_URL.fullmatch(text):
                return [Out(user_id, await self._command("收录", text))]
            # Admin-only natural language help & management intents (rules + optional LLM, writes confirm with 1).
            reply = await self._admin_natural(user_id, text, quoted=quoted)
            if reply is not None:
                self.kb.log(user_id, text, "command")
                outs, self._deferred = [Out(user_id, reply)] + self._deferred, []
                return outs
            # Not a command: knowledge he is telling the bot, or the answer to a waiting question (teach.py).
            reply = await self._owner_note(user_id, text, quoted=quoted)
            if reply is not None:
                self.kb.log(user_id, text, "command")
                outs, self._deferred = [Out(user_id, reply)] + self._deferred, []
                return outs

        mode = None if is_admin else self.kb.user_mode(user_id)
        if mode == "muted":
            return []
        allow_forward = mode != "no_forward"

        if not is_admin and self._rate_limited(user_id):
            return []
        m = _PAIR.match(text)
        if m and not _in_group(user_id):
            return self._pair(user_id, m.group(1), is_admin)
        low = text.lower().strip(" !！。.~")
        done = sign_off(text)
        if done:
            self.kb.log(user_id, text, "chat", done)
            return [Out(user_id, SIGN_OFF_REPLY[done])]
        if is_greeting(text) or is_about_me(text):
            return [Out(user_id, intro(group=_in_group(user_id), allow_forward=allow_forward))]
        asked = human_request(text)
        waiting = self.awaiting_human.pop(user_id, 0)
        if asked is None and time.time() - waiting < HUMAN_WAIT_S and not text.startswith(("/", "／")):
            asked = text                 # the question we asked for after a bare 「转人工」
        if asked is not None:
            if not allow_forward:
                self.kb.log(user_id, text, "no_forward", "human")
                return [Out(user_id, _no_forward_reply())]
            if asked:
                self.last_question[user_id] = (time.time(), asked)
            if question := asked or self._recent_question(user_id):
                self.kb.log(user_id, question, "human", self.kb.after_answer(user_id, question))
            outs = self._escalate(user_id, explicit=True)
            if not asked and not self._recent_question(user_id):
                self.awaiting_human[user_id] = time.time()
            return outs
        if _is_private(user_id) and allow_forward and asks_to_join(text):
            return self._join_request(user_id, text)
        if low in FORGET:
            # Not logged: the point is that nothing about them is left.
            self.last_question.pop(user_id, None)
            n = self.kb.forget_user(user_id)
            return [Out(user_id, f"🗑 已经删掉你在这里留下的 {n} 条记录。以后再提问还会照常记录，用来改进回答。"
                        if n else "这里没有你的记录。")]

        screen = config.SCREEN and not is_admin
        if screen:
            # Small talk, noise, swearing, adverts and "anyone there?" stop here, unless the owner taught an
            # answer to exactly that (then it is his to give).
            kind = triage.screen_early(text)
            taught = self.kb.match_qa(text, limit=1) if kind else []
            if kind and not (taught and taught[0].score >= config.QA_STRONG):
                return self._screened(user_id, text, kind, allow_forward=allow_forward)

        now = time.time()
        self.last_question[user_id] = (now, text)
        earlier = "\n".join(self.kb.said_between(user_id, now - config.PENDING_QUIET_S, now))
        query = text
        if screen and triage.is_followup_fragment(text):
            if allow_forward and not _in_group(user_id) and self.kb.recent_pending(user_id, config.PENDING_MERGE_S):
                self.kb.log(user_id, text, "miss", "followup_pending")
                return self._escalate(user_id, explicit=False)
            prev_line = earlier.splitlines()[-1].strip() if earlier else ""
            if prev_line and len(prev_line) <= 80:
                query = f"{prev_line} {text}"
            else:
                self.last_question.pop(user_id, None)
                return self._screened(user_id, text, "vague", allow_forward=allow_forward)
        reply, route, detail = await self.answer(query, MP_BUDGET_S if user_id.startswith("mp:") else None,
                                                 context=earlier)
        owner_topic = detail.startswith(FORWARD_DETAIL)
        kind = triage.screen_miss(text) if screen and not reply and not owner_topic else None
        if kind and not (allow_forward and self._adds_to_open(user_id, text, kind)):
            if kind != "statement":
                self.last_question.pop(user_id, None)      # 「人工」 after "怎么办" has nothing to pass on
            return self._screened(user_id, text, kind, allow_forward=allow_forward)
        if not reply and not is_admin and not allow_forward:
            self.kb.log(user_id, text, "no_forward", detail)
            return [Out(user_id, _no_forward_reply())]
        self.kb.log(user_id, text, route, detail)
        if reply:
            if not allow_forward:
                reply = reply.removesuffix(ask_owner_tail())
            return [Out(user_id, reply)]
        if is_admin and owner_topic:
            return [Out(user_id, f"（{detail[len(FORWARD_DETAIL):]} 的问题设成了只由你回答，普通用户问会直接转给你。）")]
        if is_admin:
            return [Out(user_id, "（没命中任何知识。换成普通用户这里会转给你。可以用「教 问题 | 答案」教我。）\n"
                        "想让我记住什么，直接发一句完整的话就行，比如「学生证丢了去 Student Services 补办」。")]
        return self._escalate(user_id, explicit=False)

    def _join_request(self, user_id: str, text: str) -> list[Out]:
        """Someone in a private chat with MonashGuide asks to join the group. They are already talking to
        the account that invites people, so the 公众号's "add MonashGuide as a friend" answer is wrong
        here: they are told to wait, and the owner is told who to invite."""
        self.kb.log(user_id, text, "join")
        outs = [Out(user_id, JOIN_REPLY.format(owner=config.OWNER_NAME))]
        key = f"join.{user_id}"
        last = float(self.kb.kv_get(key) or 0)
        if time.time() - last >= JOIN_NOTE_EVERY_S:
            self.kb.kv_set(key, str(time.time()))
            note = f"👥 {_short(user_id)} 想进群：「{text}」\n在 MonashGuide 的聊天里拉他进群就行"
            outs.extend(Out(a, note) for a in self.note_targets())
        return outs

    def _screened(self, user_id: str, text: str, kind: str, *, allow_forward: bool = True) -> list[Out]:
        """The short reply to a message that is not forwarded to the owner (triage.py)."""
        self.kb.log(user_id, text, "screened", kind)
        if allow_forward and kind in ("nudge", "vague", "statement") and self.kb.has_open_pending(user_id):
            kind = "nudge_waiting"
        said = triage.reply(kind, allow_forward=allow_forward)
        return [Out(user_id, said)] if said else []

    def _adds_to_open(self, user_id: str, text: str, kind: str) -> bool:
        """A short line or a remark right after a question that went to the owner is usually the rest of
        it ("是今年入学的", "我在马来西亚校区"). It joins that question while his note has not gone out yet;
        after that only a remark with something in it does, since each addition sends him a new note."""
        if kind not in ("vague", "statement") or _in_group(user_id):
            return False
        open_ = self.kb.recent_pending(user_id, config.PENDING_MERGE_S)
        return bool(open_) and (open_["noted"] == 0 or len(triage.content(text)) >= 6)

    def _rate_limited(self, user_id: str) -> bool:
        now = time.time()
        stamps = [t for t in self.recent.get(user_id, []) if now - t < 60]
        stamps.append(now)
        self.recent[user_id] = stamps
        return len(stamps) > 8

    def _recent_question(self, user_id: str) -> str | None:
        last = self.last_question.get(user_id)
        return last[1] if last and time.time() - last[0] <= 3600 else None

    def _escalate(self, user_id: str, *, explicit: bool) -> list[Out]:
        question = self._recent_question(user_id)
        if not question:
            return [Out(user_id, "把你的问题再发一遍吧，我转给 " + config.OWNER_NAME + "。")] if explicit else []
        dup = next((p for p in self.kb.open_pending(200)
                    if p["user_id"] == user_id and question in p["question"].split("\n")), None)
        if dup:
            return [Out(user_id, f"已经转给 {config.OWNER_NAME} 了，他看到会回复你 🙏")]
        if not _in_group(user_id):
            # One question sent as several messages reaches Waldo as one note (due_notes), and the asker
            # is told it was passed on once.
            open_ = self.kb.recent_pending(user_id, config.PENDING_MERGE_S)
            if open_:
                self.kb.append_pending(open_["id"], question)
                if open_["noted"] == 0:
                    return [Out(user_id, f"好的，会和你前面的问题一起转给 {config.OWNER_NAME} 🙏")] if explicit else []
                return [Out(user_id, f"收到，已经补充给 {config.OWNER_NAME} 🙏")]
        cap = config.PENDING_DAILY
        if cap and self.kb.pending_since(user_id, time.time() - 86400) >= cap:
            # One person sending question after question would fill the owner's chat.
            return [Out(user_id, triage.reply("capped", n=cap))]
        pid = self.kb.add_pending(user_id, question, noted=_in_group(user_id) and bool(self.owner_pc))
        if _in_group(user_id) and self.owner_pc:
            # Asked in a group: the owner is asked right there (pcwx @-s him, at most once per group per
            # cooldown), and his reply @-ing the asker is learned as the answer (pcwx.owner_reply).
            return [Out(user_id, f"这个问题我还答不上来 🙏\n📘 Monash Hub：{config.HUB_SITE}\n"
                                 f"{MAMO_ARCHIVE}\n"
                                 f"已经请 {config.OWNER_NAME} 来回答：", mention_owner=True,
                        note=self._note(pid, user_id, question))]
        later = ("他看到后会回复你" if _can_push(user_id) else "他补充答案后，你再给我发任意一条消息就能看到")
        outs = [Out(user_id, (f"好的，已经转给 {config.OWNER_NAME}，{later} 🙏" if explicit else
                              f"这个问题我还答不上来 🙏 已经转给 {config.OWNER_NAME}，{later}。\n"
                              f"📘 Monash Hub：{config.HUB_SITE}\n{MAMO_ARCHIVE}"))]
        return outs

    def forward_web(self, user_id: str, question: str, detail: str = "", asked: bool = False) -> bool:
        """Put a question from the website or the App in the 待答 list. True when it is waiting for the
        owner. It gets its own number (no merging with the visitor's other questions) and its note goes
        out with the next due_notes."""
        owner_topic = detail.startswith(FORWARD_DETAIL)
        if self.kb.user_mode(user_id):
            return False
        if asked:                        # they pressed 转人工: only noise and adverts are held back
            owner_topic = triage.screen_early(question) not in ("noise", "ad", "abuse")
        if config.SCREEN and not owner_topic and (triage.screen_early(question) or triage.screen_miss(question)):
            return False
        if any(p["user_id"] == user_id and p["question"] == question for p in self.kb.open_pending(200)):
            return True
        since = time.time() - 86400
        if config.PENDING_DAILY and self.kb.pending_since(user_id, since) >= config.PENDING_DAILY:
            return False
        self.kb.add_pending(user_id, question, noted=False)
        return True

    def due_notes(self, now: float | None = None) -> list[Out]:
        """The notes to Waldo for questions nothing has been added to for PENDING_QUIET_S seconds: each
        one has every line the person sent that the bot could not answer, and what else they said then."""
        now = now or time.time()
        outs = []
        due = self.kb.due_pending(config.PENDING_QUIET_S, now)
        web = [p for p in due if p["user_id"].startswith("web:")]
        if web and now - float(self.kb.kv_get("web_noted_at") or 0) >= config.WEB_NOTE_GAP_S:
            self.kb.kv_set("web_noted_at", str(now))
        else:
            due, web = [p for p in due if p not in web], []      # they stay unnoted until the gap is over
        if len(web) > 1:
            due = [p for p in due if p not in web]
            for p in web:
                self.kb.mark_noted(p["id"], p["parts"])
            outs.extend(Out(a, self._web_digest(web)) for a in self.note_targets())
        for p in due:
            self.kb.mark_noted(p["id"], p["parts"])
            lines = p["question"].split("\n")
            around = [q for q in self.kb.said_between(p["user_id"], p["created_at"] - 300, now) if q not in lines]
            note = self._note(p["id"], p["user_id"], p["question"], around[-5:], again=p["noted"] > 0)
            outs.extend(Out(a, note) for a in self.note_targets())
        return outs

    @staticmethod
    def _web_digest(rows: list) -> str:
        listed = "\n".join(f"#{p['id']} {p['question'][:80]}" for p in rows[:20])
        more = f"\n另有 {len(rows) - 20} 条，发「待答」查看" if len(rows) > 20 else ""
        return f"❓ 网站/App 有 {len(rows)} 个问题等你回复\n{listed}{more}\n\n回复「答 编号 你的答案」，「忽略 编号」跳过。"

    @staticmethod
    def _note(pid: int, user_id: str, question: str, around: list[str] = (), again: bool = False) -> str:
        n = question.count("\n") + 1
        head = f"❓ 待答 #{pid}（来自 {_short(user_id)}" + ("，有补充" if again else "") + (f"，{n} 句" if n > 1 else "") + "）"
        said = ("\n\n同一时间还说了（机器人答过）：\n" + "\n".join(f"· {q}" for q in around)) if around else ""
        keep = "会发给对方（几句合起来的不记成问答）" if n > 1 else "会发给对方并记住这组问答"
        return (f"{head}\n{question}{said}\n\n回复「答 {pid} 你的答案」{keep}；「忽略 {pid}」跳过。"
                f"\n也可以直接回一句话当答案；不想再收到此人回复「不转 {pid}」或「拉黑 {pid}」")

    def note_targets(self) -> list[str]:
        # An admin on the 公众号 can use the commands but cannot be pushed to; a note queued for them
        # would turn up in front of the answer to their next question.
        return [self.owner_pc] if self.owner_pc else sorted(a for a in self.admins if not a.startswith("mp:"))

    # -- admins (issue #4) ----------------------------------------------------------------------------
    def _pair(self, user_id: str, code: str, is_admin: bool) -> list[Out]:
        if not self._pairing:
            return [Out(user_id, "现在没有可用的配对码，请让管理员先发「管理员 配对」。")]
        code_now, expires = self._pairing
        if time.time() > expires:
            self._pairing = None
            return [Out(user_id, "配对码已经过期了，请让管理员重新发「管理员 配对」。")]
        if not secrets.compare_digest(code, code_now):
            self._pair_fails += 1
            if self._pair_fails >= PAIR_MAX_TRIES:
                self._pairing = None     # a six-digit code must not be guessable by trying
            return [Out(user_id, "配对码不对。")]
        self._pairing = None
        if is_admin:
            return [Out(user_id, "你已经是管理员了。")]
        others = self.note_targets()
        self.admins.add(user_id)
        self.kb.kv_set("admins", ",".join(saved_admins(self.kb) + [user_id]))
        self.kb.log(user_id, "配对", "command", "admin added")
        outs = [Out(user_id, "✅ 你现在是管理员了，发「管理」查看命令。")]
        outs.extend(Out(a, f"🔑 {_short(user_id)} 用配对码成为了管理员。不是你邀请的话，发「管理员」查看并删掉。")
                    for a in others)
        return outs

    def _admins_command(self, rest: str) -> str:
        saved = saved_admins(self.kb)
        if rest == "配对":
            self._pairing, self._pair_fails = (f"{secrets.randbelow(10 ** 6):06d}", time.time() + PAIR_TTL_S), 0
            return (f"🔑 配对码：{self._pairing[0]}（{PAIR_TTL_S // 60} 分钟内有效，只能用一次）\n"
                    f"让对方用自己的微信私聊 MonashGuide，或者给公众号发「配对 {self._pairing[0]}」。")
        everyone = sorted(self.admins | ({self.owner_pc} if self.owner_pc else set()))
        m = re.match(r"^删\s*(\d+)$", rest)
        if m:
            i = int(m.group(1))
            if not 1 <= i <= len(everyone):
                return f"没有第 {i} 个管理员，发「管理员」查看序号。"
            who = everyone[i - 1]
            if who not in saved:
                return "这个管理员不是配对加进来的（扫码的主人或 WXBOT_OWNER_WXID），不能在这里删。"
            self.kb.kv_set("admins", ",".join(a for a in saved if a != who))
            self.admins.discard(who)
            return f"🗑 已删除管理员 {_short(who)}"
        if rest:
            return "格式：管理员 / 管理员 配对 / 管理员 删 序号"
        lines = []
        for i, a in enumerate(everyone, 1):
            how = ("配对加入" if a in saved else "WXBOT_OWNER_WXID" if a == self.owner_pc else "扫码的主人")
            lines.append(f"{i}. {_short(a)}（{how}）")
        return "管理员：\n" + "\n".join(lines) + "\n\n「管理员 配对」加一个，「管理员 删 序号」删一个。"

    # -- what went unanswered (issue #8) ---------------------------------------------------------------
    def near_misses(self, days: int = 7) -> str | None:
        """The owner's view of what the matching could not do: questions nobody answered (with the Q&A
        each almost hit, and the 也问 to send), and questions answered with "你问的是不是…". None when
        there was nothing of the kind."""
        kb = self.kb
        lines = []
        misses = kb.misses(days)
        if misses:
            lines.append(f"近 {days} 天答不上来的问题（按次数）：")
            for question, n in misses:
                line = f"· {n}× {question}"
                top = (kb.match_qa(question, limit=1) or [None])[0]
                if top and top.score >= config.QA_STRONG:
                    line += f"，现在能答了（#{top.id}）"
                elif top and top.score >= config.QA_NEAR:
                    line += f"，差一点命中 #{top.id}「{top.phrase}」({top.score:.2f})，可以发「也问 {top.id} {question}」"
                lines.append(line)
        unsure = kb.unsure_hits(days)
        if unsure:
            lines.append("拿不准才回答的（回了“你问的是不是…”）：")
            lines.extend(f"· {n}× {q} → #{i}「{(kb.phrases(i) or [''])[0]}」({s:.2f})" for q, n, i, s in unsure)
        held = kb.screened(days, ("vague", "statement", "general"))
        if held:
            # So a real question the screen held back does not go unnoticed.
            lines.append(f"没转给你的（近 {days} 天共拦下 {kb.screened_count(days)} 条，这里只列像问题的）：")
            lines.extend(f"· {n}× {q}" for q, _, n in held)
        if not lines:
            return None
        lines.append("答得不对的，用「教」或「也问」补上；换个词就答不上的，用「同义词 词=词」。")
        return "\n".join(lines)

    def forward_summary(self, days: int = 7) -> str | None:
        """For the weekly digest: how many questions reached the owner and how many he skipped. What he
        skips is mostly what should not have reached him, so those are the cases to add to triage."""
        sent = self.kb.forward_stats(days)
        total = sum(sent.values())
        if not total:
            return None
        done = sent["answered"] + sent["ignored"]
        share = f"，忽略的占处理过的 {sent['ignored'] * 100 // done}%" if done else ""
        lines = [f"近 {days} 天转给你 {total} 条：回答 {sent['answered']}，忽略 {sent['ignored']}，"
                 f"还没处理 {sent['open']}{share}"]
        ignored = self.kb.ignored_questions(days)
        if ignored:
            lines.append("你忽略的（像这样的可以告诉我以后别转）：")
            lines.extend(f"· {q[:40]}" for q in ignored)
        return "\n".join(lines)

    def qa_drift_summary(self, qa_dir: Path | None = None, limit: int = 8) -> str | None:
        """For the weekly digest: owner Q&As edited or taught on the bot that are not yet synced to qa/*.json."""
        if qa_dir is None:
            db_row = self.kb.db.execute("PRAGMA database_list").fetchone()
            db_path = Path(db_row[2]).resolve() if db_row and db_row[2] else None
            if not db_path or not db_path.is_relative_to(config.ROOT.resolve()):
                return None
        root = qa_dir or (config.ROOT / "qa")
        if not root.is_dir():
            return None
        items = [it for f in sorted(root.glob("*.json")) for it in json.loads(f.read_text(encoding="utf-8"))]
        if not items:
            return None
        diff = self.kb.diff_qa(items)
        live_newer = diff["live_newer"]
        newer_ids = {qa_id for qa_id, _ in live_newer}
        file_ahead = [x for x in diff["differs"] if x[0] not in newer_ids]
        live_only = diff["live_only"]
        if not (live_newer or file_ahead or live_only):
            return None
        lines = ["知识库与仓库差异（qa-diff）："]
        if live_only:
            lines.append(f"· 线上新增、尚未导回 qa/*.json：{len(live_only)} 条")
            lines.extend(f"  - #{qa_id} {first[:36]}" for qa_id, first in live_only[:limit])
        if live_newer:
            lines.append(f"· 线上改过、与仓库不一致：{len(live_newer)} 条")
            lines.extend(f"  - #{qa_id} {first[:36]}" for qa_id, first in live_newer[:limit])
        if file_ahead:
            lines.append(f"· 仅仓库文件有改动、待导入线上：{len(file_ahead)} 条")
            lines.extend(f"  - #{qa_id} {first[:36]}" for qa_id, first in file_ahead[:limit])
        lines.append("可运行 python -m wxbot qa-diff qa/*.json 核对并同步回仓库。")
        return "\n".join(lines)

    def learn(self, asker: str, answer: str) -> int | None:
        """The owner answered an asker himself (in the group): close their latest open question and
        remember the pair. Returns the new Q&A id, or None when the asker had nothing open."""
        p = next((r for r in reversed(self.kb.open_pending(500)) if r["user_id"] == asker), None)
        if not p or not answer.strip():
            return None
        qa_id = self.kb.add_qa(p["question"], answer.strip())
        self.kb.close_pending(p["id"], "answered", qa_id)
        self.kb.log(asker, p["question"], "learned", f"qa#{qa_id}")
        return qa_id

    # -- what the owner says without a command (teach.py) --------------------------------------------
    async def _owner_note(self, user_id: str, text: str, quoted: str = "") -> str | None:
        """Knowledge in a plain message from the owner, or the answer to a waiting question. None when the
        message is a question (he is trying the bot), a greeting or a thanks: those go on as before."""
        low = text.lower().strip(" !！。.~")
        if (not text or sign_off(text) or is_greeting(text) or is_about_me(text) or human_request(text) is not None or low in FORGET
                or _PAIR.match(text) or squeeze(text).isdigit()):
            return None
        note = teach.parse(text)
        waiting = self.kb.open_pending(50)
        pid = teach.which_pending(text, [(r["id"], r["question"]) for r in waiting]) if waiting else None
        if pid and not _ENDS_ASKING.search(text):
            # It repeats a waiting question and says more than it: the answer, even with a 哪里 in it
            # ("生活费一个月 2000 到 3000 马币，看住哪里"). The same or a shorter line is him trying the bot.
            asked = next(r["question"] for r in waiting if r["id"] == pid)
            if len(squeeze(text)) > len(squeeze(asked)) + 3:
                return await self._command("答", f"{pid} {text}")
        if note is None:
            # Too short to be knowledge ("可以", "没有上限"): only ever the answer to something waiting.
            if teach.asks(text) or not waiting or not squeeze(text):
                return None
            return self._ask_which(user_id, text, None, waiting)
        if note.guessed and waiting:
            if len(waiting) == 1 and time.time() - waiting[0]["created_at"] < 7200:
                # He was just told about it, and this may well be his reply. A wrong guess would send the
                # line to a stranger, so one digit settles it.
                return self._ask_which(user_id, text, note, waiting)
        # When an LLM is configured, check existing Q&As (phrasings + answers + RAG) so a plain note
        # either enriches a related Q&A or gets clean student phrasings instead of a 15-char prefix.
        if self.http is not None and admin_nlp.llm_configured():
            smart = await admin_nlp.analyze_owner_note(self.http, self.kb, text, quoted=quoted, rag_inst=self.rag)
            if smart is not None:
                return await self._present_admin_intent(user_id, smart, raw_text=text)
        return self._remember(user_id, note)

    def _ask_which(self, user_id: str, text: str, note: teach.Note | None, waiting: list) -> str:
        if len(waiting) == 1:
            p = waiting[0]
            self._choice[user_id] = {"kind": "confirm", "pid": p["id"], "text": text, "note": note, "at": time.time()}
            asked = p["question"].replace("\n", " / ")
            return (f"这句是回答待答 #{p['id']}「{asked}」吗？\n回 1：是，发给对方并记住\n"
                    + ("回 2：不是，记成新知识\n" if note else "") + "回 0：都不是")
        recent = waiting[-5:]
        self._choice[user_id] = {"kind": "which", "ids": [r["id"] for r in waiting], "text": text, "note": note,
                                 "at": time.time()}
        lines = "\n".join(f"#{r['id']} {r['question'].replace(chr(10), ' / ')[:40]}" for r in recent)
        return (f"这句是回答哪一条？回编号就行：\n{lines}\n"
                + ("回 0：都不是，记成新知识" if note else "回 0：都不是"))

    def _remember(self, user_id: str, note: teach.Note) -> str:
        """Store what the owner said. When a pair about the same thing exists he chooses, with one digit,
        between replacing its answer, adding to it and keeping both."""
        kb = self.kb
        found = kb.match_qa(note.question, limit=2)
        qa_id = None
        if found and found[0].score >= config.QA_STRONG and clear_lead(found, config.QA_MARGIN):
            qa_id = found[0].id
        elif note.guessed:
            # A guessed phrasing is just the first clause; also check full answer text so supplements to an
            # existing topic (e.g. "续签包括了续 i-Kad...") still find #11「签证怎么续签」 even without an LLM.
            by_ans = kb.match_qa(note.answer, limit=2)
            if by_ans and by_ans[0].score >= config.QA_WEAK:
                qa_id = by_ans[0].id
            else:
                full_hits = kb.search_qa_full(note.answer, limit=1)
                if full_hits:
                    qa_id = full_hits[0]
        if qa_id is not None:
            row = kb.get_qa(qa_id)
            if squeeze(row["answer"]) == squeeze(note.answer):
                return f"#{qa_id} 已经是这个答案了，没有改动"
            self._choice[user_id] = {"kind": "merge", "id": qa_id, "note": note, "at": time.time()}
            first = (kb.phrases(qa_id) or [""])[0]
            old = row["answer"] if len(row["answer"]) <= 120 else row["answer"][:120] + "…"
            return (f"这条和 #{qa_id}「{first}」像是同一件事\n现在的答案：{old}\n\n"
                    "回 1：换成新的\n回 2：接在现有答案后面\n回 3：另存一条\n回 0：不记")
        return self._create(user_id, note)

    def _create(self, user_id: str, note: teach.Note) -> str:
        qa_id = self.kb.add_qa(note.question, note.answer, note.url)
        for phrase in note.more:
            self.kb.add_phrase(qa_id, phrase)
        self._sync_qa(qa_id, check_merges=True)
        self._undo[user_id] = ("delete", qa_id)
        hint = (f"\n\n问法是我从这句话里取的，不合适就发「把 #{qa_id} 的问法改成 …」，记错了回「撤销」" if note.guessed
                else "\n\n记错了回「撤销」")
        return (f"✅ 记住了 #{qa_id}\n问：{note.question}\n答：{note.answer}"
                + (f"\n🔗 {note.url}" if note.url else "") + hint)

    # -- admin natural-language assistant (admin_nlp.py) ---------------------------------------------
    async def _admin_natural(self, user_id: str, text: str, quoted: str = "") -> str | None:
        """Interpret natural-language admin help or management requests. Only ever called for admins."""
        intent = admin_nlp.rule_intent(text)
        if intent is None:
            intent = await admin_nlp.llm_intent(self.http, self.kb, text, quoted=quoted, rag_inst=self.rag)
        if intent is None:
            return None
        return await self._present_admin_intent(user_id, intent, raw_text=text)

    async def _present_admin_intent(self, user_id: str, intent: dict, *, raw_text: str = "") -> str | None:
        act = intent["action"]
        if act == "help":
            return ADMIN_HELP if intent.get("topic") == "all" else intent["reply"]
        if act == "run":
            return await self._command(intent["cmd"], intent.get("rest", ""))
        if act == "confirm_delete_qa":
            qa_id = intent["id"]
            row = self.kb.get_qa(qa_id)
            if not row:
                return f"没有 #{qa_id} 这组问答"
            first = (self.kb.phrases(qa_id) or [""])[0]
            body = row["answer"] if len(row["answer"]) <= 150 else row["answer"][:150] + "…"
            self._choice[user_id] = {"kind": "admin_delete_qa", "id": qa_id, "at": time.time()}
            return f"确定要删除 #{qa_id} 吗？\n问：{first}\n答：{body}\n\n回 1：确认删除\n回 0：取消"
        if act == "confirm_set_phrases":
            qa_id = intent["id"]
            row = self.kb.get_qa(qa_id)
            if not row:
                return f"没有 #{qa_id} 这组问答"
            old_phrases = self.kb.phrases(qa_id)
            new_phrases = intent["phrases"]
            replace = intent.get("replace", True)
            final = new_phrases if replace else list(dict.fromkeys(old_phrases + new_phrases))
            self._choice[user_id] = {"kind": "admin_set_phrases", "id": qa_id, "phrases": final, "at": time.time()}
            return (f"确认修改 #{qa_id} 的触发问法？\n"
                    f"原问法：{' / '.join(old_phrases)}\n"
                    f"新问法：{' / '.join(final)}\n\n回 1：确认修改\n回 0：取消")
        if act in ("confirm_append_qa", "confirm_update_qa"):
            qa_id = intent["id"]
            row = self.kb.get_qa(qa_id)
            if not row:
                return f"没有 #{qa_id} 这组问答"
            new_ans = (f"{row['answer']}\n{intent['addition']}" if act == "confirm_append_qa" else intent["answer"])
            url = intent.get("url")
            add_phrases = intent.get("add_phrases") or []
            alt_phrases = intent.get("alt_phrases") or []
            first = (self.kb.phrases(qa_id) or [""])[0]
            old = row["answer"] if len(row["answer"]) <= 150 else row["answer"][:150] + "…"
            preview = new_ans if len(new_ans) <= 240 else new_ans[:240] + "…"
            self._choice[user_id] = {
                "kind": "admin_update_qa", "id": qa_id, "answer": new_ans, "url": url,
                "add_phrases": add_phrases, "alt_phrases": alt_phrases, "raw_text": raw_text, "at": time.time(),
            }
            extra_p = f"\n同时补充问法：{' / '.join(add_phrases)}" if add_phrases else ""
            alt_opt = "\n回 2：不改旧条，另存为一条新问答" if alt_phrases else ""
            return (f"确认修改 #{qa_id}「{first}」？\n原答案：{old}\n改后：{preview}{extra_p}"
                    + (f"\n🔗 {url}" if url else "") + f"\n\n回 1：确认修改{alt_opt}\n回 0：取消")
        if act == "confirm_add_qa":
            phrases = intent.get("phrases") or [intent["question"]]
            related_id = intent.get("related_id")
            rel_row = self.kb.get_qa(related_id) if related_id else None
            self._choice[user_id] = {
                "kind": "admin_add_qa", "question": phrases[0], "phrases": phrases,
                "answer": intent["answer"], "url": intent.get("url"),
                "related_id": related_id if rel_row else None, "at": time.time(),
            }
            rel_opt = ""
            if rel_row:
                rel_first = (self.kb.phrases(related_id) or [""])[0]
                rel_opt = f"\n回 2：改为补充到相近的 #{related_id}「{rel_first}」后面"
            return (f"确认新增这条问答？\n问法：{' / '.join(phrases)}\n答：{intent['answer']}"
                    + (f"\n🔗 {intent['url']}" if intent.get("url") else "")
                    + f"\n\n回 1：确认记住{rel_opt}\n回 0：取消")
        if act == "confirm_cmd":
            self._choice[user_id] = {"kind": "admin_cmd", "cmd": intent["cmd"], "rest": intent["rest"],
                                     "at": time.time()}
            cmd_line = f"{intent['cmd']} {intent['rest']}".strip()
            return f"确认执行：{intent['summary']}\n（对应命令：{cmd_line}）\n\n回 1：确认执行\n回 0：取消"
        return None

    async def _picked(self, user_id: str, text: str) -> str | None:
        """The owner's digit after the bot asked him to choose. Anything else drops the question."""
        choice = self._choice.pop(user_id, None)
        digits = text.strip().lstrip("#")
        if not choice or time.time() - choice["at"] > CHOICE_TTL_S or not digits.isdigit():
            return None
        n, note, kb = int(digits), choice.get("note"), self.kb
        kb.note_event("owner_choice", choice.get("id") or choice.get("related_id"), kind=choice["kind"], pick=n,
                      waited_s=round(time.time() - choice["at"], 1))
        if choice["kind"] == "admin_delete_qa":
            if n != 1:
                return "好，已取消"
            qa_id = choice["id"]
            row = kb.get_qa(qa_id)
            if not row:
                return f"#{qa_id} 已经不在了"
            phrases = kb.phrases(qa_id)
            kb.delete_qa(qa_id)
            self._sync_qa(qa_id)
            self._undo[user_id] = ("recreate", phrases, row["answer"], row["url"], qa_id)
            return f"🗑 #{qa_id} 已删除\n\n删错了回「撤销」可以恢复"
        if choice["kind"] == "admin_set_phrases":
            if n != 1:
                return "好，已取消"
            qa_id = choice["id"]
            if not kb.get_qa(qa_id):
                return f"#{qa_id} 已经不在了"
            old_phrases = kb.phrases(qa_id)
            kb.set_phrases(qa_id, choice["phrases"])
            self._sync_qa(qa_id)
            self._undo[user_id] = ("restore_phrases", qa_id, old_phrases)
            return f"✅ #{qa_id} 的触发问法已更新为：{' / '.join(choice['phrases'])}\n\n改错了回「撤销」"
        if choice["kind"] == "admin_update_qa":
            if n == 2 and choice.get("alt_phrases"):
                phrases = choice["alt_phrases"]
                qa_id = kb.add_qa(phrases[0], choice.get("raw_text") or choice["answer"], choice["url"])
                for p in phrases[1:]:
                    kb.add_phrase(qa_id, p)
                self._sync_qa(qa_id, check_merges=True)
                self._undo[user_id] = ("delete", qa_id)
                return f"✅ 另存为新问答 #{qa_id}\n问法：{' / '.join(phrases)}\n\n记错了回「撤销」"
            if n != 1:
                return "好，已取消"
            qa_id = choice["id"]
            row = kb.get_qa(qa_id)
            if not row:
                return f"#{qa_id} 已经不在了"
            kb.update_qa(qa_id, choice["answer"], choice["url"])
            have = {squeeze(x) for x in kb.phrases(qa_id)}
            added_p = []
            for p in choice.get("add_phrases") or []:
                if squeeze(p) not in have:
                    kb.add_phrase(qa_id, p)
                    have.add(squeeze(p))
                    added_p.append(p)
            self._sync_qa(qa_id)
            self._undo[user_id] = ("restore", qa_id, row["answer"], row["url"])
            extra = f"\n同时补充了问法：{' / '.join(added_p)}" if added_p else ""
            return f"✅ #{qa_id} 已更新\n答：{choice['answer']}{extra}\n\n改错了回「撤销」"
        if choice["kind"] == "admin_add_qa":
            if n == 2 and choice.get("related_id"):
                qa_id = choice["related_id"]
                row = kb.get_qa(qa_id)
                if not row:
                    return f"#{qa_id} 已经不在了"
                merged = f"{row['answer']}\n{choice['answer']}"
                kb.update_qa(qa_id, merged, choice["url"])
                self._sync_qa(qa_id)
                self._undo[user_id] = ("restore", qa_id, row["answer"], row["url"])
                return f"✅ 已补充到 #{qa_id} 后面\n答：{merged}\n\n改错了回「撤销」"
            if n != 1:
                return "好，已取消"
            phrases = choice.get("phrases") or [choice["question"]]
            qa_id = kb.add_qa(phrases[0], choice["answer"], choice["url"])
            for p in phrases[1:]:
                kb.add_phrase(qa_id, p)
            self._sync_qa(qa_id, check_merges=True)
            self._undo[user_id] = ("delete", qa_id)
            return f"✅ 记住了 #{qa_id}\n问法：{' / '.join(phrases)}\n答：{choice['answer']}\n\n记错了回「撤销」"
        if choice["kind"] == "admin_cmd":
            if n != 1:
                return "好，已取消"
            return await self._command(choice["cmd"], choice["rest"])
        if choice["kind"] == "merge":
            qa_id = choice["id"]
            row = kb.get_qa(qa_id)
            if n == 3:
                return self._create(user_id, note)
            if n in (1, 2) and row:
                answer = note.answer if n == 1 else f"{row['answer']}\n{note.answer}"
                kb.update_qa(qa_id, answer, note.url)
                self._sync_qa(qa_id)
                self._undo[user_id] = ("restore", qa_id, row["answer"], row["url"])
                return (f"✅ #{qa_id} 的答案" + ("换成新的了" if n == 1 else "后面加上了这句") + f"\n答：{answer}"
                        "\n\n不对就回「撤销」")
            return "好，没有改动"
        if choice["kind"] == "confirm":
            if n == 1:
                return await self._command("答", f"{choice['pid']} {choice['text']}")
            return self._remember(user_id, note) if n == 2 and note else "好，没有改动"
        if n in choice["ids"]:
            return await self._command("答", f"{n} {choice['text']}")
        if n == 0 and note:
            return self._remember(user_id, note)
        return "好，没有改动" if n == 0 else f"没有待答 #{n}，这句先不处理"

    def _review(self, rest: str) -> str:
        """「复查」 lists the reminders; 「复查 12 2027-02-01」 sets one, 「复查 12 不用」 drops it."""
        kb = self.kb
        if not rest.strip():
            rows = kb.upcoming_reviews()
            if not rows:
                return "还没有设复查提醒。答案会过期的（比如人数、今年的日期），发「复查 编号 日期」，到时候 22:00 汇总里会提醒你"
            return "复查提醒（按时间）：\n" + "\n".join(
                f"· {_day(r['review_after'])} #{r['id']} {r['question'][:30]}" for r in rows)
        m = _ID.match(rest)
        when = review_time(m.group(2)) if m and m.group(2).strip() else None
        if not m or when is None:
            return "格式：复查 编号 日期或多久，比如「复查 12 2027-02-01」「复查 12 3个月」，取消就「复查 12 不用」"
        n = int(m.group(1))
        if not kb.set_review(n, when or None):
            return f"没有 #{n} 这组问答"
        kb.kv_set(f"review_shown.{n}", "")              # a new date is reminded on that date, not a week later
        return f"好，#{n} 不再提醒复查" if not when else f"⏰ #{n} 会在 {_day(when)} 的 22:00 汇总里提醒你复查"

    def _undo_last(self, user_id: str) -> str:
        last = self._undo.pop(user_id, None)
        if not last:
            return "没有可以撤销的（只能撤销刚才自动记下或者改过的那一条）"
        if last[0] == "recreate":
            target = last[4] if len(last) > 4 else None
        else:
            target = None if last[0] == "revision" else last[1]
        self.kb.note_event("undo", target, what=last[0])
        if last[0] == "delete":
            ok = self.kb.delete_qa(last[1])
            if ok:
                self._sync_qa(last[1])
            return f"🗑 已撤销，#{last[1]} 删掉了" if ok else f"#{last[1]} 已经不在了"
        if last[0] == "recreate":
            phrases, answer, url = last[1:4]
            old_id = last[4] if len(last) > 4 else None
            qa_id = self.kb.add_qa(phrases[0] if phrases else "", answer, url, qa_id=old_id)
            for p in phrases[1:]:
                self.kb.add_phrase(qa_id, p)
            self._sync_qa(qa_id)
            return f"↩️ 已恢复删除的问答 #{qa_id}" if qa_id == old_id else f"↩️ 已恢复删除的问答（新编号 #{qa_id}）"
        if last[0] == "revision":
            got = self.kb.restore_revision(last[1])
            if not got:
                return "这个旧版本已经不在了，发「历史 编号」看看还有哪些"
            self._sync_qa(got[0])
            return f"↩️ #{got[0]} 恢复成回滚前的样子了"
        if last[0] == "restore_phrases":
            _, qa_id, old_phrases = last
            ok = self.kb.set_phrases(qa_id, old_phrases)
            if ok:
                self._sync_qa(qa_id)
            return f"↩️ #{qa_id} 的问法恢复成原来的了" if ok else f"#{qa_id} 已经不在了"
        _, qa_id, answer, url = last
        ok = self.kb.update_qa(qa_id, answer, url)
        if ok:
            self._sync_qa(qa_id)
        return f"↩️ #{qa_id} 恢复成原来的答案了" if ok else f"#{qa_id} 已经不在了"

    def _ignore(self, rest: str) -> str:
        """「忽略 12」, 「忽略 12 13 14」, 「忽略 12-20」 or 「忽略 全部」: any number of waiting questions at once."""
        ids = teach.numbers(rest)
        if ids is None:
            return "格式：忽略 编号 [编号 …]，或者「忽略 全部」"
        waiting = {r["id"] for r in self.kb.open_pending(100000)}
        if not ids:
            if not waiting:
                return "没有待答问题 👍"
            ids = sorted(waiting)
        done = [n for n in ids if n in waiting]
        for n in done:
            self.kb.close_pending(n, "ignored")
        missing = [n for n in ids if n not in waiting]
        if len(ids) == 1:
            return f"已跳过 #{ids[0]}" if done else f"#{ids[0]} 不在待答列表里"
        said = f"已跳过 {len(done)} 条：" + " ".join(f"#{n}" for n in done) if done else "一条都没跳过"
        return said + ("\n不在待答列表里：" + " ".join(f"#{n}" for n in missing) if missing else "")

    def _resolve_rule_target(self, raw: str) -> tuple[str | None, str, str | None]:
        """Resolve a pending id or raw wxid/user_id to (user_id, sample, error_msg)."""
        raw = raw.strip()
        if not raw:
            return None, "", None
        m = re.fullmatch(r"#?(\d+)", raw)
        if m:
            pid = int(m.group(1))
            p = self.kb.get_pending(pid)
            if not p:
                return None, "", f"没有待答 #{pid}（只能按待答编号，发「待答」可以查看）"
            sample = p["question"].replace("\n", " / ")[:40]
            return p["user_id"], sample, None
        if raw.startswith(("mp:", "pc:")) or "@" in raw:
            return raw, "", None
        if re.fullmatch(r"[A-Za-z0-9_-]{4,64}", raw):
            return f"pc:{raw}", "", None
        return None, "", None

    def _set_user_rule(self, mode: str, rest: str) -> str:
        cmd_name = "不转" if mode == "no_forward" else "拉黑"
        target, sample, err = self._resolve_rule_target(rest)
        if err:
            return err
        if not target:
            return f"格式：{cmd_name} 待答编号（如「{cmd_name} 12」），也可以直接填微信 wxid"
        if self._is_admin_person(target):
            return "不能对管理员或你自己执行这个操作。"
        person = self.kb.set_user_rule(target, mode, sample=sample)
        closed = self.kb.close_user_pending(target)
        for uid in [k for k in self.last_question if person_key(k) == person]:
            self.last_question.pop(uid, None)
        label = _short_person(person)
        scope = "（私聊和群聊均生效）" if person.startswith("pc:") else ""
        extra = f"\n顺带关闭了 {closed} 条未处理待答。" if closed else ""
        if mode == "no_forward":
            return (f"🔇 已将 {label} 设为「不转人工」{scope}：机器人能答的照常答，答不上来不再转给你，也不再提转人工。"
                    f"{extra}\n发「黑名单」查看或解除；想彻底不理睬发「拉黑 {rest.lstrip('#')}」。")
        return (f"🚫 已拉黑 {label}{scope}：机器人将完全忽略此人的所有消息，不再回复也不再转给你。"
                f"{extra}\n发「黑名单」查看或解除。")

    def _list_user_rules(self) -> str:
        rows = self.kb.list_user_rules()
        if not rows:
            return "黑名单里没有人 👍"
        lines = [f"黑名单 / 不转人工（共 {len(rows)} 人）："]
        for i, r in enumerate(rows, 1):
            tag = "不转人工" if r["mode"] == "no_forward" else "彻底拉黑"
            day = time.strftime("%Y-%m-%d", time.localtime(r["created_at"]))
            sample = f" — {r['sample']}" if r["sample"] else ""
            lines.append(f"{i}. [{tag}] {_short_person(r['person'])}（{day}）{sample}")
        lines.append("\n发「解除 序号」恢复正常；发「拉黑 编号」可升级为彻底拉黑。")
        return "\n".join(lines)

    def _remove_user_rule(self, rest: str) -> str:
        rest = rest.strip()
        if not rest:
            return "格式：解除 序号（发「黑名单」查看序号），或「解除 #待答编号」"
        rows = self.kb.list_user_rules()
        person = None
        if rest.startswith("#") and rest[1:].isdigit():
            p = self.kb.get_pending(int(rest[1:]))
            if not p:
                return f"没有待答 {rest}"
            person = person_key(p["user_id"])
        elif rest.isdigit():
            idx = int(rest)
            if 1 <= idx <= len(rows):
                person = rows[idx - 1]["person"]
            else:
                p = self.kb.get_pending(idx)
                if p and self.kb.user_mode(p["user_id"]):
                    person = person_key(p["user_id"])
                else:
                    return f"黑名单里没有第 {idx} 项，发「黑名单」查看序号。"
        else:
            target, _, err = self._resolve_rule_target(rest)
            if err:
                return err
            person = person_key(target) if target else None
        if not person or not self.kb.remove_user_rule(person):
            return "这个人不在黑名单里，发「黑名单」查看。"
        return f"✅ 已解除对 {_short_person(person)} 的限制，恢复正常服务。"

    # -- nightly 22:00 auto-KB digest & optimisation proposals ----------------------------------------
    def auto_digest(self, since: float) -> str | None:
        """Nightly summary of Q&As auto-added since `since` and open optimisation proposals."""
        added = self.kb.auto_qa_since(since)
        dropped = self._drop_conflicting_phrases()
        stale = self._stale_answers()
        crosscheck.queue_proposals(self.kb, stale)
        all_props = self.kb.open_proposals(20)
        # Crosscheck proposals are surfaced once in the nightly digest (still available via 「建议」).
        props = [
            p for p in all_props
            if not self.kb.kv_get(f"crosscheck_prop_shown.{p['id']}")
        ]
        for p in props:
            if p["reason"].startswith(crosscheck.PROPOSAL_PREFIX):
                self.kb.kv_set(f"crosscheck_prop_shown.{p['id']}", "1")
        queued_keys = {
            (p["qa_id"], p["reason"])
            for p in all_props
            if p["reason"].startswith(crosscheck.PROPOSAL_PREFIX)
        }
        stale_only = [f for f in stale if (f.qa_id, crosscheck.proposal_reason(f)) not in queued_keys]
        now = time.time()
        # Shown once; if nothing is done about it, it comes back in a week, not every night. The date itself
        # stays, so a new answer (update_qa) still counts as the check.
        due = [r for r in self.kb.due_reviews(now)
               if now - float(self.kb.kv_get(f"review_shown.{r['id']}") or 0) >= REVIEW_AGAIN_S]
        for r in due:
            self.kb.kv_set(f"review_shown.{r['id']}", str(int(now)))
        if not added and not props and not dropped and not stale_only and not due:
            return None
        lines = ["🌙 今日知识库动态（22:00 汇总）"]
        if added:
            lines.append(f"\n【已自动补充（{len(added)} 条）】")
            for r in added:
                tag = "官网摘录" if r["source"] == "auto_web" else "AI 生活参考"
                snippet = r["answer"].replace("\n", " ")[:70]
                if len(r["answer"]) > 70:
                    snippet += "…"
                url = f"\n  🔗 {r['url']}" if r["url"] else ""
                lines.append(f"· #{r['id']} [{tag}] {r['question']} → {snippet}{url}")
        if props:
            lines.append(f"\n【待你确认的优化建议（{len(props)} 条）】")
            lines.extend(self._fmt_proposal(p) for p in props)
        if dropped:
            lines.append(f"\n【已自动驳回（{len(dropped)} 条）】")
            lines.extend(dropped)
        if stale_only:
            lines.append(f"\n【可能过期的问答（{len(stale_only)} 条，和官网说的不一样）】")
            for f in stale_only:
                link = f"\n  🔗 {f.url}" if f.url else ""
                lines.append(f"· #{f.qa_id}「{f.ours[:50]}」\n  官网：「{f.theirs[:60]}」{link}")
        if due:
            lines.append(f"\n【到了复查时间的问答（{len(due)} 条）】")
            for r in due:
                lines.append(f"· #{r['id']} {r['question'][:30]}\n  答：{r['answer'].replace(chr(10), ' ')[:60]}")
        hints = []
        if added:
            hints.append("自动补充有不妥可直接说「把 #编号 删掉」或「把 #编号 改成 …」")
        if stale_only:
            hints.append("问答过期了就发「改 编号 新答案」，没过期不用管，同一处不会再提")
        if props:
            hints.append("优化建议回复「采纳 P编号」「采纳 全部」生效，或「驳回 P编号」跳过")
        if due:
            hints.append("要复查的改了答案就算复查过了，还对就发「复查 编号 下次日期」，不用再提醒就「复查 编号 不用」，不处理的一周后再提醒")
        lines.append("\n" + "；".join(hints) + "。")
        return "\n".join(lines)

    def _stale_answers(self) -> list[crosscheck.Finding]:
        """Tonight's share of taught answers compared with the official pages (crosscheck.py)."""
        if self.rag is not None:
            retriever = self.rag.retriever
        elif chunks.built(self.kb):
            retriever = Retriever(self.kb, None)
        else:
            return []
        return crosscheck.nightly(self.kb, retriever)

    def _drop_conflicting_phrases(self) -> list[str]:
        """Close the suggested phrasings that would take questions other pairs answer now, with why."""
        out = []
        for p in self.kb.open_proposals(50):
            if p["kind"] != "add_phrase" or not p["phrase"] or not self.kb.get_qa(p["qa_id"]):
                continue
            taken = self.kb.phrase_conflicts(p["qa_id"], p["phrase"], self.kb.answered_by_others(p["qa_id"]))
            if taken:
                self.kb.close_proposal(p["id"], "rejected", via="auto")
                out.append(f"P{p['id']} 给 #{p['qa_id']} 加「{p['phrase'][:20]}」：{_conflict_note(taken, show=2)}")
        return out

    @staticmethod
    def _fmt_proposal(p) -> str:
        label = {"add_phrase": "补充问法", "update_qa": "优化答案", "merge_qa": "合并问答"}.get(p["kind"], p["kind"])
        extra = ""
        if p["kind"] == "update_qa" and p["answer"]:
            preview = p["answer"].replace("\n", " ")[:80]
            extra = f"\n  建议新答案：{preview}" + ("…" if len(p["answer"]) > 80 else "")
            if p["url"]:
                extra += f"\n  🔗 {p['url']}"
        return f"P{p['id']} [{label}] {p['reason']}{extra}"

    def _list_proposals(self, rest: str = "") -> str:
        arg = rest.strip()
        if arg:
            m = re.fullmatch(r"[Pp#]?(\d+)", arg)
            if not m:
                return "格式：建议，或「建议 P编号」看完整内容"
            pid = int(m.group(1))
            p = self.kb.get_proposal(pid)
            if not p:
                return f"没有编号为 P{pid} 的建议。"
            status_label = {"open": "待确认", "approved": "已采纳", "rejected": "已驳回"}.get(p["status"], p["status"])
            kind_label = {"add_phrase": "补充问法", "update_qa": "优化答案", "merge_qa": "合并问答"}.get(p["kind"], p["kind"])
            main_q = (self.kb.phrases(p["qa_id"]) or [""])[0]
            lines = [f"P{p['id']} [{kind_label} · {status_label}] #{p['qa_id']}「{main_q}」", f"原因：{p['reason']}"]
            if p["kind"] == "update_qa" and p["answer"]:
                lines.append(f"\n建议新答案：\n{p['answer']}")
                if p["url"]:
                    lines.append(f"🔗 {p['url']}")
            elif p["kind"] == "add_phrase" and p["phrase"]:
                lines.append(f"建议新增问法：{p['phrase']}")
            elif p["kind"] == "merge_qa" and p["other_qa_id"]:
                lines.append(f"合并旧问答：#{p['other_qa_id']}")
            if p["status"] == "open":
                lines.append(f"\n回复「采纳 P{p['id']}」生效，或「驳回 P{p['id']}」跳过。")
            return "\n".join(lines)
        props = self.kb.open_proposals(20)
        if not props:
            return "目前没有待确认的优化建议 👍"
        body = "\n".join(self._fmt_proposal(p) for p in props)
        return f"待确认的优化建议（{len(props)} 条）：\n{body}\n\n回复「建议 P编号」看完整内容，「采纳 P编号」「采纳 全部」生效，或「驳回 P编号」忽略。"

    def _apply_one_proposal(self, p, via: str = "single") -> str | None:
        kb = self.kb
        kind, qa_id = p["kind"], p["qa_id"]
        row = kb.get_qa(qa_id)
        if not row:
            kb.close_proposal(p["id"], "rejected", via="auto")
            return f"P{p['id']} 目标问答 #{qa_id} 已不存在，已跳过"
        if kind == "add_phrase":
            # Checked again: pairs taught since the proposal was made may now be the ones it takes from.
            taken = kb.phrase_conflicts(qa_id, p["phrase"], kb.answered_by_others(qa_id)) if p["phrase"] else []
            if taken:
                kb.close_proposal(p["id"], "rejected", via="auto")
                return f"P{p['id']} 没有采纳：{_conflict_note(taken)}"
            if p["phrase"] and p["phrase"] not in kb.phrases(qa_id):
                kb.add_phrase(qa_id, p["phrase"])
                self._sync_qa(qa_id)
            kb.close_proposal(p["id"], "approved", via=via)
            return f"✅ P{p['id']} 已给 #{qa_id} 新增问法「{p['phrase']}」"
        if kind == "update_qa":
            self._undo[self._who] = ("restore", qa_id, row["answer"], row["url"])
            kb.update_qa(qa_id, p["answer"], p["url"])
            self._sync_qa(qa_id)
            kb.close_proposal(p["id"], "approved", via=via)
            return f"✅ P{p['id']} 已更新 #{qa_id}（不对可回「撤销」）"
        if kind == "merge_qa":
            other_id = p["other_qa_id"]
            other = kb.get_qa(other_id) if other_id else None
            if not other:
                kb.close_proposal(p["id"], "rejected", via="auto")
                return f"P{p['id']} 旧问答 #{other_id} 已不存在，已跳过"
            old_phrases = kb.phrases(other_id)
            have = {squeeze(x) for x in kb.phrases(qa_id)}
            for ph in old_phrases:
                if squeeze(ph) not in have:
                    kb.add_phrase(qa_id, ph)
                    have.add(squeeze(ph))
            kb.delete_qa(other_id)
            self._sync_qa(qa_id)
            self._sync_qa(other_id)
            self._undo[self._who] = ("recreate", old_phrases, other["answer"], other["url"], other_id)
            kb.close_proposal(p["id"], "approved", via=via)
            return f"✅ P{p['id']} 已把 #{other_id} 的问法合并到 #{qa_id} 并删掉旧条目（不对可回「撤销」）"
        return None

    def _handle_proposals(self, approve: bool, rest: str) -> str:
        word = "采纳" if approve else "驳回"
        rest = rest.strip()
        if not rest:
            return f"格式：{word} P编号（如「{word} P1」），或「{word} 全部」"
        if rest.lower() in ("全部", "所有", "all"):
            props = self.kb.open_proposals(100)
            if not props:
                return "没有待确认的优化建议 👍"
            if not approve:
                for p in props:
                    self.kb.close_proposal(p["id"], "rejected", via="bulk")
                return f"已驳回全部 {len(props)} 条优化建议"
            results = [self._apply_one_proposal(p, via="bulk") for p in props]
            return "\n".join(r for r in results if r)
        ids = [int(n) for n in re.findall(r"[Pp#]?(\d+)", rest)]
        if not ids:
            return f"格式：{word} P编号（如「{word} P1」），或「{word} 全部」"
        out = []
        for pid in dict.fromkeys(ids):
            p = self.kb.get_proposal(pid)
            if not p or p["status"] != "open":
                out.append(f"没有待确认的建议 P{pid}")
                continue
            if approve:
                res = self._apply_one_proposal(p)
                if res:
                    out.append(res)
            else:
                self.kb.close_proposal(pid, "rejected")
                out.append(f"已驳回 P{pid}")
        return "\n".join(out)

    # -- admin commands ---------------------------------------------------------------------------
    async def _command(self, cmd: str, rest: str) -> str:
        kb = self.kb
        if cmd in ("管理", "管理帮助"):
            return ADMIN_HELP

        if cmd == "记":
            note = teach.parse(rest, force=True)
            return self._remember(self._who, note) if note else "格式：记 想让我记住的话"
        if cmd == "忽略":
            return self._ignore(rest)
        if cmd in ("建议", "优化建议"):
            return self._list_proposals(rest)
        if cmd == "采纳":
            return self._handle_proposals(True, rest)
        if cmd == "驳回":
            return self._handle_proposals(False, rest)
        if cmd in ("不转", "不转此人", "不转发"):
            return self._set_user_rule("no_forward", rest)
        if cmd in ("拉黑", "屏蔽", "不理"):
            return self._set_user_rule("muted", rest)
        if cmd in ("黑名单", "屏蔽列表"):
            return self._list_user_rules()
        if cmd in ("解除", "解封", "取消拉黑"):
            return self._remove_user_rule(rest)

        if cmd == "复查":
            return self._review(rest)

        if cmd == "教":
            if "|" not in rest and "｜" not in rest and "\n" not in rest:
                return "格式：教 问题 | 答案 [| 链接]"
            q, a = (re.split(r"\s*[|｜]\s*", rest, maxsplit=1) if re.search(r"[|｜]", rest) else rest.split("\n", 1))
            answer, url = _split_answer(a)
            if not q.strip() or not answer:
                return "问题和答案都不能为空。格式：教 问题 | 答案 [| 链接]"
            conflict = kb.check_qa_conflict(q.strip(), answer)
            if conflict["kind"] == "duplicate_answer":
                return (f"⚠️ 答案和 #{conflict['qa_id']}「{conflict['question']}」完全一致，未重复新增。"
                        f"想补问法请发「也问 {conflict['qa_id']} {q.strip()}」。")
            qa_id = kb.add_qa(q.strip(), answer, url)
            self._sync_qa(qa_id, check_merges=True)
            warn = ""
            if conflict["kind"] == "possible_missing_supersede":
                warn = (f"\n⚠️ 提醒：这条和 #{conflict['qa_id']}「{conflict['question']}」高度相似；"
                        f"如果是更新旧规则，建议改用「改 {conflict['qa_id']} 新答案」并「删 {qa_id}」。")
            return (f"✅ 记住了 #{qa_id}\n问：{q.strip()}\n答：{answer}" + (f"\n🔗 {url}" if url else "")
                    + warn + f"\n\n换个说法也想命中，就发「也问 {qa_id} 另一种问法」。")

        if cmd in ("也问", "不问", "改", "删", "删数据", "看", "答", "忽略", "删文", "历史", "回滚"):
            m = _ID.match(rest)
            if not m:
                return f"格式：{cmd} 编号 …"
            n, body = int(m.group(1)), m.group(2).strip()

            if cmd == "也问":
                if not body:
                    return "格式：也问 编号 另一种问法"
                taken = kb.phrase_conflicts(n, body, kb.answered_by_others(n)) if kb.get_qa(n) else []
                ok = kb.add_phrase(n, body)
                if ok:
                    self._sync_qa(n)
                if not ok:
                    return f"没有 #{n} 这组问答"
                # His command is kept, but he hears what it changes, and how to take it back.
                warn = f"\n⚠️ 注意：{_conflict_note(taken)}\n不想这样就发「不问 {n} {body}」。" if taken else ""
                return f"✅ #{n} 多了一种问法：{body}{warn}"
            if cmd == "不问":
                if not body:
                    return "格式：不问 编号 问法"
                ok = kb.delete_phrase(n, body)
                if ok:
                    self._sync_qa(n)
                return f"✅ #{n} 不再认「{body}」" if ok else \
                    f"#{n} 没有「{body}」这种问法（第一种问法不能去，发「看 {n}」查看）"
            if cmd == "改":
                answer, url = _split_answer(body)
                if not answer:
                    return "格式：改 编号 新答案 [| 链接]"
                row = kb.get_qa(n)
                ok = kb.update_qa(n, answer, url)
                if ok:
                    self._sync_qa(n)
                    self._undo[self._who] = ("restore", n, row["answer"], row["url"])
                return f"✅ #{n} 已更新（改错了回「撤销」）" if ok else f"没有 #{n} 这组问答"
            if cmd == "删":
                row, phrases = kb.get_qa(n), kb.phrases(n)
                ok = kb.delete_qa(n)
                if ok:
                    self._sync_qa(n)
                    self._undo[self._who] = ("recreate", phrases, row["answer"], row["url"], n)
                return f"🗑 #{n} 已删除（删错了回「撤销」）" if ok else f"没有 #{n} 这组问答"
            if cmd == "历史":
                return _history_text(kb, n)
            if cmd == "回滚":
                revs = kb.history(n)
                pick = int(body) if body.isdigit() else 1
                if not revs:
                    return f"#{n} 没有旧版本可以回滚"
                if not 1 <= pick <= len(revs):
                    return f"#{n} 只有 {len(revs)} 个旧版本，发「历史 {n}」看看"
                existed = kb.get_qa(n) is not None
                qa_id, replaced = kb.restore_revision(revs[pick - 1]["id"])
                self._sync_qa(qa_id)
                if replaced:
                    self._undo[self._who] = ("revision", replaced)
                elif not existed:
                    self._undo[self._who] = ("delete", qa_id)
                row = kb.get_qa(qa_id)
                return f"↩️ #{qa_id} 换回了第 {pick} 个旧版本\n答：{row['answer']}\n\n不对就回「撤销」"
            if cmd == "看":
                row = kb.get_qa(n)
                olds = len(kb.history(n))
                if not row:
                    return f"#{n} 已经删掉了，发「回滚 {n}」可以恢复" if olds else f"没有 #{n} 这组问答"
                phrases = "\n".join(f"· {p}" for p in kb.phrases(n))
                return f"#{n}（命中 {row['hits']} 次）\n问法：\n{phrases}\n答：{row['answer']}" + \
                    (f"\n🔗 {row['url']}" if row["url"] else "") + \
                    (f"\n⏰ {_day(row['review_after'])} 提醒复查" if row["review_after"] else "") + \
                    (f"\n\n有 {olds} 个旧版本，发「历史 {n}」查看" if olds else "")
            if cmd == "删数据":
                p = kb.get_pending(n)
                if not p:
                    return f"没有待答 #{n}（只能按待答编号删，「待答」里能看到）"
                self.last_question.pop(p["user_id"], None)
                return f"🗑 已删除 {_short(p['user_id'])} 的 {kb.forget_user(p['user_id'])} 条记录"
            if cmd == "删文":
                return f"🗑 文章 #{n} 已移除" if kb.delete_article(n) else f"没有文章 #{n}"
            if cmd == "忽略":
                p = kb.get_pending(n)
                if not p or p["status"] != "open":
                    return f"#{n} 不在待答列表里"
                kb.close_pending(n, "ignored")
                return f"已跳过 #{n}"
            if cmd == "答":
                p = kb.get_pending(n)
                if not p:
                    return f"没有待答 #{n}"
                answer, url = _split_answer(body)
                if not answer:
                    return "格式：答 编号 答案 [| 链接]"
                merged = "\n" in p["question"]
                if merged:
                    # Several messages are not one phrasing a later question would match.
                    qa_id = None
                    kb.close_pending(n, "answered")
                elif p["status"] == "answered" and p["qa_id"] and kb.update_qa(p["qa_id"], answer, url):
                    # Answering the same question again corrects the answer instead of adding a second Q&A.
                    qa_id = p["qa_id"]
                    self._sync_qa(qa_id)
                else:
                    qa_id = kb.add_qa(p["question"], answer, url)
                    kb.close_pending(n, "answered", qa_id)
                    self._sync_qa(qa_id, check_merges=True)
                asked = p["question"].replace("\n", " / ")
                reply = f"关于你问的「{asked}」，{config.OWNER_NAME} 的回复：\n{answer}" + (f"\n🔗 {url}" if url else "")
                self._deferred.append(Out(p["user_id"], self._with_hub(reply, asked.replace(" / ", " "))))
                if merged:
                    return ("✅ 已回复提问人。这条是几句合起来的，没有记成问答；想让机器人以后会答，用「教 问题 | 答案」。"
                            if _can_push(p["user_id"]) else
                            f"✅ 已记下回复。{_unpushed(p['user_id'])}。这条是几句合起来的，没有记成问答。")
                if _can_push(p["user_id"]):
                    return f"✅ 已回复提问人，并记为问答 #{qa_id}"
                return f"✅ 已记为问答 #{qa_id}。{_unpushed(p['user_id'])}。"

        if cmd == "查":
            if not rest:
                return "格式：查 关键词"
            lines = []
            for m in kb.match_qa(rest, limit=5):
                lines.append(f"#{m.id} {m.score:.2f}  {m.phrase}")
            for m in kb.match_articles(rest, limit=3):
                lines.append(f"文章#{m.id} {m.score:.2f}  {m.phrase}")
            return "\n".join(lines) if lines else "知识库里没有相关内容"

        if cmd == "试":
            if not rest:
                return "格式：试 问题"
            reply, route, detail = await self.answer(rest)
            return f"[来源：{route} {detail}]\n{reply or '（答不上来 → 会转给你）'}"

        if cmd == "待答":
            rows = kb.open_pending()
            if not rows:
                return "没有待答问题 👍"
            return "\n".join(f"#{r['id']}（{_short(r['user_id'])}，{_waited(r['created_at'])}）{r['question'].replace(chr(10), ' / ')}"
                             for r in rows)

        if cmd == "列表":
            page = int(rest) if rest.isdigit() and int(rest) > 0 else 1
            total = kb.count("qa")
            rows = kb.list_qa(offset=(page - 1) * 20, limit=20)
            if not rows:
                return "还没有教过的问答" if not total else f"没有第 {page} 页（共 {total} 组）"
            pages = (total + 19) // 20
            lines = [f"#{r['id']}（命中 {r['hits']}）{r['question']}" for r in rows]
            more = f"\n发「列表 {page + 1}」看下一页" if page < pages else ""
            return f"问答第 {page}/{pages} 页，共 {total} 组：\n" + "\n".join(lines) + more

        if cmd == "收录":
            url_m = mamo.ARTICLE_URL.search(rest)
            if not url_m:
                return "格式：收录 https://mp.weixin.qq.com/s/..."
            topic = hubpost.topic_from_words(rest[url_m.end():])
            try:
                art_id, art = await mamo.add_article(self.http, kb, url_m.group(0))
            except Exception as exc:
                return f"收录失败：{exc}"
            if chunks.built(kb):
                # The 6-hour sync would index it too; doing it now lets the RAG answer quote it today.
                spawn(chunks.build(kb, None, self._embedder(), sources=("article",)))
            reply = f"✅ 已收录文章 #{art_id}：{art['title']}"
            if config.GITHUB_TOKEN:
                spawn(self._to_hub(art, topic))
                reply += "\n正在加到 Monash Hub，好了会告诉你"
            return reply

        if cmd == "关注语":
            if not rest:
                current = kb.kv_get("mp_welcome")
                return f"当前关注语：\n{current}" if current else "还没设置关注语。格式：关注语 欢迎关注马莫百科…"
            kb.kv_set("mp_welcome", rest)
            return "✅ 关注语已更新（新关注的人会先看到这段，再看到机器人的使用说明）"

        if cmd == "未命中":
            days = int(rest) if rest.isdigit() and 0 < int(rest) <= 365 else 7
            return self.near_misses(days) or f"近 {days} 天每个问题都答上了 👍"

        if cmd == "同义词":
            if not rest:
                groups = kb.synonyms()
                return ("同义词：\n" + "\n".join("· " + " = ".join(g) for g in groups) if groups
                        else "还没有同义词。格式：同义词 签证=visa=EMGS")
            m = re.match(r"^删\s*(\S+)$", rest)
            if m:
                return f"🗑 已移除同义词 {m.group(1)}" if kb.remove_synonym(m.group(1)) else f"没有同义词 {m.group(1)}"
            group = kb.add_synonyms(re.split(r"\s*[=＝，,]\s*", rest))
            if len(group) < 2:
                return "格式：同义词 签证=visa=EMGS（至少两个词）"
            return "✅ 这些词现在算同一个词：" + " = ".join(group)

        if cmd == "管理员":
            return self._admins_command(rest)

        if cmd == "统计":
            day = time.time() - 86400
            routes = kb.db.execute("SELECT route, COUNT(*) FROM log WHERE at>? AND route!='command' GROUP BY route",
                                   (day,)).fetchall()
            r = "，".join(f"{a} {b}" for a, b in routes) or "无"
            expired = kb.expired_outbox(config.OUTBOX_DAYS * 86400)
            stale = f"\n超过 {config.OUTBOX_DAYS:g} 天没送出、已作废的回复：{expired} 条" if expired else ""
            sent = kb.forward_stats(30)
            forwarded = (f"\n近 30 天转给你 {sum(sent.values())} 条：回答 {sent['answered']}，忽略 {sent['ignored']}，"
                         f"还没处理 {sent['open']}") if sum(sent.values()) else ""
            return (f"问答 {kb.count('qa')} 组（{kb.count('qa_phrase')} 种问法），文章 {kb.count('article')} 篇，"
                    f"联系人 {kb.count('contact')} 个，待答 {len(kb.open_pending(999))} 个\n近 24 小时：{r}"
                    + forwarded + stale)

        return ADMIN_HELP
