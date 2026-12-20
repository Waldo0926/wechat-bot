"""Which messages are worth the owner's time. Pure functions, no I/O.

Before this, every message the rules and the RAG mode could not answer became a 待答 note: "哈哈哈你好可爱",
"怎么办", "asdfgh", swearing, adverts, "有人吗". The owner's call (2026-11-16): those must not reach him.
A message is forwarded only when it reads like a question someone could answer.

Two stages, because the knowledge base should still get the first try at anything that might be a question:

* screen_early(text): noise, swearing, small talk, adverts, "anyone there?" and requests to do graded work.
  These never reach the knowledge base, so a loose match cannot turn them into "你问的是不是…".
* screen_miss(text): asked only after nothing could answer. Too short to act on ("怎么办"), a general
  chatbot request ("帮我翻译一下"), or a remark with neither a question in it nor anything about study.

Both return a kind (a key of REPLY) or None. None means: forward it.
When in doubt this lets the message through. A real question that is not forwarded is worse than a silly one
that is, and the asker can always answer 「人工」.
"""
from __future__ import annotations

import re

from . import config

_UNIT_CODE = re.compile(r"(?<![a-z])[a-z]{3,4}\s?-?\s?\d{4}(?!\d)")
_DEGREE_CODE = re.compile(r"(?<![a-z0-9])[a-z]\d{4}(?!\d)")
_WX_EMOJI = re.compile(r"\[[^\[\]]{1,4}\]|\[[A-Za-z]{2,12}\]")
_LINK = re.compile(r"https?://\S+|www\.\S+")

# Words that place a message in what the bot is for. STRONG ones settle it on their own; the single
# characters in WEAK turn up in small talk too ("吃了吗"), so they only count for longer remarks.
STRONG = (
    "monash 莫纳什 蒙纳士 蒙纳什 马莫 学校 大学 校区 校园 学院 课程 选课 退课 换课 加课 上课 网课 课表 学分 学费 费用 "
    "缴费 交费 付款 退款 押金 签证 准证 护照 入境 宿舍 住宿 租房 公寓 房租 考试 补考 成绩 挂科 重修 毕业 学位 "
    "入学 报到 注册 申请 录取 雅思 托福 语言班 语言课 专业 转学 转校 转专业 转学分 交换 奖学金 作业 论文 延期 "
    "图书馆 食堂 餐厅 交通 机场 接机 保险 银行 电话卡 医院 诊所 体检 疫苗 学期 开学 放假 假期 实习 工作 兼职 "
    "证明 成绩单 邮箱 账号 密码 打印 健身房 社团 马来西亚 大马 澳洲 澳大利亚 墨尔本 吉隆坡 双威 学生证 行李 "
    "老师 教授 导师 辅导员 中介 顾问 咨询 服务 收费 公众号 微信群 进群 加群 新生 家长 孩子 预科 本科 硕士 "
    "研究生 博士 排名 就业 offer coe emgs eval moodle wes allocate handbook okta sunway clayton caulfield "
    "wam gpa unit units course degree major minor semester exam quiz assignment visa fee fees hostel "
    "accommodation enrol enroll enrolment timetable lecture tutorial workshop lab tutor lecturer census "
    "intermission deferral extension scholarship orientation library campus student passport insurance "
    "wifi eduroam vpn email ielts pte toefl mufy foundation diploma bachelor master phd credit transfer "
    "exchange graduation transcript appeal attendance shuttle grab panopto elective electives prerequisite "
    "prerequisites prohibition mpu mdac ikad "
    "申诉 投诉 特殊考虑 缓考 请假 病假 出勤 考勤 签到 学号 学籍 休学 退学 复学 留学 读书 上学 生活费 汇款 换汇 开户 "
    "手机卡 流量 外卖 快递 超市 交通卡 打车 地铁 巴士 公交 校车 治安 安全 天气 气候 衣服 插座 转换插头 时差 "
    # missed in the 2026-12 misses export, where these questions were counted as out of scope
    "寒假 暑假 选修 必修 辅修 先修 前置课 互斥 it部门"
).split()
WEAK = tuple("课 住 吃 钱 群 考 学 校 费 签 证 读 班".split())
_STRONG_ZH = tuple(w for w in STRONG if not w.isascii())
# English words match whole words only: "example.com" is not about an exam.
_STRONG_EN = re.compile(r"(?<![a-z])(" + "|".join(sorted((re.escape(w) for w in STRONG if w.isascii()),
                                                         key=len, reverse=True)) + r")(?![a-z])")

