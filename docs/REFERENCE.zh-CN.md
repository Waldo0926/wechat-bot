# wechat-bot 参考手册（作者命令、命令行与环境变量）

**中文** · [English](REFERENCE.md)

从主 [README.zh-CN.md](../README.zh-CN.md) 拆出的完整命令与配置参考。

## 作者命令

发给 ClawBot 对话，或者用作者自己的微信发给 MonashGuide。

| 命令 | 含义 |
|---|---|
| `教 问题 \| 答案 [\| 链接]` | 新增问答（写前拦截完全重复答案，相似旧条提醒改用`改`） |
| `也问 编号 另一种问法` | 给问答补一种问法 |
| `不问 编号 问法` | 去掉一种问法（第一种不能去） |
| `改 编号 新答案 [\| 链接]` · `删 编号` · `看 编号` | 修改 / 删除 / 查看 |
| `历史 编号` · `回滚 编号 [序号]` | 查看一组问答的旧版本（最多 20 个）/ 换回某一版，删掉的也能恢复 |
| `复查 编号 日期或多久` · `复查` | 到那天起在 22:00 汇总里提醒复查（`2027-02-01`、`3个月`，`不用` 取消）/ 查看提醒列表 |
| `删数据 编号` | 删掉待答 #编号 那位提问人的全部记录（对方要求时用） |
| `不转 编号` · `拉黑 编号` · `黑名单` · `解除 序号` | 不再把待答 #编号 这位用户转给作者（机器人能答的照常答，不再提人工）/ 彻底拉黑（机器人完全不回复）/ 查看或解除名单（MonashGuide 个人号按 `wxid` 同时覆盖私聊和所有群聊） |
| `列表 [页码]` | 所有问答，每页 20 组，带命中次数 |
| `查 关键词` · `试 问题` | 看会匹配到什么 / 模拟完整回答并显示来源 |
| `待答` · `答 编号 答案` · `忽略 编号 [编号 …]` | 待答问题（显示等了多久）；回答（也可发「编号 答案」，或引用待答通知；再答一次就是更正）/ 跳过一个或多个（`忽略 12 13 14`、`忽略 12-20`、`忽略 全部`，或者引用通知说「跳过」） |
| 直接发一句话，不用命令 | 「问题？答案」、第一行是问题后面是答案、「标题：内容」或者一句完整的陈述，都会自动记成问答（`wxbot/teach.py`）。和已有问答是同一件事时，回一个数字选替换、补充还是另存。重复了某条待答并且说得更多的，直接当作它的回答；很短的一句（“可以”）会先问是回答哪条，确认前不会发给任何人。「撤销」收回刚才记下或改过的那条，机器人重启后也能用；句子被当成提问时用「记 一句话」强制记下 |
| `收录 <mp.weixin.qq.com 链接>` · `删文 编号` | 收录 / 移除马莫百科文章（直接发链接也行） |
| `关注语 [新内容]` | 查看 / 设置欢迎语 |
| `未命中 [天数]` | 近几天（默认 7 天）没答上的问题，附差一点命中的问答和可以直接发的 `也问`；以及回了"你问的是不是…"的问题 |
| `同义词 [词=词=词]` | 查看 / 添加匹配时算同一个词的词（`同义词 签证=visa=EMGS`）；`同义词 删 visa` 移除一个词 |
| `管理员` · `管理员 配对` · `管理员 删 序号` | 查看管理员 / 给新管理员一个一次性配对码 / 删掉配对加入的管理员 |
| `建议 [P编号]` · `采纳 P编号` · `驳回 P编号` | 查看待确认优化建议、看完整新答案（`建议 P1`）、采纳（支持`采纳 全部`）或跳过 |
| `统计` · `管理` | 使用情况 / 命令列表 |

## 命令行子命令

```bash
python -m wxbot {login,run,ask,teach,propose-update,mamo-add,mamo-sync,mamo-sync-api,status,backup,purge,export-qa,import-qa,qa-diff,index,search,eval,eval-generate,eval-judge,eval-ablate,label-export,label-import,blind-export,blind-import,judge-audit,misses-export,misses-summary,real-export,real-import,eval-diff,coverage}
```

## 配置（环境变量）

见 [.env.example](../.env.example)。密钥（Token、`data/account.json`）绝不进 git。

