# wechat-bot：马莫百科问答机器人

> 这是机器人实际部署所用的仓库，功能最新。[mumguide-wechat-bot](https://github.com/Waldo0926/mumguide-wechat-bot) 是早期的公开副本，可能落后于这里。令牌、聊天记录和部署数据不要放进 issue。

[![tests](https://github.com/Waldo0926/wechat-bot/actions/workflows/test.yml/badge.svg)](https://github.com/Waldo0926/wechat-bot/actions/workflows/test.yml)
[![在线率](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FWaldo0926%2Fuptime%2FHEAD%2Fapi%2Fmumguide-bot%2Fuptime.json)](https://waldo0926.github.io/uptime/history/mumguide-bot)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![aiohttp](https://img.shields.io/badge/aiohttp-3.9%2B-2C5BB4?logo=aiohttp&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL-003B57?logo=sqlite&logoColor=white)
![WeChat](https://img.shields.io/badge/WeChat-%E5%85%AC%E4%BC%97%E5%8F%B7%20%2B%20iLink-07C160?logo=wechat&logoColor=white)
![大模型：可选，只摘原文](https://img.shields.io/badge/%E5%A4%A7%E6%A8%A1%E5%9E%8B-%E5%8F%AF%E9%80%89%EF%BC%8C%E5%8F%AA%E6%91%98%E5%8E%9F%E6%96%87-lightgrey)
[![文档](https://img.shields.io/badge/%E6%96%87%E6%A1%A3-docs.sxwen.com-1e5eff)](https://docs.sxwen.com/zh-cn/wechat-bot/)

**中文** · [English](README.md)

「马莫百科」公众号（服务 Monash University Malaysia 的同学）的微信问答机器人。同学关注后直接发问，机器人用中文回答，**主路径靠规则，不用大模型、不花 token**，并附官网链接方便核对英文原文。可选 RAG 模式（代码默认关闭，线上从 2026-10-24 起打开）会在规则未命中时让免费大模型从同一批资料里挑选原句，由程序逐字核对后发出。答不上的问题转给作者，回复后发回提问人并写入知识库。

> 学生个人项目，与 Monash University 无官方隶属关系。涉及选课、毕业、签证的决定请以学校官方页面为准。

## 怎么用

1. 微信搜索并关注公众号 **马莫百科**。
2. 直接发送中文问题（如 `FIT2102 的先修课是什么`、`怎么申请 special consideration`），带课号更准。
3. 几秒内返回带官网链接与 Monash Hub 链接的回答。
4. 若未匹配到，问题会转给作者；受个人订阅号限制，作者回复会在你下次发消息时带出。

给同学看的使用说明：[docs.sxwen.com/zh-cn/wechat-bot](https://docs.sxwen.com/zh-cn/wechat-bot/)。

## 它怎么回答

询问成绩单申请方式时直接返回马来西亚校区指引；其他问题按顺序匹配：

1. **作者教过的问答**（`教 问题 | 答案`）：支持模糊匹配和追加问法（`也问`）。
2. **[Monash Hub](https://monashhub.secureview.tech)**（`POST /api/v1/ask?locale=zh`）：查询课程 Handbook 信息、官方 FAQ 与页面，并在下方附最多两条已解决的学生经验帖。
3. **马莫百科文章**：匹配公众号推文标题、摘要与正文，并转换学生常用词（Moodle → 学习平台、Allocate → 课表系统、学费 → 缴费）。

全部未命中时，`wxbot/triage.py` 先拦截闲聊、乱码、广告与代做请求（拦截记录列在「未命中」末尾以防误判）。真实提问会等待 `WXBOT_PENDING_QUIET_S`（90 秒）合并连续拆句成一条「待答 #N」发给作者（`答 N 答案` 发送并入库，多句合并提问不直接存库）。无专属 Hub 页面的回答统一附首页和 `/mamo`，不再把中文编进搜索网址。`python -m wxbot coverage` 可测试 `eval/common-questions.txt` 的覆盖缺口。

```text
同学 ──► 马莫百科 公众号 ──► https://wxbot.secureview.tech/mp（nginx）──► wxbot（aiohttp，127.0.0.1:8102）
                                                                              │
                                          ┌──────────────┬───────────────┬────┴────────────┐
                                          ▼              ▼               ▼                 ▼
                                    教过的问答       Monash Hub API    马莫百科文章     待发回复 / 待答
                                    （SQLite）     （127.0.0.1:8100）   （SQLite）        （SQLite）
作者 ◄──► 微信里的「WeChat ClawBot」对话（腾讯 iLink 长轮询；管理后台 + 告警）◄─────────────────┘
```

| 通道 | 谁用 | 原因 |
|---|---|---|
| 公众号消息回调 | 所有人 | 对外入口；未认证个人订阅号只能被动回复（5 秒内、2048 字节内、每条回一条） |
| iLink「ClawBot」（腾讯官方接口） | 仅作者 | 绑定扫码账号，无法拉群，用作管理后台和告警通道 |
| MonashGuide 个人号（`wxbot/pcwx.py`） | 群聊、私聊 | 群内被 @ 时回复（非官方小号，封号风险已知晓）；配置 `WXBOT_OWNER_WXID` 后转发待答并作告警备路 |

校历问题可以指定年份和教学期。机器人分别处理期中假、公共假期及期末考核结束日期。

## 为什么只许摘原句，不做普通的 RAG 机器人

多数聊天机器人（如 [CowAgent](https://github.com/zhayujie/CowAgent)）让模型自由生成回复。一项针对生成式搜索的人工审计（[EMNLP 2023 Findings](https://aclanthology.org/2023.findings-emnlp.467/)）发现，即便附带引用，也只有 51.5% 的句子完全受原文支持。对签证、选课与毕业问题，多编一步比不答更危险。

| | 让模型写回复 | 这个机器人 |
| --- | --- | --- |
| 回复从哪来 | 模型生成，附上来源 | 教过的问答、Handbook 字段、文章或从原文原样摘句 |
| 来源里没有的句子 | 可能发出去 | 逐字核对时删掉 |
| 什么都对不上 | 看提示词怎么写 | 转给人工 |
| 每条消息成本 | 调一次模型 | 规则零成本；可选模型仅用免费额度 |

[docs/EVAL.md](docs/EVAL.md) 实测结果（1177题，2026年12月15日，`r10-abstain-opt`，本地`gemma4:26b`回答，`bge-m3`检索）：

| | 结果 |
| --- | --- |
| 前5个片段里有正确资料 | 80%（835/1047） |
| 回答正确（`gemma4:26b`打分） | 83%（874/1047，95%区间81%至86%） |
| 回答正确（早期1208题`r7`换成`deepseek-flash`重新打分） | 79%（854/1081） |
| 资料无答案时没乱答、转给人工 | 87%（113/130，区间80%至92%） |
| 程序删掉至少一句摘句的模型调用 | 18%（188/1027） |
| 摘句全被拦截、转给人工的模型调用 | 2%（17/1027） |
| 超过公众号4秒限制的回复 | 1177题里4题 |

这1177题里有53道人工题（43道可答，10道无答案）和1124道由`eval-generate`按2026年12月15日最新资料生成的题目（合计1047道可答、130道应转人工），拒答率已从`r9-20261215`的62%提升到87%。看这些数字时有几点要注意：完整运行里回答和打分用的是同一个本地模型；在早先1208题评测中另从`r5`抽样60题用四个裁判交叉核对过，与`gemma4:26b`和`deepseek-flash`的一致率在86.7%至94.9%之间。线上用的`qwen/qwen3.8-27b`只在固定抽样的80题上跑过，见[docs/EVAL-models-80.md](docs/EVAL-models-80.md)。2026年10月规则与RAG对比的50题结果留在[docs/EVAL-50.md](docs/EVAL-50.md)。

## 规则优先，大模型只是可选

主路径用 `jieba` 分词 + 中文双字组 + IDF 加权匹配（`wxbot/kb.py`）。开启 `WXBOT_RAG=1`（线上使用 Groq 免费 `qwen/qwen3.8-27b`）后，仍先跑规则且课程/学位代码问题不进 RAG：

1. **混合检索**：词语重叠加本地 `bge-small-zh` 向量（或可选远程 GPU `bge-m3`/重排），RRF 融合。
2. **只摘原句**：免费 OpenAI 兼容模型（默认 `glm-4-flash`）从片段摘最多 4 句 `[编号] 原句`（`WXBOT_RAG_PICK=ids` 时仅返回句号 `[2.3]`），无答案回“这个我不确定”。
3. **逐字校验**：`wxbot/rag.py` 忽略空格后逐字核对原文、扩为整句、拦截依赖上下文的列表/断尾句、补全「此流程 / 是的 / 不」前缀问句、把澳洲规则单独放末尾；无可用摘句时压住弱匹配直接转人工。
4. **严守 4 秒预算**：公众号仅等待剩余时间预算，后台完成的调用缓存 7 天。

`eval/questions.jsonl`（50 道人工题）与 `eval-generate`（2026年12月15日刷新题库合共1177题）的评测方法见 [docs/EVAL.md](docs/EVAL.md) 与 [docs/OPERATIONS.zh-CN.md](docs/OPERATIONS.zh-CN.md) 第 10、11 节，支持随机盲评标注（`blind-export` / `blind-import`）、跨家族裁判复评与偏差校准（`eval-judge`、`judge-audit`）以及带精确 McNemar 检验的单因素消融对比（`eval --ablate`、`eval-ablate`）。

## 功能

- **课程与双校区规范**：复用 Monash Hub 校对中文（无译文只给英文原链），停开年份自动回退最近年份并说明，支持指定年份（`FIT2102 2026`），保留马来西亚优先规则。
- **免费学习工具答疑（`tools_docs`）**：自动索引 `monash-tools-docs` 公开中文文档（`WXBOT_TOOLS_DOCS_DIR`，跳过内部页面）并配合 `qa/tools-topics.json`，直接回答 Study Kit、签到助手、Ed Web 与 Monash Hub 的安装、用法和排错问题。
- **微信管理后台**：支持 `教`、`也问`/`不问`、`改`/`删`/`看`、20 版 `历史`/`回滚`、口语自然入库（`wxbot/teach.py`）、`复查` 提醒、`建议 P编号` 完整建议预览（`propose-update`）、周一 `本周小结` 中的 `qa-diff` 漂移提醒、`未命中` 缺口周报、`同义词`、`管理员` 配对与 `不转`/`拉黑`。完整命令表见 **[docs/REFERENCE.zh-CN.md#作者命令](docs/REFERENCE.zh-CN.md#作者命令)**。
- **运维与隐私**：ClawBot / MonashGuide 限频告警、`GET /health`（管理员不可达回 503）、每晚知识库备份、`WXBOT_LOG_DAYS`（90 天）自动清理，以及用户发「删除我的数据」即时清理全部个人记录。

## 需要知道的限制

- 个人未认证订阅号无法主动推送（[#11](https://github.com/Waldo0926/wechat-bot/issues/11)），待发回复超过 `WXBOT_OUTBOX_DAYS`（30 天）作废。
- ClawBot 无法入群（[#15](https://github.com/Waldo0926/wechat-bot/issues/15)），群聊通过非官方个人号 MonashGuide。
- iLink 会话定期过期，需运行 `python -m wxbot login` 重新扫码（见 [docs/OPERATIONS.zh-CN.md](docs/OPERATIONS.zh-CN.md)）。

## 快速开始（开发）

需要 Python 3.12：

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q                          # 1000+ 离线测试，无需联网
WXBOT_HOME=.scratch WXBOT_HUB_API=https://monashhub.secureview.tech/api/v1 \
  .venv/bin/python -m wxbot ask "FIT2102学什么"
```

核心环境变量：`WXBOT_HOME`、`WXBOT_HUB_API`、`WXBOT_MP_TOKEN`（默认端口 `8102`）、`WXBOT_RAG`（`0`）、`WXBOT_LLM_BASE` / `WXBOT_LLM_KEY`。完整参考见 **[docs/REFERENCE.zh-CN.md](docs/REFERENCE.zh-CN.md)**（[命令行子命令](docs/REFERENCE.zh-CN.md#命令行子命令)、[完整环境变量表](docs/REFERENCE.zh-CN.md#配置环境变量)）与 [.env.example](.env.example)。

## 目录结构

```text
wxbot/
  bot.py        运行时：扫码登录、iLink 长轮询、组装各模块
  mp.py         公众号消息服务（验签、重试去重、欢迎语、待发回复）
  brain.py      回答逻辑与作者命令（纯逻辑，不碰网络 I/O）
  kb.py         SQLite 存储与匹配索引（问答、文章、待答、待发、日志）
  hub.py        Monash Hub 客户端与消息排版
  hub_i18n.py   解析 Hub 前端的中文界面文案与 Handbook 术语表
  ilink.py      腾讯 iLink Bot API 客户端
  pcwx.py       MonashGuide 个人号（群聊），通过 jwping/wxbot
  mamo.py       马莫百科文章抓取与列表同步
  chunks.py     可选 RAG 模式的片段索引
  embed.py      本地句向量（onnxruntime，可选）
  retrieve.py   混合检索（词语重叠 + 向量，RRF 融合）
  llm.py        OpenAI 兼容聊天接口客户端（plain aiohttp）
  rag.py        RAG 提示词、原文校验、缓存与超时控制
  teach.py      作者免命令消息解析
  triage.py     未命中消息转发前筛选
  coverage.py   `coverage`：常见问题覆盖率检查
  evaluate.py   `eval`：对比规则与 RAG 在 eval/questions.jsonl 的表现
  alerts.py     向作者 ClawBot 推送日志告警（MonashGuide 作备路）
  tasks.py      spawn()：管理后台异步任务生命周期
eval/           评测题目与可选人工标注
deploy/         systemd 单元、nginx 配置、安装与推送脚本
qa/             整理的问答 JSON（mamo-topics、parents-topics、tools-topics，供 `import-qa` 导入）
tests/          离线 pytest 测试集（模拟 Hub、iLink 与公众号请求）
docs/           ARCHITECTURE.md、EVAL.md、OPERATIONS(.zh-CN).md、REFERENCE(.zh-CN).md
```

## 部署

部署在与 Monash Hub 同一台 VPS 的 `/opt/wechat-bot`（运行用户 `wxbot`），通过 `./deploy/push.sh` 或 GitHub Actions 自动发布。完整步骤见 [docs/OPERATIONS.zh-CN.md](docs/OPERATIONS.zh-CN.md)（[English](docs/OPERATIONS.md)）。

## 项目状态

详见 [CHANGELOG.md](CHANGELOG.md)、[TODO.md](TODO.md)、[未完成的 issue](https://github.com/Waldo0926/wechat-bot/issues) 与 [AGENTS.md](AGENTS.md)。

通用的逐字引用校验核心已作为独立包 [quotegate](https://github.com/Waldo0926/quotegate) 发布到 PyPI，`wechat-bot` 现已直接依赖 `quotegate>=0.2.0`（`wxbot/rag.py` 调用 `quotegate.parse()` 与 `quotegate.sentence()` 完成引用解析与整句扩写）。告警仅在发送成功后开始冷却，失败后按 60 秒退避并抑制重复，载荷仅含固定摘要。

## 许可证

Copyright (c) 2026 Waldo (github.com/Waldo0926)，保留所有权利。源码公开仅用于作品展示与代码审查，见 [LICENSE](LICENSE)。