# What makes a sentence a question or a request.
_ASK = re.compile(
    r"[?？]|吗|嘛|么|呢|什么|啥|怎么|怎样|如何|哪|几|多少|多久|多长|多大|是否|是不是|能不能|可不可以|可以不|"
    r"行不行|有没有|要不要|会不会|需不需要|用不用|为何|为什么|为啥|请问|想问|问下|问一下|想知道|想了解|了解一下|"
    r"咨询|求助|求推荐|推荐|介绍|告诉我|帮我|帮忙|麻烦|能否|可否|谁|何时|"
    r"\b(how|what|when|where|which|who|why|can|could|may|is|are|do|does|did|should|will|would|any)\b", re.I)

# Words that carry no content of their own: stripped before judging how much a message says.
_EMPTY = sorted((
    "请问 想问 问下 问一下 一下 你好 您好 老师 学长 学姐 同学 小助手 助手 机器人 那个 这个 这样 那样 就是 然后 "
    "所以 但是 可是 不过 还是 怎么办 怎么弄 怎么搞 怎么做 怎么样 怎么 如何 什么 为什么 为啥 多少 可以 能不能 "
    "可不可以 有没有 是不是 行不行 好不好 对不对 了解 知道 告诉 帮忙 帮我 麻烦 谢谢 的 了 吗 嘛 么 呢 啊 呀 吧 "
    "能行 行吗 哦 哈 啦 诶 欸 嗯 额 呃 我 你 您 他 她 它 们 啥"
).split(), key=len, reverse=True)
_EMPTY_RE = re.compile("|".join(map(re.escape, _EMPTY)))

_ABUSE = re.compile(
    r"傻逼|傻b|傻比|煞笔|沙比|(?<![a-z])sb(?![a-z])|智障|脑残|弱智|废物|^垃圾(机器人|东西|玩意)?$|垃圾(机器人|玩意)|辣鸡|"
    r"滚(吧|蛋|开|粗)|^滚$|去死|妈的|他妈|你妈|操你|草泥马|(?<![a-z])(cnm|nmsl|tmd|wtf|stfu)(?![a-z])|"
    r"你有病|有病$|是不是有病|神经病|狗屎|fuck|shit|bitch|idiot|stupid|什么(破|烂|垃圾)(机器人|玩意|东西)|"
    r"(你|机器人|助手|bot).{0,3}(蠢|笨|傻|没用|垃圾|烂|差劲|废)", re.I)

# Small talk that says nothing about study. Matched anywhere in a short message with no STRONG word.
_CHAT = re.compile(
    r"吃了(吗|没)|吃饭了(吗|没)|在干(嘛|吗|什么|啥)|干(嘛|吗)呢|你(好|真|太)?(可爱|聪明|厉害|棒|帅|漂亮|有趣|好玩)|"
    r"(爱|喜欢)你|想你了|想死你|么么|亲亲|抱抱|讲个?笑话|说个?笑话|唱(首|个)?歌|陪我(聊|说|玩)|聊(聊|会儿?)天|聊天吗|"
    r"好?无聊|好烦|烦死|无语|救命|啊这|绝了|笑死|几点了|星期几|礼拜几|今天几号|你(几岁|多大|叫什么名字)|"
    r"男的女的|你是(男|女)|有(男|女)朋友|单身|早安|午安|(新年|春节|中秋|国庆|圣诞|元旦|节日|生日|周末)快乐|"
    r"恭喜|加油|随便(问问|看看|聊聊)|你(吃|睡|累|忙|困)了?(吗|没|不)|睡了(吗|没)|在忙(吗|没)|猜猜|你猜", re.I)
# Messages that are small talk only when they are the whole message ("不是", "对").
_CHAT_WHOLE = re.compile(r"^(测试|tests?|testing|试一下|试试看|试试|没什么事?|没啥事?|没事|不是|是的|是|对的|对|不对|没有|有的|有|嗯呢|哦+|噢+|呵+|嘿+|嘻+|哈+|呜+|啊+|额+|呃+|唉+|"
                         r"哎+|emm+|hmm+|lol+|haha+|hehe+|ha+|yes|no|yep|nope|yeah|好吧好吧|行吧行吧)$", re.I)

# "anyone there?" / "why no reply": chasing, not a new question.
_NUDGE = re.compile(
    r"有人(在)?(吗|嘛|么|没)|人呢|在线等|急急|很急|好急|着急|快点|快一点|"
    r"(不|没)(回复|回我|回消息|理我|理人)|没有?人(回|理)|还没回|"
    r"(什么时候|多久|何时)(能|会|可以)?回|回(复)?(我|一下)|看到了?(吗|没)|收到了?(吗|没)|^喂+$|^(hello|hi)\?+$", re.I)