| 变量 | 默认值 | 含义 |
|---|---|---|
| `WXBOT_HOME` | 仓库根目录 | `data/` 所在位置 |
| `WXBOT_HUB_API` | `http://127.0.0.1:8100/api/v1` | Monash Hub API 地址 |
| `WXBOT_HUB_YEAR` | 无（用 Hub 的默认年份） | 查哪一年的 Handbook；问题里写了年份以问题为准 |
| `WXBOT_HUB_CAMPUS` | `malaysia` | Hub 优先给哪个校区的官网页面；留空就不传 |
| `WXBOT_MP_TOKEN` | 无 | 填在公众号后台的 Token；不设置则不启动 `/mp` 服务 |
| `WXBOT_MP_PORT` | `8102` | `/mp` 服务的本地端口 |
| `WXBOT_OWNER_NAME` | `Waldo` | "转给 …" 回复里的名字 |
| `WXBOT_MAMO_TS`、`WXBOT_HUB_I18N_DIR` | `data/` 下 | Monash Hub 文件的副本，由同步定时器更新 |
| `WXBOT_TOOLS_DOCS_DIR`、`WXBOT_TOOLS_DOCS_URL` | `data/tools-docs` / `https://docs.sxwen.com/zh-cn` | 本地 `monash-tools-docs` 中文文档副本（随 `mamo-sync` 刷新）与对应线上链接前缀 |
| `WXBOT_HUB_FILES_URL` | 无 | Hub 仓库的原始文件地址前缀；Hub 不在这台机器上时设置，`mamo-sync` 会去下载那些文件 |
| `WXBOT_QA_STRONG` / `WXBOT_QA_WEAK` | `0.6` / `0.42` | 教过的问答阈值（直接回答 / "你问的是不是…"） |
| `WXBOT_QA_NEAR` | `0.3` | 没答上的问题分数到这里就算"差一点命中"，在 `未命中` 里显示 |
| `WXBOT_QA_MARGIN` | `0.03` | 第二接近的问答分数要低这么多，强匹配才直接回答 |
| `WXBOT_ARTICLE_MIN` / `WXBOT_ARTICLE_LEAD` | `0.5` / `0.7` | 文章匹配阈值 |
| `WXBOT_OUTBOX_DAYS` | `30` | 超过这个天数的公众号待发回复不再显示；已送出的过了这个天数就删除 |
| `WXBOT_LOG_DAYS` | `90` | 同学的提问、已处理的待答和没送出的回复，过了这个天数就删除 |
| `WXBOT_RESEARCH_SALT` | 空 | 设置后（一串长随机字符，只放在 `.env`）每条提问还会存一份到 `research_log`，用户 ID 换成它的 HMAC；不设置就不存 |
| `WXBOT_RESEARCH_DAYS` | `730` | `research_log` 过了这个天数就删除 |
| `WXBOT_PENDING_QUIET_S` / `WXBOT_PENDING_MERGE_S` | `90` / `1800` | 提问人这么久没再发，才发待答通知；离上一句答不上来的这么近，就追加到同一条待答 |
| `WXBOT_SCREEN` | `1` | 不算问题的消息（闲聊、乱码、骂人、广告、只有一句“怎么办”）只回一句短话，不发待答通知；设 `0` 恢复成全部转发 |
| `WXBOT_PENDING_DAILY` | `5` | 同一个人 24 小时内最多转给作者几个问题；`0` 不限 |
| `WXBOT_PCWX_API`、`WXBOT_PCWX_SECRET` | 无 | MonashGuide（jwping/wxbot）的 API 地址和回调密钥；都为空则关闭 |
| `WXBOT_PCWX_LISTEN` | `172.17.0.1:8112` | MonashGuide 回调监听地址（docker 网桥） |
| `WXBOT_PCWX_NAMES` | `马莫百科,MonashGuide` | 手打的"@名字"也算 @ 了机器人 |
| `WXBOT_OWNER_WXID` | 无 | 作者的 wxid：待答通知和告警通过 MonashGuide 发到这里 |
| `WXBOT_ALERT_EMAIL`、`WXBOT_ALERT_FROM`、`WXBOT_RESEND_API_KEY` | 无 | MonashGuide 发不出告警时改发邮件：收件地址、发件人（`名称 <地址>`）和 Resend API key；三项都配置才启用 |
| `WXBOT_MP_APPID`、`WXBOT_MP_SECRET` | 无 | 仅用于没在用的 `mamo-sync-api` |
| `WXBOT_EMBED_MODEL` | `BAAI/bge-small-zh-v1.5` | 片段索引用的本地向量模型；`BAAI/bge-m3` 找得更准（[运维手册](OPERATIONS.zh-CN.md)第 10 节）；`off`（或没装 onnxruntime）就只用词语重叠 |
| `WXBOT_RERANK_MODEL` | `off` | 可选的重排模型，把检索到的前 `WXBOT_RERANK_POOL`（10）段重新排序，每段读 `WXBOT_RERANK_TOKENS`（256）个词元 |
| `WXBOT_RERANK_URL` | 无 | 放在另一台机器上的重排服务（输入 `{query, documents, top_n, model}`，每段返回一个分数），比如 `http://127.0.0.1:11436/v1/rerank`；先于 `WXBOT_RERANK_MODEL` 调用 |
| `WXBOT_RERANK_URL_MODEL` / `WXBOT_RERANK_TIMEOUT` | `BAAI/bge-reranker-v2-m3` / `1.5` | 发给它的模型名，以及最多等几秒就退回（之后 60 秒内不再请求它） |
| `WXBOT_RERANK_REMOTE_POOL` / `WXBOT_RAG_CANDIDATES` | `50` / `80` | 远程重排的多样化候选池大小与每路 RRF 候选数（本地 CPU 重排仍限制在 `WXBOT_RERANK_POOL`，默认 `10`） |
| `WXBOT_RERANK_MIN` / `WXBOT_RERANK_CHUNK_MIN` | `0.02` / `0.002` | 远程 sigmoid 重排的相关性下限：第一名低于 `RERANK_MIN` 直接判无命中，低于 `RERANK_CHUNK_MIN` 的尾部噪声片段不进提示词 |
| `WXBOT_RAG_LIMIT` | `6` | 传给 RAG 提示词的片段数量 |
| `WXBOT_RAG_PROMPT_BUDGET` | `0` | 可选的 RAG 提示词字符预算（`0` 为关闭）；预留 10% 安全余量，去重并整段剔除超预算尾部片段，保持引用编号一致 |
| `WXBOT_MODELS_DIR` | `data/models` | 向量模型下载到哪 |
| `WXBOT_RAG_LEX_MIN` / `WXBOT_RAG_VEC_MIN` | `0.3` / `0.45` | 低于这两个分数的片段不算检索结果（词语覆盖率 / 余弦相似度） |
| `WXBOT_RAG` | `0` | `1` 打开 RAG 回答（需要先建索引、配 key） |
| `WXBOT_RAG_PICK` | `quote` | 模型怎么挑句子：`quote` 是原样抄出来，`ids` 是只回编号（`[2.3]`），由程序复制原句（[运维手册](OPERATIONS.zh-CN.md)第 10 节） |
| `WXBOT_LLM_BASE` / `WXBOT_LLM_MODEL` | 智谱 `https://open.bigmodel.cn/api/paas/v4` / `glm-4-flash` | 任意 OpenAI 兼容的接口和模型 |
| `WXBOT_LLM_KEY` | 无 | 服务商的 API key（密钥，只放 `.env`） |
| `WXBOT_LLM_EXTRA` | 无 | 请求里额外加的 JSON，比如 Groq 的 gpt-oss 用 `'{"reasoning_effort": "low"}'`（要加单引号） |
| `WXBOT_LLM_TIMEOUT` | `8` | 规则答不上的问题最多等模型几秒 |
| `WXBOT_RAG_CACHE_DAYS` | `7` | 同一个问题的回答缓存几天 |
| `WXBOT_RAG_RETRY` | `1` | 模型摘的句子一句都发不出去时，把原因告诉它，在后台再问一次；新回答通过同样的检查才写进缓存，下一个人问时直接用 |
| `WXBOT_RAG_SYNC_RETRY` | `0` | 设成 `1`：摘句一句都发不出去，并且回复预算还剩至少 `WXBOT_RAG_SYNC_RETRY_MIN_S`（1.5 秒）时，马上再问一次，不只在后台重试 |
| `WXBOT_ADMIN_NLP` | `1` | 仅对管理员开启自然语言问指令与口语增删改补解析（`0` 关闭大模型解析） |
| `WXBOT_ADMIN_LLM_BASE` / `_KEY` / `_MODEL` / `_EXTRA` | 默认复用 `WXBOT_LLM_*` | 可选：单独为管理员助手指定另一个 OpenAI 兼容模型（如智谱 GLM-Flash 或千问） |
| `WXBOT_TAVILY_KEY` | 无 | Tavily API 密钥：本地知识库与 RAG 未命中时，自动开启大模型改写检索词 + `monash.edu.my` / `monash.edu` 官网补充检索（仍走逐字原文摘录核对） |
| `WXBOT_QUERY_REWRITE` | `0` | 设为 `1` 时，即使没配 Tavily 也会在本地 RAG 未命中时用大模型改写检索词重查一次本地知识库 |
| `WXBOT_AI_LIFE` | `0` | 设为 `1` 时，低风险日常/生活问题走 AI 兜底回答（带免责声明、默认不转人工）。只有明显是日常生活、或者跟机器人负责的内容都无关的问题才会走 AI；沾到学业、签证、学费的都转给作者，而且会连同这个人 90 秒内发的前几条一起判断。`tests/test_metamorphic.py` 用换了说法的问题检查这一点 |
| `WXBOT_AUTO_KB` / `WXBOT_AUTO_DIGEST_HOUR` | `1` / `22` | 自动将通过校验的第二/三层回答补充进知识库并增量更新 RAG，针对已有问答的合并/优化仅生成建议，每晚 22:00 汇总给作者审阅。汇总时会先自动驳回会抢走别的问答问题的新问法，并列出金额、时长或年份跟官网同一处说法不一样的问答（每晚轮流查约 30 条） |