_AD = re.compile(
    r"加(我)?(微信|v信|vx|薇|威信|wx|qq|q)|(微信|vx|wx|薇信|v信|qq)\s*(号)?\s*[:：]?\s*[a-z0-9_-]{5,}|"
    r"专业代写|代写(论文|作业|essay)|刷单|日结|日赚|月入(过|上)?[0-9一二三五六八九十万千]|优惠券|点击(链接|领取)|免费领取?|"
    r"贷款|博彩|彩票|返利|招代理|低价出|包过|保过|枪手", re.I)

# Graded work is the student's own (the owner's rule: no feature that does it for them).
_CHEAT = re.compile(
    r"(帮|替|代)(我|忙|人)?(代)?(写|做|考|完成|搞定)(一下|下|个|篇|份|这个|这篇|这份|这道|这次|我的)*"
    r"(作业|论文|essay|assignment|quiz|考试|测验|报告|代码|题|project)|"
    r"(帮|替|代)(我|忙|人)?(代)?(签(到|一下|个到|一下课|课)?|打卡)|"
    r"(作业|quiz|测验|assignment)(的)?答案|求答案|答案(发|给)我|找(人)?代(写|考|做)|代写|代考|代做|代签(到|一下|个到|课)?|代打卡",
    re.I,
)
_CHEAT_POLICY = re.compile(r"学术不端|违规|违纪|处分|算不算|后果|政策|规定")

# Things a general chatbot does and this bot does not.
_GENERAL = re.compile(
    r"翻译|写一?(篇|段|首|封|个|份)|写(代码|程序|小说|诗|文案|简历|情书)|(?<![a-z])(python|java|c\+\+|javascript|sql)(?![a-z])|"
    r"(推荐|介绍).{0,4}(电影|电视剧|歌|音乐|小说|游戏|动漫|餐厅|美食|景点|旅游|酒店)|股票|基金|比特币|星座|算命|运势|"
    r"chatgpt|gpt|deepseek|画一?(张|幅|个)|生成(图片|一)|做(个|一个)?(ppt|表格)|解(一下)?这道题|"
    r"(世界|中国|美国)(上)?(最|第一)|谁是|是谁(发明|写|唱)|首都|总统|多少(公里|米|度)|怎么(减肥|赚钱|追|表白)", re.I)

REPLY = {
    "noise": "这条我没看懂 🙏 把问题打字说完整一点我才能查，比如「FIT2102 有期末考试吗」「学生签证怎么续签」",
    "vague": "能把问题说完整一点吗 🙏 比如是哪门课、哪件事、卡在哪一步，像「FIT2102 有期末考试吗」「怎么申请延期交作业」这样，我才好查",
    "chat": "我只会回答 Monash 相关的问题 😄 课程、学费、签证、宿舍这些可以直接问我",
    "abuse": "我只是个查资料的小助手 🙏 有 Monash 相关的问题可以直接问我，答不上的我会转给 {owner}",
    "cheat": "作业、quiz 和考试得自己完成，我不帮忙做也不给答案 🙏 想查课程要求、延期或者 special consideration 的政策可以问我",
    "general": "我不是聊天大模型，只回答 Monash 相关的问题 🙏 课程、学费、签证、宿舍这些可以直接问我",
    "statement": "这条我没看出要问什么 🙏 想问 Monash 相关的事就直接把问题发给我，比如「学费怎么交」；确实需要 {owner} 回复的话，回复「人工」",
    "nudge": "我在的 🙂 直接把问题发给我就行，比如「FIT2102 有期末考试吗」",
    "nudge_waiting": "已经转给 {owner} 了，他看到会回复你，不用重复发 🙏",
    "ad": "",
    "capped": "今天已经帮你转了 {n} 个问题给 {owner}，先等他回复吧 🙏 这期间可以在 Monash Hub 搜搜看：{site}",
}


REPLY_NO_FORWARD = {
    "abuse": "我只是个查资料的小助手 🙏 有 Monash 相关的问题可以直接问我",
    "statement": "这条我没看出要问什么 🙏 想问 Monash 相关的事就直接把问题发给我，比如「学费怎么交」",
}


def reply(kind: str, *, allow_forward: bool = True, **more: object) -> str:
    template = REPLY[kind] if allow_forward else REPLY_NO_FORWARD.get(kind, REPLY[kind])
    return template.format(owner=config.OWNER_NAME, site=config.HUB_SITE, **more)


def _plain(text: str) -> str:
    """Lower case, without WeChat emoji, links, punctuation or spaces."""
    return re.sub(r"[\W_]+", "", _LINK.sub("", _WX_EMOJI.sub("", text.lower())))


def has_code(text: str) -> bool:
    low = text.lower()
    return bool(_UNIT_CODE.search(low) or _DEGREE_CODE.search(low))


def on_topic(text: str, weak: bool = False) -> bool:
    low = _LINK.sub(" ", text.lower())
    if has_code(low) or any(w in low for w in _STRONG_ZH) or _STRONG_EN.search(low):
        return True
    return weak and any(w in low for w in WEAK)


def asks(text: str) -> bool:
    """Whether a message reads as a question or a request at all, not a remark."""
    return bool(_ASK.search(text))


def content(text: str) -> str:
    """What is left once greetings, question words and particles are taken out."""
    return _EMPTY_RE.sub("", _plain(text))


def _is_noise(plain: str) -> bool:
    if not plain:
        return False                          # only punctuation or emoji: sign_off and is_greeting own those
    if plain.isdigit():
        return True                           # "123", a phone or student number on its own
    if len(plain) >= 3 and len(set(plain)) == 1:
        return True                           # "啊啊啊啊", "jjjjj"
    if plain.isascii() and plain.isalpha() and len(plain) >= 4:
        # Keyboard mashing: no vowel at all, or a run along one keyboard row.
        if not re.search(r"[aeiouy]", plain):
            return True
        return any(plain in row or plain in row[::-1] for row in ("qwertyuiop", "asdfghjkl", "zxcvbnm")) \
            or bool(re.fullmatch(r"(asdf|qwer|zxcv|hjkl|jkl|fdsa|dsa|sdf)+[a-z]{0,2}", plain))
    return False


def screen_early(text: str) -> str | None:
    """noise | abuse | chat | ad | cheat | nudge for a message that is not a question for anyone; None otherwise."""
    plain = _plain(text)
    if _is_noise(plain):
        return "noise"
    topical = on_topic(text)
    if _AD.search(text) and not (topical and _ASK.search(text) and len(plain) < 40):
        return "ad"
    if _LINK.search(text) and not topical and not _ASK.search(_LINK.sub("", text)):
        return "ad"                            # a bare link from a stranger
    if _CHEAT.search(re.sub(r"\s+", "", text)) and not _CHEAT_POLICY.search(text):
        return "cheat"
    if len(plain) > 24:
        return None                            # long enough to be about something: let the knowledge try
    if _ABUSE.search(text) and not topical:
        return "abuse"
    if topical:
        return None
    if _NUDGE.search(text) and len(plain) <= 14:
        return "nudge"
    if _CHAT_WHOLE.match(plain) or (_CHAT.search(text) and len(plain) <= 16):
        return "chat"
    return None


def screen_miss(text: str) -> str | None:
    """vague | general | statement for a message nothing could answer and the owner should not get; None: forward."""
    early = screen_early(text)
    if early:
        return early
    plain = _plain(text)
    left = content(text)
    asks = bool(_ASK.search(text))
    if has_code(text):
        return None                            # "FIT2102" and anything about it is for the owner
    if not on_topic(text) and _GENERAL.search(text):
        return "general"
    # "怎么办", "可以吗", "这个呢": nothing to look up or to answer.
    # A keyword pair about study ("签证续签") is a search and still goes on; one bare word ("宿舍") is not.
    topical = on_topic(text)
    if (len(left) < 2 and not (asks and topical)) or (not asks and len(plain) <= 6 and (len(left) < 4 or not topical)):
        return "vague"
    if not asks and not on_topic(text, weak=True):
        return "statement"
    return None


_FOLLOWUP_LEAD = re.compile(
    r"^(?:然后|就是|但是|不过|可是|还是|好像|似乎|对了|okay|ok|而且|另外|所以|因为|不是|也就是说|那就是|那我|那他|那她|那现在|那如果|他要|她要|它要|他们说|她说|他说)",
    re.I,
)
_FOLLOWUP_DEICTIC = re.compile(r"哪一个|哪个|那里|这里|那儿|这儿|那个|这个")


def is_followup_fragment(text: str) -> bool:
    """Short continuation or deictic fragment that relies on an earlier message
    (e.g. '然后现在他要我交学费', '就是交学费的那里吗？', '好像没开始选', '选哪个咨询', 'okay 哪一个')."""
    plain = _plain(text)
    if not plain or has_code(plain):
        return False
    if len(plain) <= 14:
        if _FOLLOWUP_LEAD.match(plain):
            return True
        return len(plain) <= 8 and bool(_FOLLOWUP_DEICTIC.search(plain)) and len(content(text)) <= 5
    if len(plain) <= 36 and not on_topic(text):
        return bool(_FOLLOWUP_LEAD.match(plain) and _FOLLOWUP_DEICTIC.search(plain))
    return False
