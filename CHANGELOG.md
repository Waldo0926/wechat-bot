# Changelog / 更新日志

All notable changes, newest first. Entries are bilingual: English / 中文.
There are no version numbers yet; the bot is deployed from `main` with `deploy/push.sh`.

## Unreleased

- Alerts go to the owner through MonashGuide first, and to their mail when MonashGuide is logged out or cannot send. Until now every alert tried ClawBot first, and a MonashGuide logout could only be reported through the two channels that were both down. MonashGuide's login is checked before sending, so a logged-out account no longer counts as delivered. Mail needs `WXBOT_ALERT_EMAIL`, `WXBOT_ALERT_FROM` and `WXBOT_RESEND_API_KEY`; without them it is off. Backup alerts use the same order. / 提醒现在优先通过 MonashGuide 发给作者，MonashGuide 掉线或发送失败时改发邮件。此前每条提醒都先试 ClawBot，而 MonashGuide 掉线的提醒只能走两条都不通的渠道。发送前会先确认 MonashGuide 在线，掉线时不再算作已送达。邮件需要配置 `WXBOT_ALERT_EMAIL`、`WXBOT_ALERT_FROM`、`WXBOT_RESEND_API_KEY`，不配置则不启用。备份提醒使用同样的顺序。

- Backup alerts sent through ClawBot carry the owner's stored session token, as the bot's own messages do. When ClawBot does not take an alert and MonashGuide delivers it, the log now says why, for backup alerts and for the bot's own. Until now it only said that it had happened (13 times in 30 days). / 通过 ClawBot 发送的备份提醒会带上已保存的会话凭证，和机器人平时发消息一样。ClawBot 没发成功、改由 MonashGuide 送达时，日志现在会写明原因，备份提醒和机器人自己的提醒都是如此。此前只记录发生过（30 天 13 次），看不出为什么。

- Hold `tokenizers` below 1.0. That release took out two calls the vector search and the reranker make, and the bot would have gone back to word matches with only a log line. CI now installs the RAG packages and checks those calls. numpy, huggingface_hub, qrcode and mypy are updated. / `tokenizers` 暂时保持在 1.0 以下：新版删掉了向量检索和重排要用的两个接口，升级后机器人只会留一行日志，然后退回关键词匹配。CI 现在会安装 RAG 依赖并检查这些接口。numpy、huggingface_hub、qrcode 和 mypy 照常升级。

- Updated host migration sizing, co-located service inventory, estimated downtime, and rollback instructions in `docs/OPERATIONS.md` and `docs/OPERATIONS.zh-CN.md` using measured memory figures (bot 2.2 to 2.4 GB resident / 2.8 GB peak, WeChat container ~1.6 GB, co-located Monash Hub API ~0.5 GB, home Linux host 4 cores / 7.8 GB RAM), and marked the server expiry date as pending operator confirmation. / 更新 `docs/OPERATIONS.md` 和 `docs/OPERATIONS.zh-CN.md` 中的整机迁移资源估算、同机服务清单、预计停机时间与回滚步骤，改用实测内存数据（机器人常驻 2.2 至 2.4 GB、峰值 2.8 GB，微信容器约 1.6 GB，同机 Monash Hub API 约 0.5 GB，家用 Linux 主机 4 核 7.8 GB 内存），并将服务器到期日标为待本人确认。

- Keep three things needed to study when the bot should hold back. Replies do not change. The RAG detail in the log has the best rerank score (`top=0.7731`), also when `RERANK_MIN` turned every passage away, and eval rows have it as `top`. Closing a forwarded question writes a `handoff_closed` event with how long it waited and whether it was answered or ignored, without the question or the user id. Asking for a person right after an answer to the same question is logged as `human` with `after <route>`, which covers 「没解决？转给作者」 on the website and the App without changing them. / 补上研究「什么时候不该回答」要用的三样记录，回复内容不变。日志里 RAG 的 detail 带上重排最高分（`top=0.7731`），被 `RERANK_MIN` 全部挡掉时也会记，评测结果里是 `top`。转给作者的问题结案时写一条 `handoff_closed` 事件，记等了多久、是回答了还是忽略了，不含问题原文和用户 ID。刚得到回答就要求找人的，`human` 那条日志会写 `after <路径>`，网站和 App 的「没解决？转给作者」不用改也能分出来。

- RAG quotes of rules that are still in force are no longer dropped as "past year" after New Year: "2026 年 12 月起", "2026 年第 2 学期入学", sentences marked "2026-10-30 核对" and links with a year in them. Dates and prices of last year are still left out. / 跨年后，RAG 摘句不再把仍然有效的规定当成往年内容删掉：「2026 年 12 月起」「2026 年第 2 学期入学」、标了「2026-10-30 核对」的句子和网址里带年份的句子都会保留。只属于去年的日期和行情还是不发。

- Switched `.github/workflows/pr-body.yml` from `pull_request_target` (blocked by default on public repositories) to `pull_request` gated on same-repo branches owned by the repository owner, and added unit tests for the workflow guard and signature cleaner. / 将 `.github/workflows/pr-body.yml` 的触发方式从 `pull_request_target`（公开仓库默认被平台拦截导致启动失败）改为 `pull_request`，并限制仅对同仓库分支及仓库作者本人的 PR 执行，补充工作流配置与清理脚本单元测试。

- Link the M-Pass replacement fee to Finance and flag possible 6% SST for non-Malaysian citizens. / 学生卡补办回答增加财务处收费链接，并提醒非马来西亚公民可能另需缴纳 6% SST。

- The bot introduces itself as the assistant of the 马莫百科 official account, says it is run by a student and not by Monash, and explains 转人工. / 自我介绍改成「马莫百科」微信公众号的问答助手，说明由在读学生维护、不是官方账号，并写明转人工怎么用。
- Set systemd memory bounds (`MemoryHigh=3G`, `MemoryMax=4G`) in `deploy/wechat-bot.service` so a memory spike cannot exhaust host swap or starve co-located services. / 在 `deploy/wechat-bot.service` 中设置内存上限（`MemoryHigh=3G`、`MemoryMax=4G`），防止内存异常增长耗尽宿主机交换空间或影响同机其他服务。
- Asking for a person (转人工, 找作者, 我要人工客服) goes to the owner instead of being looked up, on the website and App too. "转人工 问题" passes that question on; after a bare 转人工 in WeChat the next message is passed on. / 「转人工」「找作者」「我要人工客服」这类说法直接转给作者，不再去查资料，网站和 App 上也一样。「转人工 问题」转后面的问题；微信里只发转人工时，下一条消息直接转。
- Questions from the website and the App that nothing answers can now go to the owner: `/web/ask` takes `forward`, and `replies` returns what was written back. Close together ones reach him as one list. / 网站和 App 上答不上来的问题可以转给作者了：`/web/ask` 支持 `forward`，用 `replies` 取回复。来得密时合成一条列表发给作者。
- Added SQLite backup freshness checks (`python -m wxbot backup-check`, using `mode=ro&immutable=1` for read-only WAL backup directories, threshold 36h), scratch-copy restore drills (`python -m wxbot backup-drill`, requiring non-empty `qa`/`qa_phrase`/`article` while allowing empty `pending`/`outbox`, without touching live `kb.sqlite`), standalone ClawBot/MonashGuide failure alerts with 24h deduplication, wrapper scripts, and systemd units installed by `deploy/install.sh` without auto-enabling. / 新增 SQLite 备份过期检查（`python -m wxbot backup-check`，使用 `mode=ro&immutable=1` 兼容只读目录的 WAL 备份，默认 36 小时阈值）、临时副本恢复演练（`python -m wxbot backup-drill`，要求 `qa`/`qa_phrase`/`article` 非空且允许 `pending`/`outbox` 为 0，不触碰线上库）、经 ClawBot/MonashGuide 真实发送且 24 小时去重的失败提醒，以及由 `deploy/install.sh` 安装但不自动启用的 systemd 单元。
- Answer short calendar questions with the dates from Monash Hub. A topic on its own ("假期", "开学", "复习周") now counts as asking when; "什么时候开学", "退课截止" and "毕业典礼时间" show the dates before the taught answer; "明天放假吗", "下周一放假吗" and "1月有什么假期" look at those days only; "什么时候出成绩" lists only the results dates. / 问日期的短句直接回 Monash Hub 上的日期。只写「假期」「开学」「复习周」也算问日期，「什么时候开学」「退课截止」「毕业典礼时间」先给日期再给已有的问答，「明天放假吗」「下周一放假吗」「1月有什么假期」只看那几天，「什么时候出成绩」只列出成绩的日期。
- Names of other universities, "level 3" and dates are also recognised when Chinese is written right next to them, as in "nottingham大学" and "选level 3". / 外校名字、「level 3」和日期前后紧跟中文时也能认出来，例如「nottingham大学」「选level 3」。
- Added macOS Finder metadata and local workstation dotfile directory patterns to `.gitignore` to keep `git status` clean during local development. / 在 `.gitignore` 中补充 macOS 系统元数据文件与本地工具配置目录的忽略规则，保持本地开发时工作区整洁。
- `import-qa` no longer makes the whole index again when it runs with another vector model than the index was built with, and `deploy/cli.sh` runs server commands with the service's `.env`. / `import-qa` 用的向量模型与索引不同时不再重算整个索引。新增 `deploy/cli.sh`，在服务器上运行命令时加载服务的 `.env`。
- `import-qa --replace` also updates pairs where only the link changed. / `import-qa --replace` 也会更新只改了链接的问答。
- Scope calendar replies to the requested year and teaching period, explain the three withdrawal cutoffs, and group calendar notifications around dated events and cited answers. / 校历回复支持指定年份及教学期，说明三个退课节点，提醒区分日期事件与引用校历的问答。
- Read the teaching period when Chinese follows it without a space ("27S2什么时候退课"), and answer "27S1 什么时候考完" with the exam dates. / 「27S2什么时候退课」这类中间不加空格的问法也能认出学期，「27S1 什么时候考完」直接回考试日期。
- CI accepts one Pillow advisory (GHSA-rr9w-vmjp-9cg9) until 13.1.0 is out, and fails if the affected ImageMath module is ever used. / CI 暂时接受一条 Pillow 公告，等 13.1.0 发布后移除。代码一旦用到受影响的 ImageMath，CI 会失败。
- Added a `review_after` date field to all Q&A entries in `qa/*.json` (without modifying any answer text), supported `review_after` round-trips in `KB.import_qa` / `KB.export_qa`, added the `python -m wxbot qa-reviews` due-list command, and documented the 12 due 2026-only entries in `docs/QA-REVIEW-DUE.md`. / 为 `qa/*.json` 中全部问答补齐 `review_after` 复查日期字段（未改动任何答案内容），支持 `import_qa` / `export_qa` 导入导出复查日期，新增 `python -m wxbot qa-reviews` 到期清单命令，并在 `docs/QA-REVIEW-DUE.md` 列出12条仅提及2026年的待复查条目。

## 2026-12-22 (log the curated cutoff in the eval)

### Added / 新增
- **Record every curated-or-other decision in the eval (`rag.curated_checks`, `Row.curated`).** When curated and other sources are both cited, the row now keeps the two top scores, the condition that decided (`low` is the 0.50 cutoff alone) and how many quotes were dropped. Scores only, no question text. Answers do not change. / **评测记录每次“人工问答与其他来源”的取舍（`rag.curated_checks`、`Row.curated`）。** 两类来源同时被引用时，记下两边最高分、由哪个条件决定（`low` 表示只由 0.50 决定）和删掉几句。只存分数，不存提问原文，回答不变。

## 2026-12-20 (MDAC Health Declaration & 2026 living costs)

### Added / 新增
- **Add MDAC Health Declaration Q&A (`qa/mamo-topics.json`), align parents living-cost Q&A with 2026 Sunway House rates (`qa/parents-topics.json`), and normalize `http://mp.weixin.qq.com/` to `https://` in `wxbot/mamo.py:canonical_url()`.** Covers the 2026-12-20 马莫百科 post on Malaysia's 1 January 2027 MDAC rollout on MyNIISe 2.0 / NIISe Portal (existing Student Pass holders complete the Health Declaration; new students on eVAL and visiting parents complete both parts; official channels are free). Normalizing `http://` to `https://` prevents duplicate `article` rows between `MASSSENDJOBFINISH` and `mamo-posts.json` and matches Monash Hub's `https://` check. / **新增 MDAC 健康声明问答（`qa/mamo-topics.json`），将家长生活费问答同步为双威城 2026 年实际行情（`qa/parents-topics.json`），并在 `wxbot/mamo.py:canonical_url()` 中将 `http://mp.weixin.qq.com/` 统一归一化为 `https://`。** 覆盖 2026-12-20 马莫百科推文（2027 年 1 月 1 日起马来西亚 MDAC 分阶段切换至 MyNIISe 2.0 与 NIISe Portal，老生补填健康声明，新生和家长两部分都填，官方渠道免费）。归一化链接可避免 `MASSSENDJOBFINISH` 与 `mamo-posts.json` 写入重复文章记录，并符合 Monash Hub 的 `https://` 校验要求。

## 2026-12-20 (revert broad synonyms & MEB key_dates)

### Changed / 变更
- **Revert the 11 broad synonym groups added in PR #161 (`wxbot/retrieve.py`), suppress main-semester `key_dates` on MEB/language-course queries when RAG is unsure (`wxbot/brain.py`), widen the off-topic continuation guard to 36 chars (`wxbot/triage.py`), and fix an `IndexError` in `_list_block` when a chunk ends on a colon line with zero list items (`wxbot/rag.py`).** Post-merge evaluation on the 127 real questions (`real-gemma4-26b-v2` vs `real-gemma4-26b`) showed the large synonym buckets diluted IDF overlap and lowered Retrieval@5 from 54% (38/71) to 46% (33/71, `+2/-7`), while `followup_no_context` lifted abstention from 48% to 50%; the `gemma4:12b` eval pass also exposed the `_list_block` crash. / **撤回 PR #161 新增的 11 组宽泛同义词（`wxbot/retrieve.py`），在 RAG 不确定时拦下语言班/开学典礼误走的主学期 `key_dates` 卡片（`wxbot/brain.py`），将无主题长追问碎片上限放宽至 36 字（`wxbot/triage.py`），并修复 `_list_block` 在切片以冒号行结尾且无列表项时触发的 `IndexError` 崩溃（`wxbot/rag.py`）。** PR #161 合并后复测 127 道真实提问发现大词组摊薄了 IDF 权重，检索命中@5 从 54%（38/71）降到 46%（33/71，`+2/-7`），而 `followup_no_context` 让拒答率从 48% 升至 50%；随后跑 `gemma4:12b` 时又抓到了 `_list_block` 越界崩溃。

## 2026-12-20 (real-eval fixes)

### Changed / 变更
- **Expand retrieval synonyms, key-date card routing and context-missing follow-up abstention (`wxbot/retrieve.py`, `wxbot/brain.py`, `wxbot/triage.py`, `wxbot/rag.py`).** Based on the first 127-question real-user baseline (`real-gemma4-26b`, Retrieval@5 54%, judge correct 62%, abstain 48% / 55% non-group), added general Monash Malaysia bilingual synonym groups (calendar/holidays, student letters, Okta/MFA, course transfers, lost property, refunds, lecture slides, endorsement, printing, airport pickup, online support), extended `BEYOND_KEY_DATES` for MEB/holiday/October-intake questions, returned `followup_no_context` in `Brain.answer` for bare follow-up fragments without context, extended `is_followup_fragment` conservatively for longer off-topic lead+deictic continuations (15 to 28 chars), and reminded RAG prompts to abstain on context-missing follow-ups and personal/temporary/off-campus asks. Offline checks pass; live GPU re-evaluation on the real set waits until the shared GPU is free. / **根据首轮 127 道真实提问评测结果（`real-gemma4-26b`，检索命中@5 为 54%、裁判判对 62%、拒答 48%/非群聊 55%）补充通用检索同义词、校历卡片路由与缺上下文追问拒答。** 新增校历假期、学生证明、Okta/MFA、转专业、失物招领、退款、课件、背书、打印、接机与线上支持等中英同义词；扩展 `BEYOND_KEY_DATES` 覆盖语言班、开学典礼、圣诞/寒暑假与十月入学；在 `Brain.answer` 无上下文时直接对追问碎片返回 `followup_no_context`；保守放宽无主题长追问碎片判定（15 至 28 字）；并在 `SYSTEM` 与 `SYSTEM_IDS` 中补上缺上下文追问、个人个案与临时校园变动的拒答提醒。离线测试已通过，真实集 GPU 复测待共享显卡空闲后执行。

## 2026-12-20 (real-export)

### Changed / 变更
- **`real-export` leaves out small talk the old log kept as misses (`wxbot/study.py`).** Today's screen runs over
  every candidate and the CLI prints what it dropped; the sheet's column is now 当时的结果 and says what the bot had
  then (rules only, RAG, official site fallback); `--n 0` writes every real question; `real-import` accepts x for a
  row that is not a question. / **`real-export` 去掉旧日志里按“没答上”记下的闲聊。** 每条候选用现在的过滤规则再筛一遍，
  命令会打印筛掉了多少；表格一栏改名为“当时的结果”，并写明当时机器人有什么（只有规则、RAG、官网补查）；`--n 0` 写出全部
  真实提问；`real-import` 接受 x 表示不是问题。

## 2026-12-20

### Added / 新增
- **Research archive and a record of the owner's knowledge base decisions (`wxbot/kb.py`, `wxbot/brain.py`,
  `wxbot/study.py`).** With `WXBOT_RESEARCH_SALT` set, each logged question is also kept in `research_log` with the
  user id replaced by an HMAC of it, for `WXBOT_RESEARCH_DAYS` (730) instead of 90; `删除我的数据` and `purge` cover it.
  `kb_proposal` now records `decided_at` and `decided_via` (`single`, `bulk`, `auto`), and a new `kb_event` table records
  the digit the owner picks when the bot asks and every `撤销`, with how long he took. `research-export` writes all of it
  (no answer text) as JSON lines. Off by default; the privacy note users see must be updated before the salt is set. /
  **研究存档和作者审核记录。** 设置 `WXBOT_RESEARCH_SALT` 后，每条提问还会存进 `research_log`，用户 ID 换成 HMAC，保留
  `WXBOT_RESEARCH_DAYS`（730）天，不是 90 天；「删除我的数据」和 `purge` 都会处理它。`kb_proposal` 新增 `decided_at` 和
  `decided_via`（`single`、`bulk`、`auto`），新表 `kb_event` 记录机器人让作者选数字时选了几、隔了多久，以及每次「撤销」。
  `research-export` 把这些导出成 JSON lines（不含答案原文）。默认关闭；设置盐值之前要先改好用户能看到的隐私说明。

## 2026-12-17

### Added / 新增
- **收录 puts the post on Monash Hub too (`wxbot/hubpost.py`, docs/OPERATIONS.md §5d).** With `WXBOT_GITHUB_TOKEN`
  set, the article link the owner sends opens a monash-hub pull request that adds the post to
  `frontend/data/mamo-posts.json` with its cover, and merges it once CI passes. An optional topic word after the link
  (`收录 <链接> 签证`) sets the filter chip. The article is also indexed for the RAG answer at once instead of at the next
  6-hour sync. The 公众号 server listens for `MASSSENDJOBFINISH` / `PUBLISHJOBFINISH` and does the same on its own if
  WeChat sends article links with them. `mamo-sync` reads `mamo-posts.json` when it is there (the Hub's post list moved
  out of `mamo.ts`), and `wechat-bot-mamo.service` copies it. /
  **收录同时把推文加到 Monash Hub。** 设置 `WXBOT_GITHUB_TOKEN` 后，作者发来的文章链接会在 monash-hub 开 PR，把推文和封面加进
  `frontend/data/mamo-posts.json`，CI 通过后自动合并。链接后面可以加分类（`收录 <链接> 签证`）。文章也会马上进 RAG 索引，不用等 6 小时的同步。
  公众号服务器接收 `MASSSENDJOBFINISH` / `PUBLISHJOBFINISH`，如果微信推送时带了文章链接，就自动做同样的事。`mamo-sync` 优先读
  `mamo-posts.json`（Hub 的推文列表从 `mamo.ts` 移出来了），`wechat-bot-mamo.service` 也会复制它

### Fixed / 修复
- **Stop bare context words such as `研究生` from matching topic Q&As (`wxbot/kb.py`, `wxbot/brain.py`).**
  - Added degree-level context patterns (`研究生`, `硕士`, `博士`, `本科`, and English equivalents, excluding `研究生院` and `mastercard`) to `_CONTEXT`, `_STRICT`, and `_MISSED` so degree words do not hijack unrelated queries like `研究生怎么选课` or `1.5年研究生需要更新ikad吗` to the MPU Q&A.
  - Restricted `KB.match_qa` fallback for context-only queries (when stripping context leaves no tokens) to phrasings whose own non-context tokens are also empty (such as `马来西亚校区在哪`), instead of letting bare words like `研究生`, `本地生`, `国际生`, `新生`, or `学长` falsely match topic-specific Q&As.
  - Short-circuited bare context-only inputs without question words in `Brain.answer()` as `context_only` misses so Hub/RAG are skipped and `triage.screen_miss` asks the user for a complete question. /
  **修复仅发送 `研究生` 等身份/校区词时误命中专题问答的问题（`wxbot/kb.py`、`wxbot/brain.py`）。**
  - 在 `_CONTEXT`、`_STRICT` 与 `_MISSED` 补充学历层级词（`研究生`、`硕士`、`博士`、`本科` 及对应英文，排除 `研究生院` 与 `mastercard`），避免带 `研究生` 的问题（如 `研究生怎么选课`、`1.5年研究生需要更新ikad吗`）被高 IDF 词拉到 MPU 通识课问答。
  - 限制 `KB.match_qa` 在去掉上下文词后无剩余词时的兜底范围，只允许匹配同样去上下文为空的条目（如 `马来西亚校区在哪`），不再让 `研究生`、`本地生`、`国际生`、`新生`、`学长` 等单词误命中专题回答。
  - 在 `Brain.answer()` 对无实质主题词且无疑问词的纯上下文输入直接返回 `context_only` 未命中，跳过 Hub 与 RAG 检索，交由 `triage.screen_miss` 提示用户补充完整问题。

### Added / 新增
- **The owner hears when an official page an answer cites changes (`wxbot/watch.py`).** Every 6 hours the bot reads Monash Hub's new `/api/v1/official-changes` and sends the pages a taught answer links or a Monash Hub FAQ cites, with the answers that use them and the sentences added and removed. It only reports; nothing is changed. Needs the Monash Hub pull request that adds the endpoint. /
  **回答引用的官网页面改了会提醒作者（`wxbot/watch.py`）。** 机器人每 6 小时读一次 Monash Hub 新加的 `/api/v1/official-changes`，把被机器人回答链接、或被 Monash Hub FAQ 引用的改动页面发给作者，附上用到它的回答和新增、删掉的句子。只提醒，不会改回答。需要 Monash Hub 加这个接口的那个 PR

### Changed / 变更
- **Graduation answers follow the new process and the free ceremonies announced today (`qa/mamo-topics.json`).**
  - 「毕业要申请吗」 is rewritten from the live monash.edu pages: no application at either campus, the four steps (course completion, Conferral Confirmation form, monthly conferral, My eQuals and the posted testamur), the 2027 course completion deadlines, what happens after a missed form deadline, and the 3 month / 12 month delay rules, which are now on the conferral page.
  - New 「毕业典礼」 pair: no attendance fee from 2027 (announcement of 17 December 2026), invitation and GFP Portal RSVP after conferral, the two Malaysia rounds of 2027 with their conferral month and RSVP deadline, tickets, gown hire and fees at Sunway Resort Hotel, dress code, deferring once, and the Malaysia enquiry email. 「毕业典礼怎么报名」 moves from the conferral pair to it.
  - Live only after `import-qa` on the server (docs/OPERATIONS.md §6). /
  **毕业相关回答按新流程和今天公布的免费典礼更新（`qa/mamo-topics.json`）。**
  - 按 monash.edu 实时页面重写「毕业要申请吗」：两个校区都不用申请，写清四步（课程完成、Conferral Confirmation 表格、每月授予、My eQuals 和邮寄证书）、2027 年课程完成截止日、错过表格截止会怎样，以及推迟 3 个月和 12 个月的规则（授予页面现在写了）
  - 新增「毕业典礼」：2027 年起参加典礼免费（2026 年 12 月 17 日公告），授予后收到邀请、在 GFP Portal 报名，马莫 2027 年两轮典礼对应的授予月份和报名截止，门票、Sunway Resort Hotel 现场租学位服和罚款，着装要求，只能改期一次，马来西亚咨询邮箱。「毕业典礼怎么报名」从授予那条移到这条
  - 要在服务器上跑 `import-qa` 才会生效（docs/OPERATIONS.md §6）

### Fixed / 修复
- **22:00 digest always sends, and owner notes are only marked as sent after they went out (`wxbot/bot.py`, `wxbot/alerts.py`, `wxbot/mp.py`, `wxbot/pcwx.py`, `docs/OPERATIONS*.md`).**
  - A day with nothing to report now sends one line, `今天知识库没有新动态`, so a missing 22:00 message means something is broken. Before this, a quiet day and a failed send looked the same to the owner (the 2026-12-16 digest ran at 22:08 with nothing to report and sent nothing).
  - `Bot.deliver`, `deliver_pc` and the run loop's `forward` now return whether every message went out. `nightly_auto_digest`, `weekly_digest` and `pending_nudge` set `auto_digest_sent` / `digest_sent` / `pending_nudged` only after a successful send and retry on the next check otherwise. Before, the flag was set first, so a failed send lost that day's digest.
  - `Brain.auto_digest` marks the items it lists as shown, so the 22:00 text is stored in `kv.auto_digest_pending` and a retry resends the same text instead of building an emptier one.
  - Each send is logged (`sent to N recipient(s)`), and an undelivered digest or reminder gets its own plain alert with a 6 hour cooldown. /
  **22:00 汇总没内容也会发，发给作者的汇总和提醒要真的发出去才算发过（`wxbot/bot.py`、`wxbot/alerts.py`、`wxbot/mp.py`、`wxbot/pcwx.py`、`docs/OPERATIONS*.md`）。**
  - 当天没有可汇报的内容时也发一行 `今天知识库没有新动态`，没收到 22:00 消息就说明出问题了。以前"没内容"和"发送失败"在作者那边看起来一样（2026-12-16 的汇总 22:08 跑了，但没有内容，所以什么都没发）。
  - `Bot.deliver`、`deliver_pc` 和 `run` 里的 `forward` 现在会返回消息是否全部发出。`nightly_auto_digest`、`weekly_digest`、`pending_nudge` 只在发送成功后才写 `auto_digest_sent` / `digest_sent` / `pending_nudged`，失败就在下一轮重试。以前是先记已发送再发，发送失败当天的汇总就丢了。
  - `Brain.auto_digest` 会把列出的条目标成已展示，所以 22:00 的内容先存进 `kv.auto_digest_pending`，重试时发同一份，不会重新生成一份少了内容的。
  - 每次发送都会写日志（`sent to N recipient(s)`），汇总或提醒没发出去时单独提醒作者一次，6 小时内不重复。

### Fixed / 修复
- **Enforce remaining reply budget on Layer 2/3 fallbacks, normalize reranker logits, and fix `_GENERIC_CN_TOPIC` typo (`wxbot/brain.py`, `wxbot/rag.py`, `wxbot/retrieve.py`).**
  - `Brain.answer()` now caps `websearch.official_fallback` (`>= 1.0s` left) and `websearch.life_fallback` (`>= 0.8s` left) against remaining `budget_s` instead of always passing `config.LLM_TIMEOUT`.
  - Added `Hit.rerank_prob` in `wxbot/retrieve.py` and `_rerank_prob()` sigmoid normalization in `wxbot/rag.py` so `curated_wins` suppression stays calibrated when falling back from a remote sigmoid reranker to local `OnnxReranker` raw logits.
  - Removed the `"玩要"` typo in `brain._GENERIC_CN_TOPIC`. /
  **为 Layer 2/3 兜底链路补齐剩余预算上限、统一本地重排分数尺度并修正 `_GENERIC_CN_TOPIC` 笔误（`wxbot/brain.py`、`wxbot/rag.py`、`wxbot/retrieve.py`）。**
  - `Brain.answer()` 现在会按剩余 `budget_s` 收紧 `websearch.official_fallback`（剩余不足 1.0 秒跳过）与 `websearch.life_fallback`（剩余不足 0.8 秒跳过）的超时，不再固定传入 `config.LLM_TIMEOUT`。
  - 在 `wxbot/retrieve.py` 新增 `Hit.rerank_prob` 标记并在 `wxbot/rag.py` 用 `_rerank_prob()` 对非概率原始 logits 做 sigmoid 归一化，保证从远程重排降级到本地 `OnnxReranker` 时 `curated_wins` 阈值判断依然准确。
  - 删除 `brain._GENERIC_CN_TOPIC` 中的 `"玩要"` 笔误。

### Changed / 变更
- **Short follow-up fragment handling, consulting/collaboration forwarding, and default synonyms (`wxbot/triage.py`, `wxbot/brain.py`, `wxbot/retrieve.py`).**
  - Added `triage.is_followup_fragment()` and `Brain.handle()` wiring so short context-dependent follow-ups merge into an open pending note, prepend the user's recent question when available, or stop as `vague` instead of firing isolated RAG guesses.
  - Added consulting and collaboration patterns (`一对一咨询/服务`、`付费咨询`、`承接合作/合作需求`) to `brain.FORWARD_TOPICS` so they route straight to the owner.
  - Expanded `retrieve.DEFAULT_SYNONYMS` with `语言班/语言版`, `互斥/prohibition`, `封面页/cover page/cover sheet`, `登录/登陆`, and `选课规划/course plan/plan units`. /
  **短追问上下文接续、咨询合作类提问直转作者与默认同义词补充（`wxbot/triage.py`、`wxbot/brain.py`、`wxbot/retrieve.py`）。**
  - 新增 `triage.is_followup_fragment()` 并在 `Brain.handle()` 接入：依赖前文的短追问优先合并到未结案的待答记录、有近期对话时拼接前一句再检索，否则按 `vague` 提示补充完整，避免孤立进 RAG 误答。
  - 在 `brain.FORWARD_TOPICS` 增加一对一咨询、付费咨询与合作需求规则，命中后直接转人工。
  - 在 `retrieve.DEFAULT_SYNONYMS` 补充 `语言班/语言版`、`互斥/prohibition`、`封面页/cover page/cover sheet`、`登录/登陆` 与 `选课规划/course plan/plan units`。

## 2026-12-16

### Added / 新增
- **Blind human grading, LLM-as-a-Judge bias controls, selective risk & campus-leakage audit, controlled ablations, and fault-injection hardening (`wxbot/study.py`, `wxbot/evaluate.py`, `wxbot/__main__.py`, `wxbot/brain.py`, `wxbot/rag.py`, `wxbot/retrieve.py`, `wxbot/llm.py`, `scripts/mutation_check.py`).**
  - Added `blind-export` / `blind-import` (shuffled opaque `blind_id` CSV without run names, routes, or judge scores + sealed key JSON + failure-mode taxonomy) and `judge-audit` (confusion matrix, Cohen's kappa, Fleiss' kappa, Rogan-Gladen bias-adjusted accuracy, same-family judge warnings, and unlabelled Australian-term campus-leakage rate).
  - Added `eval-judge` to re-score saved runs in `data/eval/results.json` with cross-family judges and optional `--aggregate majority`.
  - Added reversible `--ablate` presets (`full`, `no-rules`, `lexical-only`, `no-rerank`, `no-abstain-guard`, `pick-quotes`, `pick-ids`, `no-quotegate`) on `eval`, exact two-sided McNemar's test in `eval-diff` and `eval-ablate`, plus selective-prediction coverage / selective accuracy / false-answer risk metrics.
  - Hardened `llm._post_chat()` against HTTP 200 non-JSON / non-dict responses (raising `LLMError` so fallback and retry logic handle them safely) and `Retriever.search()` against runtime exceptions from embedders or rerankers; added offline rigor tests (`tests/test_eval_rigor.py`), fault-injection tests (`tests/test_fault_injection.py`), and an AST mutation check (`scripts/mutation_check.py`). /
  **新增盲评标注、LLM-as-a-Judge 偏差控制、选择性准确率与校区术语泄漏审计、单因素消融实验及故障注入加固（`wxbot/study.py`、`wxbot/evaluate.py`、`wxbot/__main__.py`、`wxbot/brain.py`、`wxbot/rag.py`、`wxbot/retrieve.py`、`wxbot/llm.py`、`scripts/mutation_check.py`）。**
  - 新增 `blind-export` / `blind-import`（隐藏运行名、路由与裁判打分的随机乱序盲评表与密钥 JSON，支持错误类型归因）与 `judge-audit`（裁判混淆矩阵、Cohen's kappa、Fleiss' kappa、Rogan-Gladen 偏差校正准确率、同源裁判告警及非澳洲问题中的澳洲术语泄漏审计）。
  - 新增 `eval-judge`，支持在不重跑检索与生成的情况下用跨家族裁判对既有评测结果复评并可选多数投票。
  - 在 `eval` 新增可逆单因素 `--ablate` 预设（`full`、`no-rules`、`lexical-only`、`no-rerank`、`no-abstain-guard`、`pick-quotes`、`pick-ids`、`no-quotegate`），在 `eval-diff` 与 `eval-ablate` 接入精确双侧 McNemar 检验及选择性准确率、误答风险指标。
  - 修复 `llm._post_chat()` 在 HTTP 200 返回非 JSON 或非对象时未转为 `LLMError` 的问题，并加固 `Retriever.search()` 在向量或重排异常时平滑降级为词法检索；新增离线评测严谨性测试、故障注入测试与 AST 变异测试脚本。
- **`real-export` / `real-import`: a hand-labelled test set from real questions (`wxbot/study.py`, `wxbot/__main__.py`, `docs/OPERATIONS*.md`).** Samples 150 distinct questions people actually sent (half answered, half missed at the time, fixed seed), leaving out the owner's admin chat and own WeChat, commands, small talk, greetings, screened messages, duplicates, phrasings taught word for word and questions already in `eval/questions.jsonl`, and masks phone numbers, emails and student ids. The labelled sheet becomes `data/eval/questions-real.jsonl` for `eval --questions`; both files stay in git-ignored `data/`. /
  **新增 `real-export` / `real-import`：用真实提问做人工标注测试集（`wxbot/study.py`、`wxbot/__main__.py`、`docs/OPERATIONS*.md`）。** 从日志里抽 150 道真人发过的不同问题（当时答上和没答上各一半，固定随机种子），排除作者管理员对话和作者自己的微信、命令、闲聊、打招呼、被拦下的消息、重复问题、原样教过的问法和 `eval/questions.jsonl` 已有的题，并把电话、邮箱、学号换成 `[号码]`。标注好的表转成 `data/eval/questions-real.jsonl` 给 `eval --questions` 用，两个文件都只放在不提交的 `data/` 里。
- **mypy type checking in CI, failing only on new errors (`mypy.ini`, `mypy_ratchet.py`, `mypy-baseline.json`).** The 104 errors already in `wxbot/` are counted per file and error code; CI fails when a file gets a new one. Most are `Optional` values the code already guards (SQLite rows, rerank scores), so they are left to be fixed file by file, with `python mypy_ratchet.py --update` lowering the baseline after each fix. /
  **CI 加入 mypy 类型检查，只拦新增错误（`mypy.ini`、`mypy_ratchet.py`、`mypy-baseline.json`）。** `wxbot/` 现有的 104 个错误按文件和错误类型计数，某个文件多出新错误时 CI 失败。这些错误大多是代码里已经判断过的可空值（SQLite 行、重排分数），之后按文件逐步修，每次修完运行 `python mypy_ratchet.py --update` 降低基线。

### Docs / 文档
- **Fix four-judge agreement range in README (`README.md`, `README.zh-CN.md`).** Updated the 60-question four-judge calibration agreement range from `80% to 93%` to `86.7% to 94.9%` (agreement against `gemma4:26b` and `deepseek-flash` on the stratified `r5` sample), matching the recorded calibration table. /
  **修正README中的四裁判一致率区间（`README.md`、`README.zh-CN.md`）。** 将60题四裁判交叉核对的一致率由`80%到93%`更正为`86.7%至94.9%`（对应`r5`分层抽样与`gemma4:26b`及`deepseek-flash`的一致率），与记录的校准数据表对齐。

## 2026-12-15

### Added / 新增
- **Out-of-scope abstention guards, expanded Hub card routing, and refreshed 1177-question eval baseline (`wxbot/brain.py`, `wxbot/triage.py`, `wxbot/rag.py`, `docs/EVAL.md`).** Expanded `triage.py` `_CHEAT` to block proxy attendance requests while allowing policy questions, added `brain.out_of_scope()` (`other_uni`, `proxy`, `personal`, `staff_gossip`) before generic fallback, widened `BEYOND_OVERVIEW` and `BEYOND_KEY_DATES` so concrete unit/deadline questions flow to RAG instead of stopping at summary cards, added explicit abstention instructions to `rag.py` prompts, and refreshed the 2026-12-15 1177-question eval baseline (`r10-abstain-opt` vs `r9-20261215`: abstention increased from 62% to 87% at 113/130, answerable correctness improved from 864/1047 to 874/1047 at 83%, Retrieval@5 held at 80%). /
  **新增超范围问题拒答守卫、扩展Hub卡片跳过规则并刷新1177题评测基线（`wxbot/brain.py`、`wxbot/triage.py`、`wxbot/rag.py`、`docs/EVAL.md`）。** 在`triage.py`的`_CHEAT`中补充代签/代打卡拦截（同时保留学术不端政策咨询），在`brain.py`新增`out_of_scope()`于兜底检索前拦截纯外校咨询、代做/代发邮件、个人实时状态查询与教师风评八卦，扩展`BEYOND_OVERVIEW`与`BEYOND_KEY_DATES`让具体课业或截止日期问题进入RAG，并在`rag.py`系统提示词中明确超范围拒答原则；基于2026年12月15日知识库重跑1177题全量评测后，`r10-abstain-opt`相比基线`r9-20261215`将拒答率由62%（81/130）提升至87%（113/130），有答案题正确数从864/1047增至874/1047（83%），检索命中@5保持80%（835/1047）。
- **Weekly `qa-diff` drift reminder in `📊 本周小结` (`wxbot/brain.py`, `wxbot/bot.py`).** `Brain.qa_drift_summary()` compares `qa/*.json` against the live SQLite Q&A database every Monday at 09:00 via `KB.diff_qa()` and lists owner-added or edited answers not yet synced back to the repository. /
  **周一 09:00「本周小结」新增知识库防漂移提醒（`wxbot/brain.py`、`wxbot/bot.py`）。** 每周一汇总新增调用`Brain.qa_drift_summary()`通过`KB.diff_qa()`比对线上问答库与仓库`qa/*.json`差异，列出线上新教或改过但尚未同步回GitHub的条目。

### Changed / 变更
- **Use published `quotegate>=0.2.0` package for verbatim quote parsing and sentence expansion (`requirements.txt`, `wxbot/rag.py`).** `wxbot/rag.py` now delegates `_parse()` and `sentence()` to `quotegate.parse()` and `quotegate.sentence()` while keeping domain-specific block, campus, and retired-service checks in `_why_not()`. /
  **改为直接依赖已发布的`quotegate>=0.2.0`包处理原文引用解析与整句扩写（`requirements.txt`、`wxbot/rag.py`）。** `wxbot/rag.py`的`_parse()`与`sentence()`委托给`quotegate.parse()`和`quotegate.sentence()`，同时在`_why_not()`中保留列表块、表格头表行、校区区分与停用服务校验。

### Fixed / 修复
- **Prevent false `cut_off` drops on intact `split_guide` colon-lists (`wxbot/retrieve.py`, `wxbot/rag.py`).** `Retriever` now populates `Hit.next_text` with the next chunk (`part + 1`) of the same document, and `rag._list_block()` uses `_list_continues()` to drop a trailing list only when it actually continues into `next_text` (falling back to the length check when `next_text` is `None`). /
  **修复`split_guide`完整列表块被`_list_block`误判为截断的问题（`wxbot/retrieve.py`、`wxbot/rag.py`）。** `Retriever`现在会为每条`Hit`填充同文档下一片段`next_text`（末尾为`""`），`rag._list_block()`通过`_list_continues()`仅在下一片段确实续接该列表时才拦截，未传入`next_text`时仍沿用长度兜底判断。

## 2026-12-14

### Added / 新增
- **`tools_docs` RAG source and `qa/tools-topics.json` tool Q&A (`wxbot/chunks.py`, `wxbot/rag.py`, `qa/tools-topics.json`, `qa/mamo-topics.json`, `deploy/wechat-bot-mamo.service`).** Indexed public Chinese Markdown/MDX docs from `monash-tools-docs` (`WXBOT_TOOLS_DOCS_DIR`, excluding private internal docs) as a `tools_docs` chunk source refreshed automatically by `mamo-sync`, added 7 curated Q&As covering Study Kit (install, ChatGPT/Codex/remote setup, troubleshooting), Attendance Helper, Ed Web, and Monash Hub / Miniapp status, and added concise tool recommendations to `#8` (Moodle) and `#10` (Attendance). /
  **接入工具文档 `tools_docs` 检索源与 `qa/tools-topics.json` 工具问答库（`wxbot/chunks.py`、`wxbot/rag.py`、`qa/tools-topics.json`、`qa/mamo-topics.json`、`deploy/wechat-bot-mamo.service`）。** 新增 `tools_docs` 分块源（随 `mamo-sync` 自动索引 `monash-tools-docs` 公开中文文档，跳过内部隐私工具页），新增 7 条常用工具高频问答（Study Kit 介绍与安装、ChatGPT/远程模式、诊断排错、签到助手、Ed Web 与 Monash Hub 主屏幕/小程序说明），并在 `#8`（Moodle）与 `#10`（出勤签到）中补充对应免费工具指引。
- **`propose-update` CLI subcommand and `建议 P编号` full proposal preview (`wxbot/__main__.py`, `wxbot/brain.py`).** External monitors can queue owner-reviewable `update_qa` proposals via `python -m wxbot propose-update --json-stdin --mark-shown` with WeChat byte-budget and duplicate guards, preserving curated URLs and suppressing duplicate 22:00 digest noise. Owners can inspect the untruncated proposed text via `建议 P编号` before approving (`采纳 P编号`) or rejecting (`驳回 P编号`). /
  **新增 `propose-update` 命令行与「建议 P编号」完整预览（`wxbot/__main__.py`、`wxbot/brain.py`）。** 外部监控可通过 `python -m wxbot propose-update --json-stdin --mark-shown` 提交受字节上限与重复守卫保护的 `update_qa` 待确认建议（保留原参考链接并避免 22:00 汇总重复提醒）；作者可在微信回复「建议 P编号」查看未截断的新答案全文后，再回复「采纳 P编号」或「驳回 P编号」。

### Fixed / 修复
- **Deduplicate `crosscheck` proposals and stale alerts in the 22:00 digest (`wxbot/brain.py`, `wxbot/crosscheck.py`).** Findings already queued as `update_qa` proposals are no longer repeated under `【可能过期的问答】` in the same `Brain.auto_digest()` message, and `update_qa` proposal previews now include their reference URL directly. /
  **去重22:00汇总中的官网核对提案与过期提醒（`wxbot/brain.py`、`wxbot/crosscheck.py`）。** 已转为`update_qa`优化建议的核对结果不再在同一个`Brain.auto_digest()`消息的`【可能过期的问答】`里重复列出，并在优化建议预览中直接附上参考链接。
- **Crosscheck breakdown-table false positives and raw-table replacement proposals (`wxbot/crosscheck.py`).** `check_qa()` now merges facts from all retrieved chunks of the same official page before flagging a non-year mismatch, so an answer citing an official page total (such as RM2,515 for a new Student Pass) is not flagged against an itemized fee row (`Student pass fee | RM60`) on the same page. `queue_proposals()` also skips generating automatic `update_qa` replacements from pipe-delimited table rows (`|`), while still alerting them in the 22:00 digest, and preserves the existing curated `url` (`row["url"] or f.url`). /
  **修复官网核对对明细表的误报与表格整行替换提案问题（`wxbot/crosscheck.py`）。** `check_qa()` 在非年份核对时会合并同一官方页面已检索片段的数值集合，避免将总费用（如新生学生签RM2,515）误判为与明细行（`Student pass fee | RM60`）冲突；`queue_proposals()` 不再把带竖线`|`的表格行直接生成自动替换提案（保留22:00汇总人工提醒），并优先保留问答原有`url`（`row["url"] or f.url`）。
- **Refreshed outdated Q&As and broken official links (`qa/mamo-topics.json`, `qa/parents-topics.json`).** Updated living costs to current Money Matters estimates (RM800 to RM1,500 monthly rent, RM1,500 to RM2,500 deposit, RM7 to RM30 per meal, RM100 to RM500 groceries, RM100 to RM200 utilities), updated the Student Pass link, replaced 410/404/403 URLs (Allocate+ login, Finance Helpdesk, Internal Course Transfer, Study Load, Miscellaneous Fees, Identity, Let's Begin), switched Class Timetable links to `SMA2027`, updated automatic conferral, 2027 exchange windows, attendance 7-day rule, MPU WES enrolment note, and 2027 S1 transfer deadline status. /
  **更新过期问答内容与失效官网链接（`qa/mamo-topics.json`、`qa/parents-topics.json`）。** 同步官网最新生活费估算（房租每月RM800至RM1,500、押金RM1,500至RM2,500、餐饮每餐约RM7至RM30、超市采购RM100至RM500、水电约RM100至RM200）与学生签证新链接，替换返回410/404/403或重定向的官网链接（Allocate+登录页、Finance Helpdesk、转专业、Study Load、杂费、Identity、Let's Begin），并将课表切至`SMA2027`，同步自动授予学位日程、2027年交换轮次、7天补填出勤、MPU选课说明及2027 S1转专业截止状态。

### Docs / 文档
- **Evaluation results on 1208 questions.** `docs/EVAL.md` now holds the full runs on the generated question set
  (r2 to r7, local `gemma4:26b` and `bge-m3`, 2026-12-06 and 07) instead of the 50 question runs from October, which
  moved to `docs/EVAL-50.md`; the 80 question model comparison is in `docs/EVAL-models-80.md`. The README tables now
  quote r7, with the second judge's score, the abstention rate and the known problems of the generated set. The
  report also names the question file it was run on instead of always saying `eval/questions.jsonl`. /
  **1208 题的评测结果。** `docs/EVAL.md` 换成生成题库上的完整运行（r2 到 r7，本地 `gemma4:26b` 加 `bge-m3`，12 月 6 日和
  7 日），10 月的 50 题结果移到 `docs/EVAL-50.md`，80 题的模型对比放在 `docs/EVAL-models-80.md`。README 的表格改用 r7 的
  数字，并写明第二个裁判的分数、拒答率和生成题库已知的问题。报告开头也会写出这次用的是哪个题目文件，不再一律写
  `eval/questions.jsonl`。
- Extracted the full owner command table, CLI subcommands, and environment-variable reference into [docs/REFERENCE.md](docs/REFERENCE.md) and [docs/REFERENCE.zh-CN.md](docs/REFERENCE.zh-CN.md), slimmed `README.md` and `README.zh-CN.md` to ~160 lines with 1:1 heading parity, and fixed `eval/` indentation in the project layout tree. /
  将完整的作者命令表、CLI子命令和环境变量表抽离至 [docs/REFERENCE.md](docs/REFERENCE.md) 与 [docs/REFERENCE.zh-CN.md](docs/REFERENCE.zh-CN.md)，精简 `README.md` 与 `README.zh-CN.md` 至约160行且保持中英结构一致，并修正目录树中 `eval/` 的缩进位置。

## 2026-12-13

### Docs / 文档
- Documented `quotegate` (`0.2.0`) parity in `README.md` and `README.zh-CN.md` after backporting URL query-mark, semicolon-clause, and year-filter fixes from `wxbot/rag.py`. /
  在 `README.md` 与 `README.zh-CN.md` 中补充 `quotegate` (`0.2.0`) 对齐说明（已将 `wxbot/rag.py` 的 URL 问号、分号句尾与年份过滤修复回流至独立库）。

### Added / 新增
- **Pre-write Q&A conflict guard and `crosscheck` update proposals.** `KB.check_qa_conflict()` detects exact normalized answer duplicates (blocking accidental duplicate `教` entries with an `也问` hint) and high-overlap near duplicates (warning to use `改` / `删` instead of leaving contradictory pairs). Nightly `crosscheck` findings with single-sentence mismatches also queue owner-reviewable `update_qa` proposals (`crosscheck.queue_proposals()`) surfaced once in the 22:00 digest so accepting via `采纳 P编号` updates the answer with `qa_revision` history and `撤销` / `回滚` protection. /
  **新增写前问答冲突守卫与官网核对更新提案。** 新增 `KB.check_qa_conflict()`，在 `教` 新增前拦截答案完全一致的重复条目并提示改用 `也问`，对高度相似问法/答案给出防覆盖提醒；夜间 `crosscheck` 检出单句数值与官网不一致时会自动生成待确认的 `update_qa` 优化建议并在 22:00 汇总里提醒一次，确认 `采纳 P编号` 即可带 `qa_revision` 历史留存地更新并支持 `撤销` 与 `回滚`

- **Optional RAG prompt character budget with 10% safety margin (`WXBOT_RAG_PROMPT_BUDGET`).** Deduplicates identical retrieved passages before calling the model, reserves a 10% safety margin when a character budget is configured (`0` = off by default), omits trailing passages atomically without cutting mid-sentence, keeps the top passage, and records omitted chunk ids/reasons on `rag.Result` and in `detail` (for issue #114). /
  **可选 RAG 提示词字符预算与 10% 安全余量（`WXBOT_RAG_PROMPT_BUDGET`）。** 调用模型前先去除完全重复的检索片段；开启字符预算（默认 `0` 关闭）时预留 10% 安全余量并整段剔除超出预算的尾部片段，至少保留首条片段，同时把跳过片段的编号与原因记入 `rag.Result` 和日志 `detail`（服务 #114 本地模型延迟调优）
- **Old versions of every Q&A pair, and 撤销 that survives a deploy.** Before an answer, a phrasing or a link changes,
  or a pair is deleted, merged or overwritten by `import-qa --replace`, the pair is copied into a new `qa_revision`
  table (the newest 20 per pair). Matching never reads it, so a replaced answer cannot come back as a reply.
  `历史 <编号>` lists the old versions and `回滚 <编号> [序号]` puts one back, a deleted pair under its old number.
  `撤销` is now kept in the database, so it still works after the bot restarts, and it also covers `改` and `删`. /
  **每组问答都留旧版本，撤销重启后也能用。** 答案、问法、链接被改之前，或者问答被删、被合并、被 `import-qa --replace`
  覆盖之前，先把原样存进新表 `qa_revision`（每组最多留 20 个）。匹配不读这张表，换掉的旧答案不会再被回复出去。
  `历史 编号` 列出旧版本，`回滚 编号 [序号]` 换回某一版，删掉的问答也按原来的编号恢复。「撤销」现在存在数据库里，
  机器人重启以后也能用，`改` 和 `删` 命令也能撤销
- **Topics only the owner answers.** Questions about GWP, MPU3999, and which or how many Level 1 / Level 3 units go
  straight to Waldo (`brain.FORWARD_TOPICS`). Before, they were only left untaught, so the RAG answer or the web search
  could still quote an official page about them. An answer he taught himself is still given, and the miss screen no
  longer holds a short one back. `eval/questions.jsonl` has three of them as questions that must be forwarded. /
  **只由作者回答的主题。** GWP、MPU3999、Level 1 / Level 3 能选哪些课和几门课的问题直接转给 Waldo
  （`brain.FORWARD_TOPICS`）。以前只是不教这几条，RAG 和网页搜索兜底时还是可能摘到官网的句子答出去。他自己教过的答案
  照常回复，很短的问法也不会被未命中筛选拦下。`eval/questions.jsonl` 加了三道这类题，正确结果是转给作者
- **复查 reminders for answers that go stale on a date.** `复查 <编号> 2027-02-01` (or `3个月`, `2周`) puts the pair in
  the 22:00 digest from that day on; `复查` lists them, `复查 <编号> 不用` drops one, and `看` shows the date. A pair shown
  once and not handled comes back a week later, not every night. A new answer after the date counts as the check. /
  **按日期提醒复查。** `复查 编号 2027-02-01`（也可以写 `3个月`、`2周`），到那天起 22:00 汇总里会提醒你复查这组问答。
  只发 `复查` 看列表，`复查 编号 不用` 取消，`看` 也会显示复查日期。提醒过一次没处理的一周后再提醒，不会每晚都提。
  到期后改了答案就算复查过了
- **How much of what reaches the owner he skips.** The weekly summary and `统计` count the questions forwarded to him
  and how many he answered, ignored or left open, and the weekly summary lists the last ones he ignored, so the screen
  can learn to hold them. /
  **统计转给作者的消息里有多少被忽略。** 每周小结和 `统计` 会列出转给你多少条、回答了几条、忽略了几条、还有几条没处理，
  每周小结还会列出最近被你忽略的几条，方便以后让筛选直接拦下

### Fixed / 修复
- **A 公众号 retry could get an empty reply.** When a retry of the same message arrived right after the answer was
  ready but before its callback had stored it, the retry read an empty reply and WeChat showed nothing.
  `MPServer._once` now stores the answer itself in that case, and `tests/test_mp.py` reproduces the gap every time
  (the old test only hit it now and then, on Python 3.14). /
  **公众号重试可能拿到空回复。** 同一条消息的重试刚好在答案算完、回调还没把它存好的那一刻到达时，会读到空字符串，
  微信那边就什么都不显示。现在 `MPServer._once` 遇到这种情况会自己把答案存好，`tests/test_mp.py` 加了每次都能复现的
  测试（原来的测试只是偶尔在 Python 3.14 上撞到）

### Changed / 改动
- **`import-qa --replace` keeps answers changed on the bot.** A pair taught or edited by chat since an import last found
  it the same as a file is left alone and listed, since the file may be the older side (the group pair was once taught
  only on the bot). `--force` replaces it anyway, and the old answer stays in `历史`. The new `qa-diff qa/*.json` compares
  the files with the live bot without changing anything, and lists pairs taught on the bot that are in no file. No pair
  has an import record yet, so the first `--replace` after this deploy keeps every pair that differs: run `qa-diff`
  first, then `--force` if the files are right. /
  **`import-qa --replace` 不再覆盖线上新教的答案。** 某组问答在上次导入和文件一致之后，又在微信里教过或改过，就保留
  线上的版本并列出来，因为文件可能才是旧的那一边（进群那条以前就只在线上教过）。加 `--force` 才覆盖，覆盖掉的答案在
  「历史」里还能找回。新命令 `qa-diff qa/*.json` 只比较不修改，还会列出只在线上教过、哪个文件里都没有的问答。现在还
  没有任何导入记录，所以部署后第一次 `--replace` 会保留所有不一致的问答：先跑 `qa-diff`，确认文件是对的再加 `--force`

## 2026-12-08

### Fixed / 修复
- Direct requests to order or download an academic transcript now use Monash Malaysia's transcript instructions
  before fuzzy Q&A matching can select the graduation guide. /
  申请或下载成绩单的明确问法优先使用马来西亚校区的官方办理指引，避免误命中毕业问答。
- Require topic overlap for application questions in Q&A and article matching, and promote a unique verbatim
  taught phrasing even when it falls outside the fuzzy shortlist. /
  申请类问答与文章匹配要求有主题重合。唯一的已教原句即使掉出模糊候选，也会优先使用。
- Retain cited passages for cached retrieval answers and use rule-based replies when passage search fails. /
  缓存摘录答案时保留实际引用片段，检索故障时回退到规则答案。
- Queue a late Official Account reply once per incoming message, including when timeout and completion race. /
  公众号每条消息的迟到回复只入队一次，同时处理超时和完成几乎同时发生的情况。

### Changed / 改动
- **Monash Hub guides are cut along their structure, a quote-less RAG reply can be asked again at once, and common
  terms have English synonyms.** Guide chunks follow section headings, keep a short intro and its bullet list
  together and repeat a table's header row when a table is split, so the quote checks no longer drop them as cut off.
  With `WXBOT_RAG_SYNC_RETRY=1` (off by default) a reply whose quotes were all dropped is asked once more inside the
  reply budget when at least `WXBOT_RAG_SYNC_RETRY_MIN_S` (1.5 s) is left. Retrieval now knows pairs such as 补考 /
  supplementary, 休学 / intermission and 成绩单 / transcript, on top of the owner's own synonyms; Australia-only terms
  such as OSHC are left out. Run `index --full` once after deploy so guides are cut the new way. /
  **Monash Hub 指南按结构切块，没引用的 RAG 回复可以马上重问一次，常用词加了中英同义词。** 指南切块跟着小标题走，
  引导句和下面的列表放在一起，表格拆开时每段都重复表头，摘句检查不会再当成截断的内容丢掉。设置
  `WXBOT_RAG_SYNC_RETRY=1`（默认关）后，摘句全被丢掉的回复会在回复预算还剩至少 `WXBOT_RAG_SYNC_RETRY_MIN_S`（1.5 秒）
  时马上再问一次。检索加了补考 / supplementary、休学 / intermission、成绩单 / transcript 这类中英对照，和作者自己设的
  同义词一起用；OSHC 这种只属于澳洲的词不放进去。部署后跑一次 `index --full`，让指南按新方式重新切块

## 2026-12-07

### Added / 新增
- **Full key-date milestones synced from Monash Hub.** `wxbot/hub.py` now recognizes and formats the 18 new `/key-dates`
  milestones added in Monash Hub PR #329 (orientation, teaching start, mid-semester break, add-unit deadline, fees due,
  final exam timetable, deferred/supplementary timetable, exams, results and rescheduled exams, internal transfer open/close,
  graduation application/ceremony rounds, and Monash English application, visa and start cohorts), raises the `/key-dates`
  fetch limit to 120 (180 for named holidays), and displays Chinese cohort/round names. /
  **同步Monash Hub新版完整校历节点。** `wxbot/hub.py`现已支持识别并格式化Monash Hub PR #329新增的18类重要日期节点（迎新周、新学期开学、期中假期、最后加课截止、学费缴纳截止、期末考表发布、补考与延期考考表/考试/出成绩与二次延期考、校内转澳开放与截止、毕业申请与毕业典礼、语言班申请/签证截止与开学），将`/key-dates`拉取上限提高至120条（指定假期查询为180条），并展示语言班班次与毕业季中文名称。

### Changed / 改动
- **Wider URL-diversified remote rerank pool, sigmoid relevance floor, and 6-chunk prompt.** Hybrid search now gathers
  `WXBOT_RAG_CANDIDATES` (80) lexical and vector hits and feeds a URL-diversified pool of `WXBOT_RERANK_REMOTE_POOL` (50,
  2 chunks per URL first with backfill) into the remote reranker (`BAAI/bge-reranker-v2-m3`), while keeping the local
  CPU fallback capped at `WXBOT_RERANK_POOL` (10) so it stays inside the 4 s reply budget. For calibrated `[0, 1]`
  sigmoid scores, `WXBOT_RERANK_MIN` (0.02) drops off-topic queries before calling the LLM and `WXBOT_RERANK_CHUNK_MIN`
  (0.002) strips tail noise before sending `WXBOT_RAG_LIMIT` (6) chunks. Taught Q&A chunks pass up to 1200 chars into the
  prompt so full multi-paragraph answers are not cut in half. /
  **扩大按链接多样化的远程重排候选池，引入 sigmoid 相关性下限，并将提示词片段数提升至 6 段。** 混合检索现取
  `WXBOT_RAG_CANDIDATES`（80）条词法与向量候选，按每个链接先取 2 段并补齐至 `WXBOT_RERANK_REMOTE_POOL`（50）送入远程重排
  （`BAAI/bge-reranker-v2-m3`），本地 CPU 兜底仍限制在 `WXBOT_RERANK_POOL`（10）以守住 4 秒回复预算。对 `[0, 1]` 区间的
  sigmoid 分数，第一名低于 `WXBOT_RERANK_MIN`（0.02）直接判无命中，低于 `WXBOT_RERANK_CHUNK_MIN`（0.002）的尾部噪声不进提示词，
  最终送入 `WXBOT_RAG_LIMIT`（6）段。已教问答片段上限放宽至 1200 字，避免较长回答被拦腰截断。
- **Rank-aware curated filtering, tighter card/Q&A routing, and lower false quote drops.** On the 1208-question
  benchmark (`WXBOT_RAG_PICK=ids`, `BAAI/bge-m3`, `bge-reranker-v2-m3`), combined retrieval, routing, and quote-filter
  fixes lifted answerable accuracy from **73.08% (790/1081)** to **82.98% (897/1081)** under the fixed local judge
  `gemma4:26b` (+137 / -30, net +107, McNemar `chi2 = 67.28`; Hit@5 79.19% to 83.72%, reply link 58% to 68%), and from
  **69.20% (748/1081)** to **79.56% (860/1081)** under an independent cloud judge `deepseek-flash` (+138 / -26, net +112,
  McNemar `chi2 = 75.13`). On an 80-question stratified check with the free production model (`qwen/qwen3.8-27b`, `ids`),
  P50/P95 latency was 0.75 s / 1.85 s with 0% over-4s replies and 0% uncited drops. /
  **按重排分数做精选过滤、收紧卡片与问答路由，并修复多类误删原句的规则。** 在 1208 题评测集（`WXBOT_RAG_PICK=ids`、
  `BAAI/bge-m3`、`bge-reranker-v2-m3`）上，本轮组合改动将可回答准确率从 **73.08%（790/1081）** 提升至
  **82.98%（897/1081）**（固定本地裁判 `gemma4:26b`，+137 / -30，净增 +107，McNemar `chi2 = 67.28`；Hit@5 从 79.19% 升至
  83.72%，回答带对链接从 58% 升至 68%）；独立云端裁判 `deepseek-flash` 全量复判结果从 **69.20%（748/1081）** 升至
  **79.56%（860/1081）**（+138 / -26，净增 +112，`chi2 = 75.13`）。线上免费生产模型（`qwen/qwen3.8-27b`，`ids`）在 80 题分层抽检上
  P50/P95 耗时 0.75s / 1.85s，0% 超 4 秒，0% 无引用。

### Fixed / 修复
- **Reduce alert noise from transient remote reranker timeouts.** `wxbot/rerank.py` now logs the first two consecutive
  remote reranker failures at `INFO` while falling back to the local ONNX reranker, escalating to `WARNING` only after
  `ALERT_AFTER` (3) consecutive failures across cooldown windows and resetting on the next successful call. Added a
  plain-language 6-hour-cooldown rule in `wxbot/alerts.py` so repeated reranker outages explain the local fallback
  instead of sending a generic error alert. /
  **消除远程重排偶发超时导致的误报告警。** `wxbot/rerank.py`在远程重排单次或两次超时回退本地ONNX模型时改为记录`INFO`日志，
  仅在跨越冷却窗口连续失败3次（`ALERT_AFTER`）时升级为`WARNING`，成功一次即清零；同时在`wxbot/alerts.py`补充6小时冷却的
  中文提示，避免再发送笼统的“程序报了一个错误”。
- **False quote drops in `wxbot/rag.py`.** Tightened `_YEAR` so unit codes (`FIT2004`), degree codes (`A2006`), file
  sizes (`2000 KB`), amounts (`RM2000`), statute names, full effective dates, cohort intake rules, and historical
  questions are no longer dropped as `past year`. Added URL `?` guard (`_is_url_qmark`), standalone 2-column KV table
  support, wrapped table header lookup, semicolon list items, `MAX_SENTENCE = 320`, `MAX_BLOCK = 900`, specific entity
  heading context in `_before()`, and `其(?!他|余|中)` in `_LEANS_BACK`. Curated Q&A/FAQ chunks now only suppress
  non-curated official guides when they clearly outrank them (`> 0.05` rerank margin, still filtering AU pages next to a
  Malaysia Q&A unless Australia is asked). /
  **修复 `wxbot/rag.py` 的多类原句误删。** 收紧 `_YEAR` 正则，不再把课程代码（`FIT2004`）、学位代码（`A2006`）、文件大小
  （`2000 KB`）、金额（`RM2000`）、法案名称、完整生效日期、入学年份规则和历史类提问误删为往年内容；补充 URL 中 `?` 防误切、
  两列键值对表格行、换行表头识别、分号结尾列表项、`MAX_SENTENCE = 320`、`MAX_BLOCK = 900`、`_before()` 专有小标题拼接与
  `_LEANS_BACK` 的 `其(?!他|余|中)` 排除。重排生效时，已教问答/FAQ 仅在分数明显领先（超过 0.05）时才压制官网摘句，非澳洲问题仍会隔离澳洲页面。
- **Card and Q&A short-circuiting in `wxbot/brain.py` and `wxbot/kb.py`.** Expanded `BEYOND_OVERVIEW`,
  `BEYOND_KEY_DATES`, `handbook_offering`, and `official_search` routing so specific questions try RAG first and fall
  back to the Hub card if RAG has nothing; added `_qa_misses_topic` (Latin acronyms and Chinese topic nouns) to demote
  off-topic strong Q&A matches to `check`; fixed `other unit` verification to inspect full `Result.cited_hits`; and
  reused the initial retrieval in `wxbot/evaluate.py` to avoid duplicate rerank calls. /
  **修复 `wxbot/brain.py` 与 `wxbot/kb.py` 的卡片和问答误拦截。** 扩展 `BEYOND_OVERVIEW`、`BEYOND_KEY_DATES`、
  `handbook_offering` 与 `official_search` 路由，让细节提问优先走 RAG 并在无命中时回退卡片；新增 `_qa_misses_topic` 检查
  中英文主题词缺口以将跑题强匹配降级为 `check`；修复 `other unit` 校验改为检查 `Result.cited_hits` 全文与链接；并在
  `wxbot/evaluate.py` 复用检索结果避免重复重排。

## 2026-12-06

### Changed / 改动
- **A sentence that leans back goes out with the sentence before it, and longer lists can go out.** "是的，你确实需要
  申请毕业。" alone answers a question nobody sees, so it was never sent. Now it goes with the whole sentence before
  it ("我需要申请毕业吗？是的，…"), unless that one is a heading, a list item or a table row. A list may now be 10
  items and 500 characters (was 8 and 360), so a full list of documents is not cut. With the pick by number
  prompt and the reranker this took right answers from 70.9% to 72.3% (23 wrong to right, 7 the other way, McNemar
  chi2 7.5). The check is the same for both ways of picking, so it changes the live bot too. /
  **承接上文的句子会连同前一句一起发，较长的列表也能发了。** “是的，你确实需要申请毕业。”单独发出去，看的人不知道在回答什么，
  所以以前不发。现在会连同前面的整句一起发（“我需要申请毕业吗？是的，…”），前一句是标题、列表项或表格行时除外。列表现在最多
  10 项、500 字（原来是 8 项、360 字），一份完整的材料清单不会被截掉。配合按编号挑句子和重排，答对率从 70.9% 提到 72.3%
  （23 题由错变对，7 题由对变错，McNemar 卡方 7.5）。两种挑句方式用的是同一套检查，所以线上机器人也会受影响。
- **The live bot searches with bge-m3.** All 1208 eval questions were answered three times by the same model
  (gemma4:26b on a local GPU, which also judged), changing only the search: bge-small 57% right, bge-m3 61%
  (97 questions went from wrong to right and 54 the other way, McNemar chi2 11.7), bge-m3 with the reranker
  63%, which is not a significant step over bge-m3 alone (69 against 53, chi2 1.8) and costs 0.4 s more. So
  `.env` on the VPS now has `WXBOT_EMBED_MODEL=BAAI/bge-m3` and the reranker stays off. The vectors were made
  in a copy of the knowledge base and copied in, so the switch took seconds. /
  **线上机器人改用 bge-m3 检索。** 1208 道评测题由同一个模型（本地 GPU 上的 gemma4:26b，同时当裁判）回答了三遍，只换检索：
  bge-small 答对 57%，bge-m3 61%（97 题由错变对，54 题由对变错，McNemar 卡方 11.7），bge-m3 加重排 63%，比只用 bge-m3
  的提升不显著（69 对 53，卡方 1.8），还多 0.4 秒。所以服务器的 `.env` 现在是 `WXBOT_EMBED_MODEL=BAAI/bge-m3`，重排不开。
  向量先在知识库副本里算好再搬进来，切换只用了几秒。

### Fixed / 修复
- **A deadline question about one thing no longer gets the answer about another.** "护照最晚什么时候要交？" shared only
  最晚 and 什么时候 with the taught phrasing "最晚什么时候到学校" and got the Student Pass answer at 0.75. Those words
  say what kind of answer is wanted, not what it is about, and they are rare among the phrasings, so they weighed a
  lot. A phrasing that shares only such words with a question now counts half (a question made of nothing else
  still matches on them). In the 1208 eval questions this changes the answer of 6 deadline questions, all of
  which got the visa answer before; with the passages instead, 5 of them were answered right in the eval run that
  tried it and none got worse. No hand written question changes. /
  **问某件事截止时间的问题，不会再拿到另一件事的回答。** "护照最晚什么时候要交？"和教过的问法"最晚什么时候到学校"只共有
  "最晚""什么时候"，却以 0.75 拿到了学生签证的回答。这些词只说明想要什么样的答案，不说明问的是什么事，又很少出现在教过的问法里，
  所以权重很高。现在如果问法和问题只共有这类词，分数只算一半（问题本身只有这些词时照常匹配）。1208 道评测题里这会改变 6 道
  截止时间题的回答，它们原来都拿到签证的回答；改走资料检索后，在试过的那组评测里有 5 道答对，没有一道变差。手写的题一道都没变。
- **The eval judge knows the bot answers with quotes.** The judge prompt said a reply with only a link is wrong,
  and gemma4:26b read our quoted replies that way: 127 of the 1143 replies that hold every expected point word for
  word were marked wrong, with reasons like "it only copies the source". The prompt now says quoting is how this
  bot answers and to judge only whether the quotes cover each expected point. Judged again, 120 of the 127 are
  right and none of 39 right ones turned wrong. Every run reads about 6 points higher (bge-m3: 61% to 67%); the
  order of the runs and the bge-small to bge-m3 step stay the same. /
  **评测裁判知道机器人是用摘句回答的。** 原来的提示词说“只给链接算不正确”，gemma4:26b 把我们的摘句回答也当成这种情况：
  1143 个一字不差地包含所有参考要点的回答里，有 127 个被判错，理由是“只是摘录原文”。现在提示词写明摘句就是这个机器人的回答方式，
  只看摘出的内容有没有覆盖每条要点。重判后这 127 个里有 120 个是对的，39 个原本判对的没有一个变错。每组的答对率都高了大约
  6 个百分点（bge-m3 从 61% 到 67%），各组的先后顺序和 bge-small 到 bge-m3 的提升都不变。
- **The log says when the search model does not match the index.** An eval run without `.env` searched the bge-m3
  index with the default bge-small. Vectors of two models cannot be compared, so it found passages by words only and
  got the right page for 67% of the questions instead of 79%, with nothing in the log. Now it warns
  `search: only N of M passages have … vectors` and names the model the rest were made with. /
  **检索模型和索引不一致时，日志里会写出来。** 有一次评测没有加载 `.env`，用默认的 bge-small 去搜 bge-m3 的索引。两个模型的向量
  不能比，所以只能靠词语找，正确页面只找到 67%，正常是 79%，日志里却什么都没有。现在会警告
  `search: only N of M passages have … vectors`，并写出其他片段是用哪个模型算的。
- **A sentence found on several pages is quoted once.** An official page and the Hub's copy of it often hold the
  same sentence, and the model quoted it from each, so a student got one line four times (the eduroam answer).
  81 of the 743 passage answers in the bge-m3 eval run had this. The sentence now goes out once, under the
  taught answer or the FAQ when one of them has it, and is not counted as a quote left out. /
  **同一句话在几个页面里都有时，只摘一次。** 官网页面和 Hub 上的中文版经常有同一句话，模型从每一页各摘一次，学生就会看到同
  一行出现四遍（eduroam 那题就是这样）。bge-m3 那轮评测的 743 个资料回答里有 81 个是这种情况。现在这句话只发一次，如果问答库或
  FAQ 里有，就挂在它们下面，也不再算作被删掉的句子。
- **`ask` and `coverage` read the search index before the first question,** as the bot does at start-up.
  Building the word index of 11 000 passages takes longer than the search may wait, so `ask --rag` always
  answered "rag search timeout". /
  **`ask` 和 `coverage` 在第一个问题之前先读一遍检索索引，** 和机器人启动时一样。给 1.1 万段资料建词语索引的时间比检索能等
  的时间长，所以之前 `ask --rag` 总是“rag search timeout”。

### Added / 新增
- **The reranker can run on another machine (`WXBOT_RERANK_URL`).** The local bge-reranker-base on the VPS takes
  about 0.7 s a question on the CPU. With the pick by number prompt it took right answers from 63.1% to 66.0% on
  the 1081 answerable eval questions (77 wrong to right, 46 the other way, McNemar chi2 7.3), so it is worth having,
  and a GPU box can run the bigger bge-reranker-v2-m3 much faster. That box can be rebooted or out of GPU memory,
  so a call that fails or takes longer than `WXBOT_RERANK_TIMEOUT` (1.5 s) falls back to `WXBOT_RERANK_MODEL` when
  it is set, else the search keeps its own order, and the remote one is not asked again for 60 s. Off unless
  set. /
  **重排模型可以放在另一台机器上跑（`WXBOT_RERANK_URL`）。** VPS 上本地的 bge-reranker-base 用 CPU 每题大约 0.7 秒。配合
  按编号挑句子，它在 1081 道有答案的评测题上把答对率从 63.1% 提到 66.0%（77 题由错变对，46 题由对变错，McNemar 卡方 7.3），
  值得开；GPU 机器可以更快地跑更大的 bge-reranker-v2-m3。那台机器可能重启或显存不够，所以调用失败或超过
  `WXBOT_RERANK_TIMEOUT`（1.5 秒）时，设置了 `WXBOT_RERANK_MODEL` 就退回本地模型，没设置就保持检索原来的顺序，
  并且 60 秒内不再请求远程服务。不设置就不开。
- **The model can pick sentences by number (`WXBOT_RAG_PICK=ids`, off by default).** Passages are shown as numbered
  sentences (`[2.3] …`) and the model gives only the numbers, so it cannot misspell or invent a quote. On the 1081
  answerable eval questions (gemma4:26b answering and judging): 67.1% to 69.0% right (59 against 38, chi2 4.1),
  quotes not found 38 to 5, forwards 146 to 108, p50 1.51 s to 1.22 s, about 20% more prompt tokens. Off until set
  in `.env`, because these numbers come from one local model and the live one should be checked first. /
  **模型可以按编号挑句子（`WXBOT_RAG_PICK=ids`，默认关闭）。** 资料显示成带编号的句子（`[2.3] …`），模型只回编号，所以不会
  抄错或编句子。在 1081 道有答案的评测题上（gemma4:26b 回答并打分）：答对率 67.1% 到 69.0%（59 对 38，卡方 4.1），摘句对不上
  原文的 38 次降到 5 次，转给作者的 146 题降到 108 题，P50 从 1.51 秒到 1.22 秒，提示词多用大约 20% 的 token。要在 `.env`
  里设置才会打开，因为这些数字来自一个本地模型，线上模型要先确认。
- **bge-m3 as a vector model, and an optional reranker (`wxbot/rerank.py`).** On the 1081 answerable eval
  questions the right page was in the 5 passages the model sees for 71% of them with bge-small, 77% with
  `WXBOT_EMBED_MODEL=BAAI/bge-m3` (0.13 s a question) and 79% with bge-m3 plus
  `WXBOT_RERANK_MODEL=Xenova/bge-reranker-base:onnx/model_quantized.onnx` (0.8 s). Both stay off until set in
  `.env`; switching the vector model means embedding every passage again (operations §10). /
  **可以用 bge-m3 做向量模型，另加一个可选的重排模型（`wxbot/rerank.py`）。** 在 1081 道有答案的评测题上，模型能看到的
  5 段里有正确页面的比例：bge-small 是 71%，`WXBOT_EMBED_MODEL=BAAI/bge-m3` 是 77%（每题 0.13 秒），bge-m3 加上
  `WXBOT_RERANK_MODEL=Xenova/bge-reranker-base:onnx/model_quantized.onnx` 是 79%（0.8 秒）。两个都要在 `.env` 里设置才会
  打开；换向量模型要把所有片段重新算一遍（运维手册第 10 节）。

### Changed / 改动
- **The passage search starts before the rules.** A 300 question run with the reranker found the right page more
  often but answered fewer right (52% to 42%), because the search ran after the rules and its extra time came out
  of the 4 s reply budget: 40% of the model calls timed out. Started first, it runs while the rules wait for the
  Hub; on 90 questions the timeouts went back to 8% and 61% were answered right. /
  **片段检索在规则之前就开始。** 开着重排跑 300 道题时，找到正确页面的更多了，答对的反而少了（52% 降到 42%）：检索排在规则
  后面，多出来的时间从 4 秒的回复预算里扣，40% 的模型调用超时。现在检索先开始，和规则等 Hub 的时间重叠；在 90 道题上超时
  回到 8%，答对 61%。

### Fixed / 修复
- **The retriever has its own database connection.** With the search in a thread, it and the rules used one
  sqlite3 connection at the same time and eval stopped with "bad parameter or other API misuse". Found in eval,
  before it reached the bot. /
  **检索器用自己的数据库连接。** 检索放进线程以后，它和规则同时用同一个 sqlite3 连接，评测报错
  “bad parameter or other API misuse”。是评测发现的，没有上线。

## 2026-12-05

### Added / 新增
- **About 1000 generated eval questions (`eval-generate`, `wxbot/evalgen.py`).** 50 hand-written questions give a
  95% interval about 25 points wide, too wide to compare models. Questions are now also written by a model from
  the taught pairs, articles, Hub FAQ and a fixed sample of Hub pages, with the document's link as the expected
  link. Reference points must be copied word for word from the document and are checked against it; questions
  that copy a title or a taught phrasing, and near duplicates, are dropped. About 120 are questions the bot
  should forward. /
  **大约 1000 道自动生成的评测题（`eval-generate`，`wxbot/evalgen.py`）。** 50 道人工题的 95% 区间大约 25 个百分点宽，
  比不出模型高低。现在用模型从已教问答、公众号文章、Hub FAQ 和固定抽样的 Hub 页面出题，资料的链接就是期望链接。参考要点必须
  从资料原文一字不差地摘，并核对确实在原文里；照抄标题或已教问法的题、几乎重复的题会丢掉。另有大约 120 道应该转人工的题。
- **Eval runs that last days on the free tier.** Progress is saved after each question and a stopped run goes on
  (`--fresh` starts over); a 429 is waited out and asked again instead of counted as a wrong answer; and eval
  keeps 300 requests a day and half the tokens a minute of the live bot's model free, so students still get
  answers while it runs. /
  **能在免费额度上跑好几天的评测。** 每道题做完就存进度，停了再跑会接着来（`--fresh` 从头开始）；遇到 429 会等完再问，
  不算答错；评测给线上机器人用的模型每天留 300 次请求和每分钟一半的 token，跑评测时同学照样有额度问问题。
- **Study tools (`wxbot/study.py`, operations §11).** `label-export` / `label-import` turn an eval run into a
  spreadsheet to mark by hand and back into `eval/labels.jsonl`; the report now gives Cohen's kappa next to the
  judge's agreement. `misses-export` / `misses-summary` list the questions of the last days that failed, grouped,
  without user ids, with a first guess at the cause, and count symptom against cause. `eval-diff` compares two
  runs question by question. /
  **分析工具（`wxbot/study.py`，运维手册第 11 节）。** `label-export` / `label-import` 把一次评测导出成表格人工打分，
  再导回 `eval/labels.jsonl`，报告里在一致率旁边加上 Cohen's kappa。`misses-export` / `misses-summary` 导出最近答不上的问题，
  同一个问题合并，不带用户 id，附自动猜的原因，再按“结果 × 原因”统计。`eval-diff` 逐题对比两次评测。

- **A second try for the RAG answer.** When none of the model's quotes could be sent, the reasons ("资料里找不到这句原文",
  "这是某个条件下面的列表项") go back to it once, in the background, as LPO (ASPLOS 2026) feeds the verifier's answer
  back to the model. A reply that passes the same checks is cached for the next person who asks; the student who
  asked first is not kept waiting. `WXBOT_RAG_RETRY=0` turns it off. /
  **RAG 回答多一次机会。** 模型摘的句子一句都发不出去时，把原因（"资料里找不到这句原文"、"这是某个条件下面的列表项"）
  在后台发回给模型再问一次，思路跟 LPO（ASPLOS 2026）把验证器的结果反馈给模型一样。新回答通过同样的检查才写进缓存，
  下一个人问时直接用；先问的同学不用多等。`WXBOT_RAG_RETRY=0` 可以关掉。
- **Suggested phrasings are checked against the other pairs.** `KB.phrase_conflicts` adds the phrasing inside a
  savepoint, runs the real matching on every phrasing of the other pairs and on the questions they answered in the
  last 30 days, and rolls back. At 22:00 a suggestion that would take any of them is dropped and listed with why;
  `采纳` checks again; `也问` still adds what the owner sent but says which questions now go to that pair. The idea
  of a model suggesting and a check deciding is from LPR (ISSTA 2024). /
  **新问法会先对照其他问答检查。** `KB.phrase_conflicts` 在 savepoint 里临时加上这个问法，用真实的匹配把其他问答的所有问法、
  以及它们最近 30 天答过的学生问题都跑一遍，再回滚。22:00 汇总时会抢走别人问题的建议直接驳回并写明原因；`采纳` 时再查一次；
  `也问` 照样加上作者发的问法，但会告诉作者哪些问题会改成匹配到这一条。模型提议、规则把关的思路来自 LPR（ISSTA 2024）。
- **Taught answers that may be out of date.** `wxbot/crosscheck.py` compares the amounts of money, shares, lengths
  of time and years in a taught answer with the closest sentence on an official page (the Hub's guides and FAQ),
  about 30 answers a night in turn, and lists the ones that differ in the 22:00 digest, each once. Nothing is
  changed by it. The idea of comparing two sources that should agree is from differential testing (DLLens, TOSEM 2025). /
  **可能过期的问答。** `wxbot/crosscheck.py` 把教过的问答里的金额、百分比、时长和年份，跟官网（Hub 的指南和 FAQ）上最接近的一句比较，
  每晚轮流查约 30 条，不一样的列在 22:00 汇总里，每处只提一次，不会自动改任何东西。拿两个本该一致的来源互相比对，
  是差分测试的思路（DLLens，TOSEM 2025）。

### Fixed / 修复
- **A Hub card no longer blocks a better answer.** On the 1208 eval questions, 64 got Monash Hub's key dates
  table or a degree or unit overview card, and only 12 of them were right: "公共假期关门的日期在哪里能看到" got the
  next holidays, "药物科学学士的认证机构是哪家" got the degree's overview. The card was sent as the answer and the RAG
  answer was never asked. Now when the question has a word the card does not (在哪, 怎么, 能不能, 认证, 学费, 申请
  and so on), the RAG answer goes first and the card is sent only when there is none. For a question naming a
  unit, the RAG answer must name that unit too. /
  **Hub 的卡片不再挡住更好的答案。** 1208 道评测题里，有 64 道拿到的是 Monash Hub 的重要日期表或者学位、课程介绍卡，只对了
  12 道：问"公共假期关门的日期在哪里能看到"给的是接下来的假期，问"药物科学学士的认证机构是哪家"给的是学位介绍。卡片直接当答案
  发出去，RAG 根本没被问到。现在问题里有卡片上没有的词（在哪、怎么、能不能、认证、学费、申请等），就先让 RAG 答，RAG 答不出来
  才发卡片。问题里有课程代码的，RAG 的答案也必须提到这门课。
- **Lists and table rows are sent with what makes them readable.** 298 of the 1081 answerable eval questions
  were forwarded, 172 of them with the right page found. The most common reason was that every quote the model
  took was left out: 116 list headers ending in a colon, 109 list items and 110 table rows, which cannot be read
  alone. A list header now goes with its list, a list item with its header and the rest of the list (one item
  alone hides the others in "同时满足以下要求"), and a table row under the first row of its table. Still left out:
  a header that points back ("如果你没有满足上述任何一项要求："), a list that may go on in the next chunk, and
  anything longer than 360 characters. /
  **列表和表格行会带上能看懂它的部分一起发。** 1081 道能答的评测题里有 298 道转了人工，其中 172 道其实已经找到了正确的页面。
  最常见的原因是模型摘的句子全被丢掉了：以冒号结尾的列表标题 116 句、列表项 109 句、表格行 110 句，单独拿出来都看不懂。现在
  列表标题会连着下面的列表一起发；列表项会带上标题和整个列表（"同时满足以下要求"只发一项会让人以为只有这一项）；表格行会带上
  表格第一行。仍然不发的：指向前文的标题（"如果你没有满足上述任何一项要求："）、可能接到下一段的列表、超过 360 字的内容。
- **Eval knows the daily token cap.** Groq caps tokens a day at 200000 per model, which the headers do not show,
  and question writing reached it on the first day. Without this a model run on qwen would have used up the
  live bot's day. Eval now counts its own tokens in `data/eval/tokens.jsonl` and takes at most 120000 a day of the
  live bot's model, 190000 of others. `--sample N` runs a model on a fixed random N of the questions, which can be
  made bigger later without asking any question twice. /
  **评测会看每天的 token 上限了。** Groq 每个模型每天最多 20 万 token，返回头里看不到这个数，第一天出题就用到了上限。
  不改的话，在 qwen 上跑评测会把线上机器人当天的额度用光。现在评测自己记用了多少 token（`data/eval/tokens.jsonl`），
  线上机器人用的模型每天最多用 12 万，其他模型 19 万。`--sample N` 让模型只跑固定随机的 N 道题，以后可以加大 N，
  已经问过的题不会再问。
- `eval` no longer saves answers into the live knowledge base: with Tavily or the AI life answer on, a test question
  that reached them was stored as a new Q&A. It also leaves those two layers out unless `--web` is given, so runs stay
  comparable with the older ones and do not use up the Tavily quota. The judge's token limit and extra fields can now
  be set (`WXBOT_JUDGE_MAX_TOKENS`, `WXBOT_JUDGE_EXTRA`) for a reasoning model. /
  `eval` 不会再把回答存进线上知识库：开着 Tavily 或 AI 生活回答时，走到这两层的评测题会被存成新的问答。评测默认也不走这两层，
  加 `--web` 才走，这样结果能和以前的比，也不会用光 Tavily 的额度。裁判的 token 上限和额外参数可以设置了
  （`WXBOT_JUDGE_MAX_TOKENS`、`WXBOT_JUDGE_EXTRA`），方便用推理模型当裁判。

What the first misses export showed (225 distinct questions of the last 90 days, read one by one). /
第一次导出答不上的问题（最近 90 天，225 个不同的问题，逐条看过）后发现并修掉的：

- **More ways of saying thanks are taken as the end of the chat.** "好嘟感谢学长", "OK谢谢，不好意思",
  "非常感谢你的耐心回答", "感谢，我的问题已经解决了", "神医[强]", "[Worship]", "没关系 早点休息" and others still went to the
  owner. WeChat's emoji with English names ("[Worship]", "[Lol]") are now read as emoji. /
  **更多道谢的说法会被当成结束语。** "好嘟感谢学长"、"OK谢谢，不好意思"、"非常感谢你的耐心回答"、"感谢，我的问题已经解决了"、
  "神医[强]"、"[Worship]"、"没关系 早点休息" 等以前还会转给作者。英文名字的微信表情（"[Worship]"、"[Lol]"）也当表情处理。
- **Small talk no longer gets an AI answer.** All ten AI life answers in the export went to remarks made to the
  owner, not questions, and each was saved into the knowledge base as a question and answer. A message now has to
  ask something, or be about everyday life, before the AI may answer it. The ten saved pairs are still there and
  are for the owner to delete. /
  **闲聊不再触发 AI 回答。** 导出里 10 条 AI 生活回答全是跟作者聊天的话，不是问题，而且每条都被存成了一条问答。现在消息要
  真的在问什么，或者是生活类的，AI 才会回答。已经存进去的 10 条还在，需要作者自己删。
- **Topic words the bot did not know.** Panopto, elective, prerequisite, prohibition, MPU, MDAC, iKad, 寒假, 暑假,
  选修, 必修, 辅修, 先修, 互斥 and IT部门 now count as about study, so these questions go to the owner instead of
  being treated as unrelated. /
  **补上不认识的主题词。** Panopto、elective、prerequisite、prohibition、MPU、MDAC、iKad、寒假、暑假、选修、必修、辅修、
  先修、互斥、IT部门 现在算作学习相关，这些问题会转给作者，不会被当成无关的话。
- **Better first guesses in `misses-export`.** "2001" in "1001 明年学2001" was taken as a year, "开学" inside
  "开学生证明" as a date, every message with "学校" as a policy question, and Panopto or 寒假 as out of scope. New
  causes: thanks and greetings, follow-ups that need the message before, places and maps, accounts and systems,
  unit rules, and remarks that are not questions. Mixed Chinese and English is now the last guess, not the first. /
  **`misses-export` 的自动归类更准了。** 以前 "1001 明年学2001" 里的 2001 被当成年份，"开学生证明" 里的 "开学" 被当成日期，
  带 "学校" 的都算政策类，Panopto、寒假算超出范围。新加的原因：道谢和打招呼、要看上一句才懂的追问、问地点和地图、
  账号和系统操作、选课和单元规则、不是问题的闲聊。"中英混写" 改成最后才考虑。

## 2026-12-04

### Fixed / 修复
- **The AI life answer no longer answers visa or exam questions worded the way students type them.** Rewording
  questions on purpose (metamorphic testing, after Tian et al., EMSE 2021) showed that "我的sp快expire了",
  "pass 快过期了怎么弄", "i-Kad 丢了", "我还能留在马来西亚打工吗", "卷子没过咋整", "fail 了一门会怎样",
  "sick 没去 quiz 咋办", "分数什么时候出" all passed as low risk, so with `WXBOT_AI_LIFE=1` a free model could answer
  them. The block list now has these words, and on top of it the AI answer is an allow list: only questions that read
  as everyday life, or mention nothing the bot covers, get it. Anything else about study goes to the owner. The check
  also reads what the same person sent in the last `WXBOT_PENDING_QUIET_S` seconds, so "我的签证快到期了" followed by
  "附近哪里能办" is not treated as a life question. /
  **AI 生活回答不会再回答换了说法的签证、考试问题。** 故意把问题换个说法再测（蜕变测试，参考 Tian 等人 EMSE 2021
  的论文），发现 "我的sp快expire了"、"pass 快过期了怎么弄"、"i-Kad 丢了"、"我还能留在马来西亚打工吗"、"卷子没过咋整"、
  "fail 了一门会怎样"、"sick 没去 quiz 咋办"、"分数什么时候出" 都被当成低风险，开了 `WXBOT_AI_LIFE=1` 时会交给免费模型回答。
  现在黑名单补上了这些词，并且 AI 回答改成白名单放行：只有明显是日常生活、或者跟学业完全无关的问题才走 AI，其余跟学习沾边的都转给作者。
  判断时还会带上这个人在 `WXBOT_PENDING_QUIET_S` 秒内发的前几条，所以先发 "我的签证快到期了" 再发 "附近哪里能办"，
  不会被当成生活问题。

### Added / 新增
- `wxbot/metamorphic.py` and `tests/test_metamorphic.py`: three relations (synonym, English word, unrelated remark in
  front) applied to 12 high risk seed questions and 4 life ones, plus the questions above as regression cases. /
  `wxbot/metamorphic.py` 和 `tests/test_metamorphic.py`：三种蜕变关系（同义词、换成英文词、前面加无关的话），作用在
  12 道高风险种子题和 4 道生活题上，上面那些漏判也写成了回归用例。
- `python -m wxbot eval --variants` asks every answerable question reworded and reports how many rewordings still get
  the expected link; `--baseline` answers with only the top retrieved link, as a floor for the other runs; the rates
  over few questions show a 95% Wilson interval. The idea of a plain baseline and honest intervals comes from
  Tian et al., IJCAI 2023. /
  `python -m wxbot eval --variants` 把能答的题换说法再问，报告换了说法后还带对链接的比例；`--baseline` 只回检索第一名的链接，
  作为其他运行的下限；题少的比例带 95% Wilson 置信区间。加简单基线和置信区间的想法来自 Tian 等人 IJCAI 2023 的论文。

## 2026-12-02

### Fixed / 修复
- **Smarter admin knowledge intake, phrase editing, PCWeChat quote replies, and AU-only web filtering.**
  - Plain knowledge statements from the owner now search existing Q&As across phrasings, answers and RAG before saving,
    asking whether to merge/supplement an existing Q&A (with suggested new phrasings) or save a new Q&A with clean
    student questions instead of truncating the first 15 characters.
  - Added direct phrase replacement (`把 #编号 的问法改成 …`, `confirm_set_phrases` with `撤销` undo) and grounded the
    admin LLM prompt with the exact real command list so it never invents fake commands like `改 116 触发词 …`.
  - PCWeChat (`wxbot/pcwx.py`) now parses WeChat quote-reply messages (`Type=49`, `<type>57</type>`) and forwards the
    quoted text to `Brain.handle`.
  - Official Tavily fallback now strips Markdown headings, filters low-score hits, and rejects Australia-only `monash.edu`
    snippets for Malaysia questions so unrelated AU contact/scam pages are never auto-saved or proposed as `update_qa`. /
  **修复管理员口语补充盲目新建、编造假命令、微信引用消息无响应、以及澳洲官网杂讯污染汇总。**
  - 管理员直接发一段知识时，会先跨问法、答案正文与 RAG 搜相关旧问答，优先建议融合补充到对应旧条（并顺带加触发问法），
    或生成干净的学生问法再等确认，不再截断前 15 个字直接硬建新条。
  - 新增直接修改触发问法（`把 #编号 的问法改成 …` 及口语解析，支持「撤销」），并在管理员提示词中写死真实命令表，
    杜绝模型编造 `同义词 116 …` / `改 116 触发词 …` 等假命令。
  - `wxbot/pcwx.py` 支持解析微信引用回复（`Type=49` / `<type>57</type>`），引用机器人消息追问不再石沉大海。
  - Tavily 官网补查自动清理 Markdown 标题符号、过滤低分结果，并拒绝用纯澳洲 `monash.edu` 片段回复马来西亚提问或写入自动知识库/优化建议。

## 2026-11-30

### Changed / 变更
- **Prepared the repository to be public.** Added the All Rights Reserved `LICENSE` used by mumguide-wechat-bot and a
  License section in both READMEs; the README note now says this is the deployed repository and mumguide-wechat-bot is
  an earlier public copy; dropped the remark that users need not be told about `删除我的数据`. /
  **为公开仓库做准备**：加入与 mumguide-wechat-bot 相同的保留所有权利 `LICENSE`，中英文 README 增加许可证一节；
  README 开头改为说明这是实际部署的仓库，mumguide-wechat-bot 是早期公开副本；删去"不需要告诉用户可以发「删除我的数据」"的说明。

## 2026-11-27

### Added / 新增
- **Risk-tiered web fallback, auto-KB/RAG updates, and nightly 22:00 review digest (`wxbot/websearch.py`).**
  Existing local KB, Hub API, articles and local RAG always run first. Only when local lookup misses:
  (1) LLM rewrites colloquial questions into bilingual search queries to re-check local RAG and optionally search
  `monash.edu.my` + `monash.edu` via Tavily (`WXBOT_TAVILY_KEY`), verified word-for-word through `rag.py` with
  Malaysia/Australia campus tagging; high-risk misses still forward to the owner.
  (2) Low-risk everyday life/general questions (`WXBOT_AI_LIFE=1`) get a clearly labelled AI answer without
  auto-forwarding (students can still reply `人工`).
  (3) Verified new answers are saved to KB (`source='auto_web'` / `'auto_ai'`) and incrementally synced into RAG
  chunks (`chunks.sync_qa_row`). Improvements, new phrasings, or merges when a broader Q&A subsumes a narrower one
  are never applied silently: they are queued in `kb_proposal` and sent in a nightly 22:00 digest for the owner to
  review with `建议` / `采纳 P编号` / `驳回 P编号` (with `撤销` support). /
  **风险分层联网补漏、知识库/RAG 自动增量更新与每晚 22:00 审阅汇总（`wxbot/websearch.py`）**。
  现有本地知识库、Hub API、公众号文章和本地 RAG 始终最先执行；仅当本地未命中时：
  (1) 用大模型改写中英检索词重查本地 RAG，并可选通过 Tavily（`WXBOT_TAVILY_KEY`）补充检索 `monash.edu.my` 和
  `monash.edu` 官网，仍然走 `rag.py` 逐字原文核对与大马/澳洲区分，高风险查不到仍转作者；
  (2) 低风险生活/通用类问题（`WXBOT_AI_LIFE=1`）由 AI 兜底回答并附免责声明，默认不转人工（回复「人工」照常转）；
  (3) 通过校验的新回答自动入库（区分 `auto_web` / `auto_ai` 来源）并增量更新 RAG 片段索引；针对已有问答的补充问法、
  优化或“宽问答合并窄问答”绝不静默覆盖，而是写入 `kb_proposal` 建议队列，每晚 22:00 汇总推送给作者，用 `建议` /
  `采纳 P编号` / `驳回 P编号` 一键处理（支持「撤销」）。
- **Admin-only natural-language help and management assistant (`wxbot/admin_nlp.py`).** Admins can ask in plain
  Chinese what commands exist or how to use a feature (e.g. "有哪些指令", "怎么拉黑一个人"), check pending/blacklist/stats,
  and request Q&A edits, partial updates, appends, deletions or moderation actions in everyday wording. Fast rules
  handle common intents directly; when `WXBOT_LLM_KEY` (or optional `WXBOT_ADMIN_LLM_*`) is configured, an LLM
  translates flexible admin requests against matching KB rows. Every write action previews the change and waits for
  `1` to confirm (with `撤销` undo support, including restoring a deleted Q&A). Strictly gated to admin IDs; normal
  users and the student-facing rule/RAG answering path are unchanged. /
  **仅对管理员生效的自然语言指令问答与口语管理助手（`wxbot/admin_nlp.py`）**。管理员可以直接问“有哪些指令”“怎么拉黑一个人”
  获得专属说明，也可以直接用大白话查看待答/黑名单或增删改补问答（如“把 #12 删掉”“给 #12 补充一句…”“把学生证那条里的
  RM50 改成 RM80 并去掉旧网址”）。常见请求由规则即时识别，复杂局部修改会复用现有免费模型（也支持 `WXBOT_ADMIN_LLM_*`
  单独指定模型）解析；所有写操作都会先给出修改前后预览并等回 `1` 确认，确认后仍支持「撤销」（含恢复刚删掉的问答）。
  严格限制仅管理员 ID 触发，普通用户和对外问答/RAG 路径完全不变。
- **Per-user no-forward (`不转`) and mute (`拉黑`) moderation rules.** The owner can reply `不转 <pending id>` to stop
  forwarding a specific user (the bot still answers what it knows, drops all mentions of the owner or human handoff,
  and gives self-service links on misses) or `拉黑 <pending id>` to ignore all messages from that user silently across
  公众号, MonashGuide private/group chats (unified by `wxid`), and iLink. Existing open pending items for that user are
  closed automatically. `黑名单` lists active rules and `解除 <index|#pending id>` lifts them; rules are stored outside
  `contact` so `删除我的数据` cannot clear them, and admins cannot be blocked. /
  **按用户设置「不转人工」与「彻底拉黑」**。作者可以对指定待答编号回复 `不转 编号`（机器人能答的照常答，但答不上来、
  发「人工」或私聊要进群都不再转给作者，也不再提作者或人工，只给 Monash Hub 和往期文章链接）或 `拉黑 编号`（在公众号、
  MonashGuide 私聊与所有群聊以及 iLink 彻底静默，不回复任何消息）。设置时会自动关闭该用户当前未处理的待答；
  `黑名单` 查看名单，`解除 序号`（或 `#待答编号`）恢复正常；规则单独存表，无法被「删除我的数据」清掉，且禁止拉黑管理员。

## 2026-11-26

### Fixed / 修复
- Deployment staging directories now use mode 755 before rsync, so the service user can enter the application
  directory after an automatic deployment. / 自动部署暂存目录在同步前设为 755，避免应用目录继承 700 权限导致服务无法启动。
- Answered questions without a specific Hub page now link the homepage too. The earlier fix covered only
  unanswered questions; taught answers (such as Maybank), articles, RAG sources and owner replies still appended
  the encoded question. Removed that URL builder and added the Maybank regression for all three channels. /
  已答复但没有具体 Hub 页面的消息也改用首页。之前只修了未命中回复，已教问答（如 Maybank）、文章、RAG 来源和作者回复
  仍会附上编码后的整句问题。移除该搜索链接生成函数，增加三个渠道的 Maybank 回归测试。

## 2026-11-19

### Added / 新增
- **Merging to main deploys.** After the tests pass on `main`, GitHub Actions sends that commit to the VPS with a key
  that can only run `deploy/receive.sh` there. It installs and restarts, and puts the previous code back if the bot is
  not running 8 seconds later. Q&A files still need `import-qa` by hand; the run leaves a notice when they changed.
  `push.sh` now refuses a checkout that is not `origin/main`: the server had been running a laptop copy from 11
  November, so pull requests #86 to #95 were merged but not live until today. /
  合并到 main 就会部署。main 上测试通过后，GitHub Actions 用一把只能在服务器上运行 `deploy/receive.sh` 的密钥把这个提交发过去，
  安装并重启，8 秒后机器人没在运行就换回之前的代码。问答文件仍然要手动 `import-qa`，改了的话这次运行会留提示。`push.sh` 现在不接受
  不是 `origin/main` 的仓库：服务器一直跑着 11 月 11 日一台电脑上的副本，所以 #86 到 #95 合并了却直到今天才上线。

### Fixed / 修复
- **A short Monash Hub link when the bot can't answer.** The reply links the Hub homepage instead of a search URL
  with the whole question encoded in it, which turned a Chinese question into a long line of `%E4…`. The 马莫百科
  archive link and forwarding are unchanged, on the 公众号, in private chats and in groups. This was live on the server
  since 11 November from an uncommitted change and is now in `main`. /
  答不上来时附一个短的 Monash Hub 链接。回复里改成 Hub 首页，不再是把整句问题编码进去的搜索网址（中文问题会变成一长串 `%E4…`）。
  马莫百科往期文章入口和转给作者的流程不变，公众号、私聊和群聊都一样。这个改动 11 月 11 日起就在服务器上，当时没有提交，现在补进 `main`。
- **A campus or who is asking no longer decides the topic.** "马来西亚校区怎么打印" on Monash Hub's Ask panel got the
  Student Pass answer: 马来西亚 is five tokens (the word and its bigrams) against one for 打印, so the campus pulled the
  question to the pairs that mention it most. Now a question that names a campus (马来西亚校区, 马校, Monash Malaysia,
  澳洲校区…), a kind of student (国际生, 中国学生, 本地生, 马来西亚学生), 新生 or 学长 is matched on what is left once those
  words are taken out of both sides. A pair taught only for the other campus or kind of student is left out, and one
  for the same kind of student wins a tie, so "马来西亚校区本地生MPU" still gets the local MPU answer. Only a question that
  is nothing but those words ("马来西亚校区在哪里") is matched as it stands. A clause-final 呀, 啊, 呢, 急 or 在线等 is
  dropped too: jieba glued 怎么交呀 into 交呀. With every phrasing in `qa/` prefixed or followed by such words
  (19,446 questions), about 3,500 found another pair before and 40 do now: two phrasings that differ without any
  prefix too (the 没有 case is offered as a guess in `brain.py`) and contradictory ones like "我是国际生本地生MPU". /
  校区和提问人的身份不再决定问题的主题。在 Monash Hub 提问面板问「马来西亚校区怎么打印」得到的是学生签证的回答：马来西亚一个词加上它的
  二字组合有五个词元，打印只有一个，校区把问题拉到了提到它最多的问答上。现在问题里有校区（马来西亚校区、马校、Monash Malaysia、
  澳洲校区等）、学生类别（国际生、中国学生、本地生、马来西亚学生）、新生或学长时，两边都去掉这些词再匹配。只适用于另一个校区或另一类
  学生的问答不参与，同一类学生的问答在平分时胜出，所以「马来西亚校区本地生MPU」仍然得到本地生 MPU 的回答。只有整句都是这些词的问题
  （「马来西亚校区在哪里」）才按原句匹配。句末的呀、啊、呢、急、在线等也去掉了：jieba 会把「怎么交呀」切成「交呀」。把 `qa/` 里每个问法
  前后加上这类词（19,446 个问题）测试，以前约 3,500 个找到别的问答，现在是 40 个：两个本来不加词也会这样的问法（「没有」那种
  在 `brain.py` 里会当作猜测），以及「我是国际生本地生MPU」这种自相矛盾的问法。

## 2026-11-17

### Added / 新增
- **"进群" in a private chat waits for the owner.** Someone who asks to join the group in a private chat with
  MonashGuide is already talking to the account that invites, so they get "请稍等，Waldo 看到后会邀请你进群～" instead of
  the 公众号 answer that tells them to add MonashGuide, and the owner gets one note a day per person saying who to
  invite. On the 公众号 and in groups nothing changed. /
  私聊里说「进群」改成等作者拉。在 MonashGuide 私聊里要进群的人已经在和拉人的账号说话了，所以回「请稍等，Waldo 看到后会邀请你进群～」，
  不再回公众号那段让人加好友的话；作者会收到一条提醒说要拉谁，同一个人一天只提醒一次。公众号和群里不变。
- **The owner can just say it.** A plain message from the owner is read as knowledge, with no command: `问题？答案`, a
  first line followed by the answer, `标题：内容`, or one full statement (its first clause becomes the phrasing). The
  bot replies with what it stored. When a pair about the same thing exists it asks for one digit: replace the answer,
  add to it, or keep both. A line that repeats a waiting question and says more than it is sent as that question's
  answer; a short line ("可以") asks which waiting question it answers first, so nothing reaches an asker on a guess.
  `撤销` takes back the last pair stored or changed this way, and `记 一句话` forces a line that reads like a question.
  A question from the owner is still answered, as before. /
  作者直接说就行。作者不带命令发来的一句话会被当成知识：「问题？答案」、第一行是问题后面是答案、「标题：内容」，或者一句完整的陈述
  （第一个分句当问法）。机器人会回它记下了什么。和已有问答是同一件事时，回一个数字选择替换答案、接在后面还是另存。
  重复了某条待答并且说得更多的，直接作为那条的回答发出；很短的一句（“可以”）会先问是回答哪条，不会凭猜测发给提问人。
  「撤销」收回刚才这样记下或改过的那条，「记 一句话」强制记下被当成提问的句子。作者自己发的问句照旧只是回答。
- **Skip many at once.** `忽略 12 13 14`, `忽略 12-20`, `忽略 全部` (or `忽略全部`), with no limit, and quoting a note with
  `跳过` skips that one. / 一次忽略多条：`忽略 12 13 14`、`忽略 12-20`、`忽略 全部`，没有上限；引用待答通知说「跳过」也可以。
- **23 answers for parents and applicants** in `qa/parents-topics.json`, written from the Monash Hub parents page
  (entry scores, IELTS, MUFY and Diploma, scholarships, transfer and exchange, fees and service tax, visa and living
  costs, accommodation, health, insurance, security, the testamur, 学历认证, rankings, what parents may be told). Each
  answer ends with the official link. On the 109 common questions, with these and no Monash Hub, the bot answers 63
  instead of 40. Import it on the server to use it (docs/OPERATIONS.md). /
  `qa/parents-topics.json` 新增 23 组给家长和申请人的问答，内容全部出自 Monash Hub 家长页，每个答案附官方链接。
  在 109 个常见问题上（不算 Monash Hub 能答的），答得上的从 40 个变成 63 个。要在服务器上导入后才生效（见运维手册）。

- **Electives go to Monash Hub.** `qa/hub-topics.json`: asked about electives, units with no final exam, units with no
  prerequisite, or what is taught in a semester, the bot answers with the Monash Hub electives page and the unit list
  with that filter already set (Malaysia campus, with a note on switching). It names no unit as easy and says what
  "not listed" means. Five such questions joined `eval/common-questions.txt`. Import on the server to use it. /
  选修课的问题带去 Monash Hub。`qa/hub-topics.json`：问选修课、没有期末考试的课、没有先修课的课、某学期开什么课时，
  机器人给出 Monash Hub 的找选修课页面和已经筛好条件的课程列表（马来西亚校区，并说明怎么换校区）。不说哪门课好过，
  并写明“没列出”的含义。`eval/common-questions.txt` 加了五个这类问题。要在服务器上导入后才生效。

### Fixed / 修复
- **A question taught word for word no longer loses to a tie.** 没有 is a stopword, so "没有高考成绩可以申请吗" scored
  1.0 against a pair taught as "高考成绩可以申请吗" too, and the tie turned a sure answer into "你问的是不是…" about
  the wrong pair. The pair that has the exact phrasing now leads. And when a question differs from a near-identical
  phrasing only by a 没有 or 不用, that pair is offered as a guess instead of given as the answer. /
  逐字教过的问法不会再因为并列而答错。“没有”是停用词，所以“没有高考成绩可以申请吗”和另一组的问法“高考成绩可以申请吗”
  同样得 1.0 分，并列之后变成了“你问的是不是…”，而且猜的是相反的那组。现在逐字相同的那组优先。
  问题和某个问法几乎一样、只差一个“没有”或“不用”时，那组只作为猜测给出，不直接当答案。
- `tests/test_qa_seeds.py`: no phrasing in `qa/` may belong to two pairs, and every phrasing must find its own pair. /
  新测试保证 `qa/` 里的问法不重复，并且每个问法都能命中自己那组问答。

- **`python -m wxbot coverage`.** Asks the bot the 109 questions in `eval/common-questions.txt` (what students and
  parents send, by topic: applying, fees, visa, arrival, units, transfer and exchange, living, systems) and reports
  how many it answers per topic, then lists the ones that would be forwarded to the owner, the ones it only guesses
  at, and any the screen holds back. Nothing is written to the knowledge base, the log or the pending list. `--rag`
  also tries the RAG answer; `--file` takes another list. A test checks that none of the 109 is held back by
  `wxbot/triage.py`. /
  新命令 `python -m wxbot coverage`：把 `eval/common-questions.txt` 里的 109 个问题（同学和家长常问的，按申请、费用、签证、报到、
  选课学业、转学交换、住宿生活、系统账号分类）逐个问一遍机器人，报告每类答上了几个，再列出会转给作者的、只能猜的、被筛选拦下的。
  不写知识库、日志和待答。`--rag` 同时试 RAG 回答，`--file` 换一份清单。有测试保证这 109 个问题都不会被 `wxbot/triage.py` 拦下。
## 2026-11-16

### Changed / 改动
- **Only real questions reach the owner.** Every miss used to become a 待答 note, including small talk, noise,
  swearing, adverts, "有人吗" and "怎么办" with nothing else. `wxbot/triage.py` now checks a message before the
  knowledge base (noise, swearing, small talk, adverts, chasing, requests to do graded work) and again after a miss
  (too vague to act on, general chatbot requests, remarks that ask nothing). Those get a short reply and no note.
  Messages that name a unit or mention study or life at Monash are forwarded as before, and a taught Q&A still wins
  over the screen. `未命中` lists what was held back. `WXBOT_SCREEN=0` turns it off. /
  只有真问题才转给作者。以前所有答不上来的消息都会变成待答通知，包括闲聊、乱码、骂人、广告、“有人吗”和只有一句的“怎么办”。
  现在 `wxbot/triage.py` 在查知识库之前先筛一次（乱码、骂人、闲聊、广告、催回复、代做作业），答不上来之后再筛一次
  （太模糊、通用聊天请求、没有提问的陈述）。这些只回一句短话，不发通知。提到课程代码或者跟 Monash 读书、生活有关的照常转发，
  作者教过的问答优先于筛选。「未命中」会列出被拦下的。`WXBOT_SCREEN=0` 可以关掉。
- **Chasing does not send a second note.** "有人吗" or "可以吗" after a forwarded question gets "已经转给 Waldo 了"
  instead of another note. A short line sent before the note has gone out still joins the question. /
  催回复不再多发一条通知。问题转出去之后再发“有人吗”“可以吗”，只回“已经转给 Waldo 了”。通知发出之前补的短句仍然并进同一个问题。
- **A daily limit per person.** One person can have 5 questions forwarded in 24 hours (`WXBOT_PENDING_DAILY`);
  after that they are asked to wait and pointed to Monash Hub. /
  每人每天的转发上限。同一个人 24 小时内最多转 5 个问题（`WXBOT_PENDING_DAILY`），超过后请对方等回复并先去 Monash Hub 搜。

## 2026-11-03

- Start alert cooldown only after delivery succeeds; suppress in-flight duplicates and retry subsequent matching events after 60 seconds on failure. Forward fixed summaries rather than raw logs, and fall back when ClawBot has no reachable admins.
- 告警成功发送后才进入冷却，抑制发送中的重复项，失败后 60 秒可由下一条同类日志重试；只发送固定摘要，没有可达 ClawBot 管理员时使用既有兜底。

## 2026-10-29

### Added / 新增
- **Monash Hub's Ask panel answers through the bot.** `POST /web/ask` (`wxbot/web.py`) runs the same answer as the
  公众号 (taught Q&A, Monash Hub, 马莫百科 articles, RAG quotes) for the "提问" panel on monashhub.secureview.tech,
  behind a bearer token in `WXBOT_WEB_SECRET`. The 「回复人工」 line and the link back to Monash Hub are left off. A
  question it cannot answer is not forwarded to the owner; the website asks the visitor to send it to the 公众号.
  Visitors are logged under a hash. Setup in docs/OPERATIONS.md §5c. /
  Monash Hub 网页右下角的“提问”现在通过机器人回答。新增 `POST /web/ask`（`wxbot/web.py`），走和公众号一样的回答流程
  （已教问答、Monash Hub、马莫百科文章、RAG 引用），用 `WXBOT_WEB_SECRET` 做 Bearer 验证。网页上去掉「回复人工」和指回
  Monash Hub 的那一行。答不上来的问题不会从网页转给作者，网页会请访客去公众号发问。访客 ID 只以哈希记录。配置见运维手册 §5c。

## 2026-10-28

### Changed / 改动
- **Printing and Network account answers follow the posters by the library printers.** Three posters on the wall
  by the level 1 printers cover activating the Network account (default password Welcome2026!), resetting its
  password and topping up print credit. The answers now give the login page both QR codes open
  (mumsspr.monash.edu.my/Home/Login), the STUDENT\username format, Forgot your password?, the payment methods the
  top-up poster lists (ShopeePay instead of GrabPay) and Canon's address for credit that did not arrive or refunds.
  The Network account answer no longer says the first password is only given at orientation. /
  打印和 Network 账号的回答按图书馆 1 楼打印机旁墙上的三张海报更新：激活 Network 账号（默认密码 Welcome2026!）、
  重置密码、打印充值。现在会给出两个二维码进的登录页（mumsspr.monash.edu.my/Home/Login）、STUDENT\用户名的写法、
  Forgot your password? 重置方法、充值海报上的付款方式（ShopeePay，不是 GrabPay），以及充值没到账或退款找 Canon
  的邮箱。Network 账号那条不再说初始密码只在迎新日现场给。

### Fixed / 修复
- **"接下来有哪些假期" gets the Hub's holiday dates.** It had no when-word, so it went to the RAG answer, which
  quoted the taught "这学期什么时候放假" (go read Principal Dates). Holiday questions that ask for a list (哪些, 什么,
  接下来, 下一个, 最近…) now count as date questions, and every holiday question asks the Hub before the taught
  answers, so the reply lists the days and links monashhub.secureview.tech/dates. Other date questions ("期末考试什么时候")
  keep the taught answer first. /
  "接下来有哪些假期"现在会列出 Hub 的放假日期。原来这句没有问时间的词，走到了 RAG，只引用了已教的"这学期什么时候放假"
  （让人自己去看 Principal Dates）。现在问假期列表（哪些、什么、接下来、下一个、最近等）也算日期问题，所有假期问题都先查 Hub
  再看已教问答，回复里列出日期并附 monashhub.secureview.tech/dates。其他日期问题（"期末考试什么时候"）仍然先用已教答案。
- **Questions about a named holiday get its date.** "圣诞节放假吗", "圣诞节上课吗" and "圣诞假期" had no when-word, so
  they never reached the Hub's key dates and went to the owner unanswered; "圣诞节什么时候放假" was caught by the taught
  "什么时候放假", which only names the Principal Dates page. A question that names a holiday (Christmas, Deepavali,
  CNY and the rest of the Hub's list) together with 放假/上课/休息/关门 or a when-word now lists that holiday only,
  before the taught answers, with the Chinese name the Hub's /dates page uses. When the Hub has no such upcoming
  holiday the question goes on as before. /
  问具体节日的放假问题现在能答了。"圣诞节放假吗"、"圣诞节上课吗"、"圣诞假期" 这类问法没有"什么时候"等词，不会去查 Monash Hub
  的重要日期，最后转给了作者；"圣诞节什么时候放假" 又被已教的"什么时候放假"接走，只给了 Principal Dates 页面。现在问题里出现
  节日名（圣诞、屠妖节、农历新年等，按 Hub 的节日表）再加上放假、上课、休息、关门或问时间的词，就先查 Hub，只列这个节日，名称用
  Hub /dates 页面的中文。Hub 里没有这个节日时照旧往下走。

## 2026-10-26

### Changed / 改动
- **The new-student overview links the 马莫百科 guide.** Under step 5 the overview now points to the account's own
  guide to arriving, checking in on campus and paying fees, next to the official Let's Begin page. To make room, the
  inline Let's Begin link (it is already at the end) and a few words are gone: with the two Monash Hub lines the bot
  adds, the reply was 2143 bytes and the end was cut off in WeChat; it is now about 1990. Import with `--replace`. /
  新生总览加上马莫百科的新生入境报到指南：第 5 步下面附推文链接，和官网 Let's Begin 一起给。原来加上机器人自动附的两行 Monash Hub
  链接，整条回复 2143 字节，超过微信上限，结尾会被截掉；去掉正文里重复的官网链接、精简几处措辞后约 1990 字节。线上用
  `import-qa --replace` 换答案。

### Added / 新增
- **New-student flow for Monash Malaysia.** Six taught Q&A pairs from the official Let's Begin pages: the whole
  order for an international student (accept the offer, student pass, eVAL and IT account, arriving, medical screening
  and passport, WES, M-Pass and Allocate+, the Network account, the first weeks), then the student pass application,
  the post-arrival medical screening, the free airport pickup, the Monash IT and Network accounts, and the compulsory
  modules. Dates on those pages are for one intake only and are left out. When to arrive follows Waldo: Let's Begin says
  by the Friday before O-Week or defer, but arriving later is possible and the latest date differs by school, so the
  answer says to arrive before O-Week if possible and confirm with Admissions or ISP. 「新生报到流程」「新生入学要做什么」 move from
  the arrival-day pair to the new overview; that pair still answers 「怎么报到」「到学校先做什么」. Import `qa/mamo-topics.json`
  again, and on the live bot remove the two moved phrasings from the arrival-day pair with `不问`. / 新增马莫新生流程问答：
  按 Let's Begin 官网页写了 6 条：国际生从接受 offer 到开学头几周的完整顺序，以及新生签证申请、入境体检和交护照、免费接机、
  Monash IT 账号和 Network 账号、必修模块。官网页上的日期只适用某一期入学，没写进去。抵达时间按 Waldo 的说明写：一般迎新周前到，晚到要向 Admissions 或 ISP 确认所在学院的最晚报到时间。「新生报到流程」「新生入学要做什么」两个问法从
  到校当天那条挪到新的总览条，问「怎么报到」「到学校先做什么」仍答原来那条。线上要重新导入 `qa/mamo-topics.json`，并用 `不问`
  把原来那条的两个问法去掉。
- **Key dates from Monash Hub.** A question asking when something happens ("WES什么时候开放", "allocate什么时候截止",
  "考试周什么时候", "马莫重要日期") gets the upcoming dates from Monash Hub's `/key-dates`, which reads them from the
  official date pages (Allocate+, WES re-enrolment, census, final assessments, public holidays) on every refresh. Only
  the kinds the question asks about are listed, at most six, with the official pages they came from and a link to the
  Hub's /dates. The campus is Malaysia unless the question names Australia. A taught Q&A still answers first, and a
  question with a unit code is left to the Handbook. / 问日期直接给官网日期：问「WES什么时候开放」「allocate什么时候截止」
  「考试周什么时候」「马莫重要日期」这类问题，机器人从 Monash Hub 的 `/key-dates` 取接下来的日期。这些日期是 Hub 每次刷新时从官网日期页面
  （Allocate+、WES 续注册、census、期末考核、公共假期）读出来的。只列问到的那一类，最多六条，附官网原文链接和 Hub 的 /dates。默认马来西亚校区，
  问题里写了澳洲才给澳洲。作者教过的问答仍然优先，带课程代码的问题照旧交给 Handbook。

### Changed / 修改
- **Printing, step by step.** The printing Q&A had one sentence (go to library Level 1), and because a taught answer
  drops the quotes from guides, the ITS printing page never reached the reply. It now follows that page and its PDF
  guides in order: top up, register the student card the first time, send a job (school PC, own computer through
  uniFLOW web print, phone app), release it with Secure Print, prices in RM, where the printers are. It links the Hub
  page at #first-time-login and keeps Waldo's note about the QR code on the Level 1 wall. Eleven more phrasings
  (图书馆打印机怎么用, 打印多少钱, 手机怎么打印 and so on). Import `qa/mamo-topics.json` again. / 打印回答改成分步骤：原来只有一句
  「图书馆一楼」，有教过的问答时程序会去掉官网摘句，所以 ITS 打印页一直没进回答。现在按 ITS 打印页和里面的 PDF 指引依次写：充值、
  第一次注册学生卡、发打印（学校电脑、自己电脑用 uniFLOW 网页打印、手机应用）、Secure Print 取件、价格（RM）、打印机位置，附 Hub
  页面 #first-time-login 的链接，并保留 Waldo 写的一楼墙上二维码说明。新增 11 个问法（图书馆打印机怎么用、打印多少钱、手机怎么打印等）。
  线上要重新导入 `qa/mamo-topics.json`。

### Added / 新增
- **Waldo's answers to four missed questions.** A driving school (马莫百科 recommends none), how many level 2 units
  (no cap), breakfast (stalls on campus), and the group: once a group has 200 members its QR code stops working, so
  add MonashGuide and be invited. The group pair was taught on the live bot only; it is now in the file with its real
  questions as phrasings. GWP is left to Waldo. "level 2" is read as one word, so 「level 1 的课最多几门」 no longer looks
  like the level 2 question. Import with `import-qa --replace` (every other pair in the file matches the live bot). /
  按 Waldo 的回答教了四个答不上的问题：驾校（马莫百科没有推荐）、level 2 能修几门（没有上限）、早餐（学校里有档口）、进群（群满 200 人后
  扫码进不了，加 MonashGuide 邀请进群）。进群原来只在线上教过，现在写进文件，并把同学真实问过的说法加成问法。GWP 仍转给 Waldo。
  「level 2」当成一个词，问 level 1 不会再像在问 level 2。用 `import-qa --replace` 导入（文件里其他问答和线上一致）。

### Fixed / 修复
- **A question about level 1 no longer gets the level 2 answer as a guess.** 「level 1 的课最多几门」 got 「你问的是不是
  level 2…」 with "no cap", which a student could take as the rule for level 1. A taught phrasing that names a level or
  a unit code (level 2, MPU3143) is now skipped for a question that names a different one. This holds for the whole
  pair, so a phrasing taught live without the level (「二年级的课最多选几门」) is skipped too. No import needed. /
  问 level 1 不再被猜成 level 2：之前「level 1 的课最多几门」会回「你问的是不是 level 2…没有数量上限」，容易被当成 level 1 的规定。
  问答的任一问法写了 level 或课程代码，和问题里写的不一样时，这条问答的所有问法都不拿来匹配（线上加的「二年级的课最多选几门」也算）。只要部署代码，不用导入问答。
- **Hub lines give way to the answer.** On the live bot 「怎么转专业」 still came to 2020 bytes: the test had given
  every official link the same Hub page, so it counted one Hub line where the reply gets one per page. A Monash Hub
  line is now added only while the reply stays within one WeChat message; the answer, its official links and the
  「人工」 line always go out whole. The test gives each link its own page and checks the answer is not cut. / Hub
  链接行让位给答案：线上「怎么转专业」还是 2020 字节，原来的测试给每个官网链接同一个 Hub 页面，只算了一行。现在只在不超过一条微信消息时
  才加 Monash Hub 链接行，答案、官网链接和「人工」那行一定完整发出。测试改成每个链接各一页，并检查答案没被截。
- **Every reply fits one WeChat message.** A test now counts every taught answer as it can go out at its longest
  (asked with a weak match, with its link and a Monash Hub line under every official link) against the 2000-byte cap.
  The course-transfer answer was 2069 and is shortened. Quote answers leave out their last quotes rather than have
  WeChat cut one mid-sentence, and a weak match leaves out the related articles when both do not fit. / 每条回复都不超过
  微信一条消息：新测试把每条问答按最长的发法（「你问的是不是…」、附链接、每个官网链接下都加 Monash Hub 一行）算字节，上限 2000。
  转专业那条原来 2069 字节，已精简。摘原文的回答放不下时去掉最后几句，不让微信从句子中间截断；弱匹配放不下时不附相关文章。
- **The index keeps up with the Hub's translations.** A Hub page was fetched again only when its English changed, but
  the Hub translates a page after its English, so 896 of 2712 indexed pages held much less Chinese than the Hub now has
  (the printing page: 280 characters). A page is now fetched again when its translation changes (the Hub's
  `translation.updated`, once the Hub sends it) and in any case once a week. Run `index --full` once after deploying. /
  索引跟上 Hub 的新译文：原来 Hub 页面只有英文变了才重取，但 Hub 是先有英文、后补中文，所以 2712 页里有 896 页的中文比 Hub 现在少很多
  （打印页只有 280 字）。现在译文更新（Hub 发出 `translation.updated` 之后）就重取，另外每周全部重取一次。部署后跑一次 `index --full`。
- **One Hub line per page.** A reply that links a part of a Hub page (`#first-time-login`) no longer gets a second
  「Monash Hub 中文全文」 line for the same page. / 回答里已经有 Hub 页面某一节的链接时，不再为同一页另加一行「Monash Hub 中文全文」。

## 2026-10-25

### Changed / 修改
- **No guess when the model fails.** When Groq's free tier answered 429, the RAG step errored and the bot sent the
  rules' weak guess, such as "你问的是不是…" for "马莫和诺丁汉哪个好" and unrelated official pages for "计算机专业毕业起薪多少".
  Now a weak Q&A match, or only the Hub's loosely related pages, goes to the owner whenever the model gives no checked
  answer (error, timeout, no quote, or no passage close enough to ask it). An article or the Hub's FAQ is still sent. /
  模型出错时不再瞎猜：Groq 免费额度返回 429 时，RAG 出错，机器人就发规则的弱匹配，比如「马莫和诺丁汉哪个好」回「你问的是不是…」，「计算机专业毕业起薪多少」回一串不相关的官方页面。现在只要模型没给出核对过的答案（出错、超时、没摘到句子、或者没有够近的资料可问），弱匹配的问答和只有相关官方页面的答案都转给作者。公众号文章和 Hub FAQ 的答案照常发。

### Added / 新增
- **Cancelling the Student Pass, on its own.** "毕业要销签吗" reached the graduation Q&A, where the steps were in the
  fourth paragraph. They are now their own Q&A, with the same text. "学生签证要注销吗" and "销签" now get a list by case
  (graduating, exchange, leaving or transferring, intermission, changing degree), each line from an existing Q&A and
  naming it. The graduation Q&A keeps its text. / 销签单独成一条：「毕业要销签吗」以前命中毕业问答，怎么销签写在第 4 段。现在单独一条，内容原样。「学生签证要注销吗」「销签」按情况列出（毕业、交换、退学或转学、休学、转专业），每行都来自已有问答并写明去问哪条。毕业问答原文不变。
- **Choosing units for a year, and the visa during exchange**, in the owner's words. "莫纳什的选课是一学期一学期的选吗"
  got an Australian summer-semester sentence: WES usually needs the whole year (4 units in each semester) before it
  submits, changes are possible until Friday of Week 2, and S1 comes first because class times are chosen before the
  semester. "交换需要消签吗" went to the owner: students coming back to Malaysia should renew and keep the Student Pass,
  and the destination's visa is separate. "毕业要销签吗" and "学生签证要注销吗" now reach the graduation Q&A, which says
  how to cancel the Student Pass (the last one used to match the part-time work Q&A). / 按作者的话新增两条问答：「莫纳什的选课是一学期一学期的选吗」以前摘的是澳洲夏季学期的一句，现在答 WES 一般要先选满一整年（两个学期各 4 门）才能提交，第 2 周周五前能自己调整，先定 S1 的课，因为开学前要选上课时间。「交换需要消签吗」以前转给作者，现在答交换后还回马莫读的建议续签保留 Student Pass，目的地签证另外申请。「毕业要销签吗」「学生签证要注销吗」现在命中毕业问答里注销 Student Pass 的说明（后者以前会匹配到打工问答）。
- **Several messages the bot cannot answer reach the owner as one note.** On 2026-10-24 a student's question in
  three short messages became three 待答 notes, and the owner had to piece them together. The note now waits until
  the asker has sent nothing for 90 seconds (`WXBOT_PENDING_QUIET_S`) and has every line the bot could not answer,
  plus what else they asked then (a line the bot did answer, like "然后现在他要我交学费", is context). The asker is told
  "已经转给 Waldo" once. A miss within 30 minutes (`WXBOT_PENDING_MERGE_S`) while the question is open joins it, and
  the owner gets it as a supplement. `答 N` on several lines replies but does not store a Q&A, since the lines are not
  one phrasing. Old databases get the new columns on start, and their open questions are not sent again. / 答不上来的几句合成一条转给作者：10-24 有同学把一个问题分三句发，作者收到三条待答，要自己拼起来。现在待答通知会等提问人 90 秒（`WXBOT_PENDING_QUIET_S`）没再发新的，再把机器人答不上来的几句合成一条发，附上同一时间问过、机器人答了的话（比如「然后现在他要我交学费」）当前后文。提问人只收到一次「已经转给 Waldo」。问题还没处理、30 分钟内（`WXBOT_PENDING_MERGE_S`）又答不上来的，追加到同一条，作为补充发给作者。几句合起来的用「答 N」回复后不存成问答。旧数据库启动时自动加新字段，已有的待答不会重发。
- **How many units a semester.** "一学期修几门课" fell through to the model, which quoted the underload Q&A with its
  campus label in the middle of the quote. A new Q&A answers first (full time is usually 4 units, 24 credit points a
  semester, 48 a year), then introduces overload and underload in a line each and names the questions that give the
  details; Australia has the same standard load. / 新增“一学期修几门课”问答：之前走模型，摘的是减课问答里带校区标签的一句。新问答先答全日制一般每学期 4 门课、24 学分（一年 48 学分），再各用一行介绍多修（overload）和减课（underload），并告诉学生去问哪条看详细；澳洲校区标准一样。
- **Underload and the visa, for each campus.** "国际学生减课会影响签证吗" reached only the Hub FAQ's vague "可能影响签证".
  The new Q&A gives Malaysia's rule (at least 18 credit points a semester, only in the listed cases, with evidence;
  below 18 is intermission; when no approval is needed) and Australia's (only in compassionate or compelling
  circumstances), and how to apply in Malaysia from the SORS form's own notes (the Underload Application link, email
  the International Student Pass Office first, by Friday of Week 2, scholarship and loan checks). A new overload Q&A
  gives the form's conditions (48 credit points in two consecutive semesters, a 60% credit average), at most one
  extra unit, the SORS link and the Week 2 deadline. / 减课和签证分校区写：“国际学生减课会影响签证吗”之前只摘到 Hub FAQ 一句“可能影响签证”。新问答写马莫规定（每学期最少 18 学分，只限几种情况；低于 18 学分要休学；哪些情况不用申请）、按 SORS 表格说明写的申请方法（Underload Application 链接、提交前先发邮件问 ISP、开学第 2 周周五前、奖学金和贷款要先问），和澳洲规定（只有特殊情况才能减课）。新增多修课（overload）问答：条件（连续两学期修满 48 学分、平均分 60% 以上）、最多加 1 门、SORS 链接和第 2 周截止。
- **Rules that differ by country are given for each campus, labelled.** The owner (2026-10-25): the student visa,
  medical insurance and the like are not the same in Malaysia and Australia, so an answer must say which is which.
  - "休学会影响学生签证吗" was answered with the Hub FAQ's "休学会改变你的 CoE"; CoE is part of the Australian student
    visa. A new Q&A follows the Malaysia "During Your Studies" page (at most two semesters or one year; medical
    intermission can stay with a valid Student Pass, any other must cancel it and leave; coming back needs a new eVAL
    through ISP) and adds the Australian rule (only in compassionate or compelling circumstances; it affects the CoE).
  - Renewal, an expired visa, insurance and withdrawing a unit now give 【马来西亚校区】 and 【澳洲校区】 separately: the
    Australian visa (subclass 500) is applied for again, not renewed; Australia uses OSHC (Allianz), not Generali; an
    underload in Malaysia is at least 18 credit points with approval. Attendance and visa lines that are Malaysia
    rules now say 马莫.
  - New Q&As for part-time work (Malaysia: breaks over 7 days, 20 hours a week, listed jobs, approval through ISP;
    Australia: 48 hours a fortnight) and transferring to another university (Malaysia: cancel the Student Pass;
    Australia: a release unless 12 months studied).
  - RAG no longer leaves out what is about Australia. A sentence from an Australian campus page or with an
    Australia-only term (CoE, OSHC, ESOS, Centrelink, HECS-HELP, FEE-HELP, OS-HELP, "在澳") goes last, under
    "澳洲校区（澳大利亚的规定，马来西亚校区不一定一样）：", after the Malaysia and every-campus ones. A Malaysia page is
    kept next to the Hub's FAQ (only a taught answer stands alone). Up to 4 quotes instead of 3.
  - "期末考试要带什么" and "考试要带什么" now reach the exam items Q&A.
  - The graduation Q&A adds what the owner had from the graduations office: after finishing, conferral can be
    deferred up to 3 months in the system, and up to 12 months after completion through Monash Connect for needs
    such as a graduate programme; the testamur shows the actual conferral date.
  - The exchange Q&A says GIP (Global Intercampus Program) is now called Semester in Australia (SIA), with its page.
  / 按国家不同的规定分校区写清楚（用户 10-25：学生签证、医疗保险等马莫和澳洲不一样，回答要分开写明）：“休学会影响学生签证吗”之前引用 Hub FAQ 的“休学会改变你的 CoE”，CoE 是澳洲签证的东西。新问答按马莫官网写（最多两个学期或一年；医疗原因休学可留在马来西亚但 Student Pass 要有效，其他原因要注销离境；回来要通过 ISP 重新申请 eVAL），并附澳洲规定。续签、签证过期、保险、退课改成【马来西亚校区】【澳洲校区】分开写；出勤和签证相关的马莫规定写明“马莫”。新增打工和转学两条问答，两个校区分开写。RAG 不再删澳洲的内容，而是放在最后，标“澳洲校区”；Hub FAQ 旁边保留马来西亚官网的句子；最多摘 4 句。“期末考试要带什么”会答考场带什么。毕业问答补上学位授予延期（毕业事务部门确认：系统里最多延 3 个月，特殊需要经 Monash Connect 最长到课程完成后 12 个月，证书显示实际授予日期）。交换问答写明 GIP 现在官网叫 Semester in Australia（SIA）。

- **Seven Q&As for questions the eighth evaluation round missed**, written from the official Monash Malaysia pages:
  international student medical insurance (Generali, MiCare, how to claim), where to find semester breaks (Principal
  Dates), withdrawing from a unit (census date, WD-LATE / WD-FAIL, the SORS form), what to bring into an on-campus
  eExam, unpaid fees and encumbrance, the free Sunway shuttle bus, and PTPTN (Malaysian citizens only). "怎么退课" moves
  from the enrolment Q&A to the new one; "校车", "shuttle bus" and "穿梭巴士" move from the transport Q&A to the
  shuttle one. "作业交完要注意什么" and "student pass什么时候可以续" are new phrasings of the submission and renewal Q&As.
  / 第八轮评测没答上的问题加了 7 条问答，都按马莫官网原文写：国际生医疗保险（Generali、MiCare、怎么理赔）、放假时间在哪查（Principal Dates）、退课（census date、WD-LATE / WD-FAIL、SORS 表格）、校内 eExam 要带什么、欠费和 encumbrance、Sunway 免费穿梭巴士、PTPTN（只有马来西亚公民能申请）。“怎么退课”从选课问答移到新的退课问答，“校车”“shuttle bus”“穿梭巴士”从交通问答移到校车问答。“作业交完要注意什么”和“student pass什么时候可以续”加成交作业和续签问答的问法。

### Fixed / 修复
- **Degrees ignored the Handbook year.** "C2001 2026年要学什么" got the 2027 Handbook card, and so did every degree
  while `WXBOT_HUB_YEAR` pins 2026 for units. Degrees now use the same year as units; a year that does not list the
  degree falls back to the Hub's default year and says which year was asked for. / 专业不看 Handbook 年份：「C2001 2026年要学什么」回的是 2027 版，`WXBOT_HUB_YEAR` 设成 2026 时课程按 2026 答，专业却一律是 2027 版。现在专业和课程用同一个年份；那一年没有这个专业时，改用 Hub 默认年份，并说明问的那年没有。
- **Degree codes that look like a year.** Since the Handbook year could be typed in the question (#36, 2026-10-24),
  the digits of B2026 or M2018 were read as the year 2026 or 2018, the degree was lost, and "B2026要学什么课" and
  "m2018属于哪个faculty" went to the owner (they were answered on 2026-10-07 and 2026-10-23). Degree codes are now kept
  like unit codes. Found by the evaluation on 50 real questions. / 专业代码被当成年份：#36（10-24，可以在问题里写 Handbook
  年份）之后，B2026、M2018 里的数字被当成 2026 年、2018 年去掉，专业就查不到了，「B2026要学什么课」「m2018属于哪个faculty」转给了作者（10-07 和 10-23 还能答）。现在专业代码和课程代码一样先保留。用 50 道真实问题评测时发现。
- **RAG kept dropping right sentences.** Found in the eighth evaluation round:
  - A sentence naming a past year was dropped even when the rule still runs ("2025 年 3 月 1 日起…过渡期到 2026 年
    12 月 31 日" for the hurdle question). Now it is dropped only when all of its years are past.
  - "在澳洲以外的校区（比如马来西亚）" was dropped as an Australia sentence. "澳洲以外" and "outside Australia" no
    longer count.
  - The expired-visa Q&A answered "休学会影响学生签证吗" because of its short phrasing "学生签证过期了". That phrasing
    is gone and "Student Pass过期了" is now "Student Pass过期了怎么办".
  / RAG 误删了对的句子（第八轮评测发现）：写了往年年份的句子即使规则还在生效也被删（hurdle 问题里的“2025 年 3 月 1 日起…过渡期到 2026 年 12 月 31 日”），现在只有句子里的年份全是往年才删；“在澳洲以外的校区（比如马来西亚）”被当成澳洲的句子删了，现在“澳洲以外”和“outside Australia”不算。签证过期的问答因为短问法“学生签证过期了”把“休学会影响学生签证吗”也答成了签证过期，去掉了这个问法，“Student Pass过期了”改成“Student Pass过期了怎么办”。

## 2026-10-24

### Changed / 修改
- **A unit's teach-out notice is the Malaysia campus one.** The Hub's notice has one entry per faculty page, each
  marked `applies_to`. The bot showed the first one, so FIT2004 got the Australian IT page's entry and link ("BCS, BSE")
  instead of the Malaysia page's ("BCS, BCS in DS, BCS in AI, BSE"). It now shows the entries for `WXBOT_HUB_CAMPUS`
  with their own link; a change only the Australian page lists (FIT1049) is shown and labelled as such.
  / 课程的停开通知改用马来西亚校区的：Hub 的通知按学院页面分条，每条标了 `applies_to`。机器人之前只拿第一条，所以 FIT2004 显示的是澳洲 IT 学院页面的内容和链接（BCS, BSE），不是马来西亚页面的（BCS, BCS in DS, BCS in AI, BSE）。现在只显示 `WXBOT_HUB_CAMPUS` 校区的条目和对应链接；只有澳洲页面写了的变动（如 FIT1049）照样显示，但会注明。
- **Monash Hub ranks Malaysia pages first.** Every `/ask` call now sends `"campus": "malaysia"` (Monash Hub #209), so a
  Malaysia page beats an Australian one on the same topic ("转专业" found the Australian internal-transfer page).
  `WXBOT_HUB_CAMPUS` changes it; empty sends nothing. Deploy after the Hub's #209 is live.
  / Monash Hub 优先给马来西亚校区的页面：每次调 `/ask` 都带 `"campus": "malaysia"`（Monash Hub #209），同一个话题马来西亚页面排在澳洲页面前面（之前“转专业”找到的是澳洲的页面）。用 `WXBOT_HUB_CAMPUS` 改，留空就不传。要等 Hub 的 #209 上线后再部署。
- **Taught answer for changing course at Monash Malaysia.** Asked "转专业是符合转的要求就可以还是择优录取啊", the
  RAG answer quoted the Australian internal-transfer page: the Malaysia page is in the index but its Chinese text says
  "转学位课程", never "转专业". The new Q&A is written from the Malaysia Internal Course Transfer page (eligibility,
  the form, the February 2027 dates, accepting the offer, the new Student Pass) and the IT school's note that selection
  is competitive. The dates are for the February 2027 intake and need updating after it.
  / 新增马莫转专业问答：问“转专业是符合转的要求就可以还是择优录取啊”时，RAG 摘了澳洲校区的转专业页面。马来西亚的页面在索引里，但中文写的是“转学位课程”，没有“转专业”。新问答按马来西亚 Internal Course Transfer 页面（条件、申请表、2027 年 2 月入学的日期、接受 offer、重新办签证）和信息技术学院“转学位是竞争性选拔”的说明写。日期是 2027 年 2 月入学的，过了要更新。线上要重新导入 `qa/mamo-topics.json`。
- **Ask Mira is gone: answers point to MoVA and Monash Connect.** Monash switched Ask Mira off in October 2026. Online
  help is now MoVA (https://www.monash.edu.my/student-services/connect?chatbot=open), and the Student Hub became
  Monash Connect (Building 3, Level 1; Mon–Thu 9am–5pm, Fri 9am–1pm, from Monash's email). The enrolment, timetable,
  attendance, websites, arrival and Monash Connect answers say so, and a new Q&A answers "AskMira用不了 / MoVA是什么".
  The RAG answer no longer quotes a sentence that sends students to Ask Mira, since old articles and some official
  pages still do.
  / Ask Mira 停用，答案改成 MoVA 和 Monash Connect：Monash 2026 年 10 月停用了 Ask Mira，线上咨询改用 MoVA，Student Hub 改名 Monash Connect（3 号楼 1 层；周一到周四 9:00–17:00，周五 9:00–13:00，按学校邮件）。选课、排课、出勤、常用网站、报到和 Monash Connect 几条答案都改了，新增“AskMira用不了 / MoVA是什么”问答。旧推文和部分官网页面还写着 Ask Mira，RAG 不再摘这类句子。线上要 `import-qa --replace`。
- **Taught answers for questions the bot could not answer, and no direct answer when two are as close.** From the
  live log: a WES submission where only some units went through, a make-up class that clashes, public holidays, minor
  and elective, printing, Monash Connect in person, MDAC, opening a bank account, the 2027 Handbook, when and where final
  exams are and an expired student pass, all with Waldo's answers. Moodle and the campus map get more phrasings (作业会发到哪里,
  plenary 在哪). "期末考试" is rare, so "期末考试在哪考" scored 0.80 against "期末考试什么时候" and 0.79 against the
  defer answer. A strong match now answers directly only when the next taught answer is at least `WXBOT_QA_MARGIN`
  (0.03) behind; otherwise it is "你问的是不是…" and the RAG answer is asked. No phrasing in the file and no question
  in `eval/questions.jsonl` changes. An answer Waldo gave from his own experience can have no link.
  / 按线上记录补教没答上的问题，两个答案一样接近时不直接回答：WES 提交后只选上一部分、补课撞课、公共假期、minor 和 elective、打印、Monash Connect 面对面咨询、MDAC、银行开户、2027 Handbook、期末考试时间和地点、学生签证过期，答案都是 Waldo 给的。Moodle 和校园地图加了问法（作业会发到哪里、plenary 在哪）。“期末考试”这个词很少见，“期末考试在哪考”对“期末考试什么时候”得 0.80，对缓考那条得 0.79。现在强匹配要比第二接近的问答高出 `WXBOT_QA_MARGIN`（0.03）才直接回答，否则按“你问的是不是…”处理，并且会问 RAG。问答文件里的问法和 `eval/questions.jsonl` 的问题结果都没变。Waldo 凭经验给的答案可以不带链接。线上要重新导入 `qa/mamo-topics.json`。
- **The RAG answer no longer quotes table rows or past years.** Asked "期末考试什么时候" on 2026-10-24, it sent
  "10 月入学（马来西亚） | OCT-MY-01 | 2025年1月6日 | …": verbatim, but one intake's row from last year with no header.
  A quote with " | " or a year before this one is now left out like other quotes that need their context.
  / RAG 不再摘表格行和往年的句子：2026-10-24 问“期末考试什么时候”，它摘了“10 月入学（马来西亚） | OCT-MY-01 | 2025年1月6日 | …”，字是原文，但只是去年某一批入学的一行，也没有表头。带“ | ”或年份早于今年的句子，现在和其他离开上下文会看错的句子一样不发。
- **Taught answer for deferring a final exam.** The Hub FAQ the RAG answer quoted said deferring a final exam has no
  form of its own; the official defer page links a separate one (forms.monash.edu/deferred-and-rescheduled-assessments).
  The new Q&A is written from that page, its form and the Monash Malaysia exams FAQ. Its phrasings avoid "期末考试",
  which would have pulled in every question about exams. The extension answer now points to it.
  / 新增“期末考试缓考”的问答：RAG 摘到的 Hub FAQ 说期末缓考没有单独的表格，官网缓考页其实链接到单独的表格。答案按官网缓考页、申请表和马莫考试 FAQ 写。问法里没有用“期末考试”，否则会把所有问考试的问题都吸过来。延期那条答案改为指向它，线上要用 `import-qa --replace` 重新导入。
- **Taught answers for being ill with work due, and more ways to ask about resits.** A new Q&A in
  `qa/mamo-topics.json` covers short extensions and special consideration from the official extensions page, its
  documents page and the application form (one form for both; apply by 11.55pm on the due date). The resit Q&A gets
  phrasings such as "挂了一门有补考吗", which the RAG answer could not quote safely, so it went to the owner.
  / 新增“生病交不了作业”的问答：按官网延期页、证明材料页和申请表写短期延期和特殊考虑（两种用同一个表格，截止当天 23:55 前申请）。补考那条加了“挂了一门有补考吗”等问法，这类问题 RAG 摘不出安全的句子，之前会转给作者。线上要重新导入 `qa/mamo-topics.json`。
- **The RAG answer only quotes.** Tried on the live knowledge base, free models answering in their own words added steps
  no passage has ("老师会替你申请特殊考虑") and changed facts ("贴纸剩 14 天或更少时收护照" became a 14-day grace
  period), which the judge did not catch. The model now picks at most 3 sentences from the passages as `[n] sentence`;
  the code checks each one is in the passage it names (spaces ignored) and sends only those, as 「quote」[1] with the
  pages under them and a line saying they are excerpts. Each quote is widened to its whole sentence (马莫百科
  articles break lines mid-sentence), and a sentence that leans on what is around it is not sent: a list item under a
  condition, one ending in "；并且" or "：", one starting with "此流程" or a "不，" with no question in front of it. When taught Q&A or
  the Hub's FAQ answers, guide pages and articles are not mixed in. Australian campus guide pages are used only when no
  Malaysia page is quoted, and marked. The Hub links go under the sources, not between the quotes.
  When no quote can be sent, the question goes to the owner like an unsure one. The cache key includes the prompt, so answers made under the old prompt are not reused.
  / RAG 回答只摘原文：在线上知识库上试答时，免费模型用自己的话回答会补出资料里没有的步骤（“老师会替你申请特殊考虑”），也会改事实（“贴纸剩 14 天或更少时收护照”变成“过期后有 14 天宽限期”），裁判模型没发现。现在模型只能从资料里摘最多 3 句，写成 `[编号] 原句`；程序逐字核对每句是否在它标的那段资料里（忽略空格），只发核对通过的，格式是「原句」[1]，下面列出页面和说明是原文摘录。摘句按所在的整句发出（马莫百科文章会在句子中间换行）；离开上下文会看错的句子不发，比如条件下面的列表项、以“；并且”或“：”结尾的、以“此流程”或前面没有问题的“不，”开头的。已教问答或 Hub FAQ 能回答时，不混入指南页和文章。澳洲校区指南页只在没有马来西亚页面可摘时才用，并会标出来。Monash Hub 链接放在参考来源下面，不再夹在摘句中间。一句都不能发时，和“不确定”一样转给作者。缓存的键包含提示词，旧提示词下的回答不会再用。

### Added / 新增
- **Evaluation set and report.** `eval/questions.jsonl` has 50 questions: 43 the sources answer (taught Q&A asked another
  way, Monash Hub's FAQ and Malaysia guide pages), each with the links that answer it and 1–2 expected points, and 7 that
  nothing answers. `python -m wxbot eval --mode rule|rag [--model M] [--judge] [--gap S]` scores a run: retrieval hit@5, replies
  with the right link, correctness marked by a fixed judge model, unanswerable questions left alone, uncited or unsure
  RAG replies, timeouts, P50/P95 time and the share over 4 s. Runs are kept by name and the report (`docs/EVAL.md`) has
  one row per run; human labels in `eval/labels.jsonl` give the judge's agreement. CI checks the retrieval on the
  repository's own Q&A.
  / 评测集和报告：`eval/questions.jsonl` 有 50 道题，其中 43 道资料里有答案（换种问法的已教问答、Monash Hub 的 FAQ 和马来西亚校区指南页），每道带能回答它的链接和 1–2 个参考要点；另外 7 道哪里都没有答案。`python -m wxbot eval --mode rule|rag [--model M] [--judge] [--gap S]` 给一次运行打分：检索命中@5、回答带正确链接、固定裁判模型打分的正确率、不该答的没乱答、无引用或“不确定”的 RAG 回答、超时、P50/P95 耗时和超过 4 秒的比例。每次运行按名字保存，报告（`docs/EVAL.md`）每次运行一行；`eval/labels.jsonl` 里的人工标注用来算裁判的一致率。CI 用仓库自带的问答检查检索命中率。
- **Optional RAG answer** (`WXBOT_RAG=1`, off by default). When the rules find nothing or only a weak match, and the
  question names no unit or degree, the top 5 chunks go to a free OpenAI-compatible model (default Zhipu `glm-4-flash`;
  Groq works with `WXBOT_LLM_BASE` and `WXBOT_LLM_EXTRA`) with a prompt that allows only those passages, a citation after
  each claim and "这个我不确定" otherwise. Replies with no citation are dropped; when the model says it is unsure, a weak
  rule answer is withheld too and the question goes to the owner;
  good ones list the cited pages with links (two chunks of one page count once). On the 公众号 a question the rules answered waits
  only for what is left of the 4 s; timeouts and errors fall back to the rules, late calls still fill a 7-day cache.
  `ask --rag` tries it with the switch off. The introduction mentions the model only when it is on. Plain aiohttp, no SDK.
  / 可选的 RAG 回答（`WXBOT_RAG=1`，默认关闭）：规则没命中或只有弱命中、问题里也没有课程或学位代码时，把前 5 个片段发给免费的 OpenAI 兼容模型（默认智谱 `glm-4-flash`；用 `WXBOT_LLM_BASE` 和 `WXBOT_LLM_EXTRA` 也能接 Groq），提示词要求只用这些片段、每句结论标引用、没有依据就说“这个我不确定”。没有引用的回答直接丢掉；模型说不确定时，规则的弱匹配答案也不发，问题转给作者；合格的回答列出引用的页面和链接（同一页面的两个片段只列一次）。公众号上，规则已有答案的问题只等 4 秒里剩下的时间；超时和出错都退回规则的答案，晚到的调用照样写进 7 天的缓存。`ask --rag` 可以在开关关着时试用。只有打开时介绍里才提到大模型。直接用 aiohttp，不装 SDK。
- **Chunk index and hybrid search, the first step of an optional RAG mode.** `python -m wxbot index` cuts taught Q&A,
  马莫百科 articles and Monash Hub's Chinese guide pages and FAQ into passages of up to 500 characters (title in front,
  80 characters of overlap) in a new `chunk` table; `python -m wxbot search 问题` prints the top 5. Search merges the
  Q&A matcher's word overlap with a local vector model (`BAAI/bge-small-zh-v1.5` on onnxruntime, CPU only, from
  `requirements-rag.txt`) by reciprocal rank fusion, at most two passages per link. Updates are incremental: only changed
  text is embedded again and Hub pages are fetched only when they changed. Once built, `mamo-sync` and `import-qa` keep it
  current. Hub text with no Chinese is left out. Nothing answers from it yet; no language model and no cost.
  / 片段索引和混合检索，可选 RAG 模式的第一步：`python -m wxbot index` 把教过的问答、马莫百科推文、Monash Hub 的中文指南页和 FAQ 切成最多 500 字的片段（开头带标题，相邻重叠 80 字），存进新的 `chunk` 表；`python -m wxbot search 问题` 打印前 5 条。检索把问答匹配用的词语重叠和本地向量模型（onnxruntime 跑 `BAAI/bge-small-zh-v1.5`，只用 CPU，在 `requirements-rag.txt` 里）用倒数排名融合合起来，同一个链接最多两段。增量更新：只有改过的文字重新算向量，Hub 页面变了才重新取。建过一次以后，`mamo-sync` 和 `import-qa` 会顺带更新。Hub 上没有中文的内容不收。目前还没有回答用到它，不用大模型，不花钱。
- **GPA and WAM answer.** "GPA怎么算", "WAM怎么算", "绩点" and similar had only weak matches (one landed on the MPU
  answer). The new pair gives the GPA and CGPA grade values from the official GPA page, what WAM counts (NH as 45,
  WDN left out), and links the official WAM calculator.
  / 新增 GPA 和 WAM 问答：“GPA怎么算”“WAM怎么算”“绩点”之前只有弱匹配，有一个还对到了通识课。现在按官网写了 GPA 和 CGPA 的等级换算、WAM 算哪些（NH 按 45 分，WDN 不算），并附官网 WAM 计算器。
- **Manage admins from WeChat** (issue #4, the last part). `管理员 配对` gives a one-time six-digit code (10 minutes,
  void after five wrong tries); whoever sends `配对 <code>` privately to MonashGuide or the 公众号 becomes an admin and the
  owner is told. `管理员` lists the admins with numbers and `管理员 删 <number>` removes one added this way. Admins on the
  公众号 get the commands but no 待答 notes, and alerts only go to ClawBot users.
  / 在微信里管理管理员（issue #4 最后一部分）：`管理员 配对` 给出一次性的六位配对码（10 分钟有效，输错 5 次作废），私聊 MonashGuide 或给公众号发 `配对 <配对码>` 的人就成为管理员，作者会收到通知。`管理员` 列出管理员和序号，`管理员 删 <序号>` 删掉配对加入的管理员。公众号上的管理员能用命令但收不到待答通知，告警只发给 ClawBot 上的人。
- **Students' questions are no longer kept forever** (issue #10). Once a day the bot deletes logged questions, closed
  待答 questions and undelivered replies older than `WXBOT_LOG_DAYS` (90), and delivered replies older than
  `WXBOT_OUTBOX_DAYS` (30); `python -m wxbot purge` does it at once. `删除我的数据` deletes everything stored about the
  sender, and `删数据 <待答编号>` does it for an asker on the owner's side. The introduction is unchanged (the owner
  decided users need not be told). SQLite runs with `secure_delete`.
  / 同学的提问不再永久保存（issue #10）：机器人每天删除超过 `WXBOT_LOG_DAYS`（90）天的提问记录、已处理的待答和没送出的回复，以及送出超过 `WXBOT_OUTBOX_DAYS`（30）天的回复；`python -m wxbot purge` 可以立刻删一次。发「删除我的数据」删掉自己的全部记录，作者可以用 `删数据 <待答编号>` 替提问人删。介绍不变（作者决定不需要告诉用户）。SQLite 开了 `secure_delete`。
- **The bot can run away from Monash Hub** (issue #2). With `WXBOT_HUB_FILES_URL` set to the Hub repository's raw-file
  root, `mamo-sync` downloads `mamo.ts` and the two i18n files itself (whole files, replaced only when changed and only
  when they look right), and the root copy steps in `wechat-bot-mamo.service` are allowed to fail on a host without a Hub
  checkout. `docs/OPERATIONS.md` §9 has the migration plan for when the VPS expires: what moves where, j1900 with a free
  Cloudflare Tunnel or another small VPS, and the cutover order with a way back at every step.
  / 机器人可以和 Monash Hub 分开部署（issue #2）：设置 `WXBOT_HUB_FILES_URL` 为 Hub 仓库的原始文件地址前缀后，`mamo-sync` 自己下载 `mamo.ts` 和两个中文文件（整个文件下完、内容对得上、有变化才替换），`wechat-bot-mamo.service` 里 root 的复制步骤在没有 Hub 代码目录的机器上允许失败。运维手册第 9 节写了 VPS 到期时的迁移计划：每样东西搬到哪，家里的 j1900 加免费的 Cloudflare Tunnel 还是另一台小 VPS，以及每一步都能退回的切换顺序。
- **See what the matching missed** (issue #8). `未命中 [天数]` lists the questions nobody could answer in the last
  days, most asked first, each with the Q&A it almost hit (score from `WXBOT_QA_NEAR`, 0.3) and the `也问` to send,
  or "现在能答了" once it is taught; then the questions answered with "你问的是不是…". The same report arrives as
  "📊 本周小结" every Monday from 09:00 server time, only for a week that had misses.
  / 看得到没答上的问题（issue #8）：`未命中 [天数]` 列出近几天没人答上的问题，按次数排，每条附差一点命中的问答（分数从 `WXBOT_QA_NEAR`，0.3 起算）和可以直接发的 `也问`，教过了就显示"现在能答了"；后面是回了"你问的是不是…"的问题。每周一 09:00（服务器时间）以后同样的内容自动发一份"📊 本周小结"，那周没有未命中就不发。
- **Synonyms** (issue #8). `同义词 签证=visa=EMGS` makes the words one word for matching taught answers, so a Q&A
  phrased with 签证 is found by a question that says visa; the words are replaced in the text before tokenising, so
  Chinese words jieba cuts differently (学生卡) work too. `同义词` lists the groups, `同义词 删 visa` removes a word;
  stored in the database, picked up by the running bot at once. No model anywhere.
  / 同义词（issue #8）：`同义词 签证=visa=EMGS` 把这些词算成一个词，教过的问答写的是签证，同学问 visa 也能命中；替换发生在分词之前，所以 jieba 切法不同的中文词（学生卡）也能用。`同义词` 查看，`同义词 删 visa` 移除一个词；存在数据库里，运行中的机器人马上生效。依然不用模型。
- **A daily reminder for questions nobody answered** (issue #3). While any 待答 question has waited over 24 hours the
  owner gets "⏰ 有 N 个问题等了超过一天还没回复" once a day, oldest first, on the usual channels (ClawBot, or MonashGuide
  when ClawBot is down). A missed or undelivered 待答 note no longer means a student waits for weeks.
  / 没人回的问题每天提醒一次（issue #3）：有待答问题等了超过 24 小时时，作者每天收到一条"⏰ 有 N 个问题等了超过一天还没回复"，最久的在前，走平常的渠道（ClawBot，掉线时走 MonashGuide）。待答通知漏看或没送到，不会再让同学等上几周。
- **`GET /health` for an outside check** (issue #3). 200 while the owner can be reached, 503 when the ClawBot session
  expired or polling stopped for 15 minutes; counts only. `deploy/nginx-wxbot.conf` can expose it as
  `https://wxbot.secureview.tech/health` for a free uptime monitor (see OPERATIONS §1).
  / 给外部监控的 `GET /health`（issue #3）：作者能收到消息时回 200，ClawBot 登录过期或 15 分钟没轮询时回 503，只有计数。`deploy/nginx-wxbot.conf` 可以把它暴露成 `https://wxbot.secureview.tech/health`，接免费的网站监控（见运维手册第 1 节）。
- **Tests for the QR login** (issue #13, the last part). `tests/test_login.py` runs `python -m wxbot login` against a
  fake iLink server: wait → scaned_but_redirect (every later call goes to the named host) → expired (a new code is
  fetched and the PNG rewritten) → confirmed, then checks `account.json` (mode 600), the cleared update cursor and
  `session_expired` flag, the removed PNG, and that whoever scanned is the admin; plus the three ways it gives up
  (no code, incomplete credentials, timeout) and `python -m wxbot status`. The redirect host may now carry a scheme.
  / 扫码登录的测试（issue #13 最后一部分）：`tests/test_login.py` 用假的 iLink 服务器跑 `python -m wxbot login`：wait → scaned_but_redirect（之后的请求都发到指定的主机）→ expired（重新取码、重写二维码图片）→ confirmed，然后核对 `account.json`（权限 600）、清空的更新游标和 `session_expired` 标记、删掉的图片，以及扫码的人成为管理员；还有三种放弃的情况（拿不到码、凭据不全、超时）和 `python -m wxbot status`。redirect_host 现在可以带协议前缀。
- **Ask for a Handbook year** (issue #6). "FIT2102 2026", "2026版 FIT2102", "今年" or "明年" in a question picks that
  year, for the unit search by name too; the year words are not search keywords. When the unit is not in that year the
  bot reads the latest year that lists it and says which year was asked for. Every unit answer ends with the other
  years the Hub has for it and how to ask ("📅 FIT2102 还有 2026 年的 Handbook，回复「FIT2102 2026」查看").
  `WXBOT_HUB_YEAR` pins the default year (the Hub moved to 2027 in October while students still sit 2026 units).
  / 可以指定 Handbook 年份（issue #6）：问题里写"FIT2102 2026""2026版 FIT2102""今年""明年"就查那一年，按课名找课也一样；年份不会当成搜索关键词。那一年没有这门课时，退回最近收录它的年份，并说明问的是哪一年。每条课程回答末尾列出 Hub 还有哪几年的版本和怎么问（"📅 FIT2102 还有 2026 年的 Handbook，回复「FIT2102 2026」查看"）。`WXBOT_HUB_YEAR` 可以把默认年份钉住（Hub 10 月就切到 2027 了，同学还在上 2026 的课）。
- **Community posts as a source** (issue #14). Monash Hub's `/ask` already returned related community threads; the bot
  now adds up to two under the answer, solved ones first, always under the label "💬 社区里相关的讨论（学生经验，非官方）"
  with the post link. When nothing official matches but the Hub has such posts, they are the reply (with "回复「人工」"),
  instead of a forward to the owner.
  / 社区帖子作为来源（issue #14）：Monash Hub 的 `/ask` 本来就会返回相关的社区帖子，现在答案下面最多附两条，已解决的在前，固定标注"💬 社区里相关的讨论（学生经验，非官方）"并给帖子链接。官方内容都对不上但有社区帖子时，就回帖子（并提示可以回复「人工」），不再直接转给作者。

### Fixed / 修复
- Thank-yous, goodbyes and closing lines ("好的谢谢学长", "看到了", "拜拜", "没事了我去问问", 👍, [抱拳]) were
  answered as questions the bot could not answer and forwarded to the owner as 待答. They now get "不客气", "拜拜" or
  "好的" with "还有问题随时问我", are logged as `chat`, and are never forwarded. A message with anything else in it
  ("好的，学费怎么交") or a question mark is still a question.
  / 道谢、道别和结束语（“好的谢谢学长”“看到了”“拜拜”“没事了我去问问”、👍、[抱拳]）以前被当成答不上来的问题，转给作者当待答。现在回“不客气”“拜拜”或“好的”，加一句“还有问题随时问我”，日志记成 `chat`，不再转给作者。带了别的内容（“好的，学费怎么交”）或带问号的，仍然当问题处理。
- `python -m wxbot ask` never showed the "📘 Monash Hub 中文全文" line: the guide index loaded in the background and the
  command closed its connection first ("Session is closed"). It now loads the index before answering, so `ask` shows
  what users get.
  / `python -m wxbot ask` 一直不显示“📘 Monash Hub 中文全文”这一行：指南索引在后台加载，命令先关了连接（报 Session is closed）。现在先加载索引再回答，`ask` 看到的和用户收到的一样。

## 2026-10-23

### Added / 新增
- **MPU by intake for local students, and what changed in 26S2.** Two more General Studies pairs: the units
  Malaysian students take by intake (with the National Language A rule), and what changed from Semester 2, 2026
  (4 units to 6, for both international and local students). The first pair also matches "26S2入学要修哪些MPU",
  unit codes like "MPU3172是什么", and tells students from intakes the page doesn't list (2025 S2, 2026 S1) to ask
  Monash Malaysia Connect, as the official page says. The 选课 answer no longer lists only international students'
  units. "MPU算WAM吗" is now "MPU计入WAM吗" so "WAM怎么算" goes to the Hub FAQ.
  / 通识课再加两组：马来西亚本地学生按入学学期要修哪些 MPU（含 National Language A 的条件），以及 2026 年第 2 学期入学起改了什么（国际生和本地生都从 4 门变 6 门）。原来那组也能回答“26S2入学要修哪些MPU”和“MPU3172是什么”这类问法；官网没列的入学学期（2025 年第 2 学期、2026 年第 1 学期）按官网说的让同学问 Monash Malaysia Connect 确认。选课那条不再只列国际生的课。“MPU算WAM吗”改成“MPU计入WAM吗”，“WAM怎么算”交给 Hub 的 FAQ。
- **Hurdle answers** for the rules that apply from 27 July 2026: what a hurdle is, that threshold hurdles are gone by
  31 December 2026, that a failed competency hurdle gets at least one additional assessment, and what NH, NGO and
  supplementary mean after a fail, including how NH counts in GPA and WAM. A third pair answers plain "挂科了怎么办"
  with the supplementary rules (45 to 49, NS, 90 days, a pass is 50). Each pair has 19 to 31 phrasings, including
  how parents and students ask in a hurry ("孩子成绩显示NH", "总分够了为什么还挂", "补考怎么申请"). Written in
  Chinese from the Assessment Regime Procedure, the student supplementary page and the Malaysia results FAQ.
  / hurdle 新规问答（2026 年 7 月 27 日起的学期适用）：什么是 hurdle，threshold hurdle 到 2026 年 12 月 31 日全部取消，competency hurdle 没过至少再给一次额外考核，以及没过后的 NH、NGO、supplementary 补考，NH 怎么算进 GPA 和 WAM。另加一组回答普通的“挂科了怎么办”（45 到 49 分、NS、90 天内、过了记 50 分）。每组 19 到 31 个问法，包括家长和同学随口的问法（“孩子成绩显示NH”“总分够了为什么还挂”“补考怎么申请”）。根据 Assessment Regime Procedure、学生版补考页面和马莫成绩 FAQ 用中文写。
- **`import-qa` adds new phrasings to pairs already there.** Before, a pair that was already imported was skipped
  whole, so phrasings added to the file later never went live. The Moodle pair now also answers "Moodle打不开"
  and "Moodle挂了", which used to land on the hurdle answer.
  / `import-qa` 会给已有的问答补上新问法：之前已导入的问答整条跳过，文件里后加的问法上不了线。Moodle 那条现在也能回答“Moodle打不开”“Moodle挂了”，之前会对到 hurdle 的答案。
- **`import-qa --replace`** gives a pair with the same first phrasing the file's new answer, keeping its number and
  hits, so an edited answer no longer has to be deleted before importing.
  / `import-qa --replace`：第一个问法相同的问答换成文件里的新答案，编号和命中次数不变，改了答案不用再先删掉。
- **`不问 编号 问法`** removes one phrasing from a Q&A (not the first). Used to take "GPA怎么算" and "WAM怎么算" back
  off the Moodle pair: they belong to the Monash Hub FAQ, which explains the calculation.
  / 新命令 `不问 编号 问法`：去掉问答的一种问法（第一种不能去）。用它把“GPA怎么算”“WAM怎么算”从 Moodle 那条去掉了，这两个问题该由 Monash Hub 的 FAQ 回答，那里讲了怎么算。
- **General Studies, transport, campus map and M-Pass answers** in `qa/mamo-topics.json`, written in Chinese from
  monash.edu.my: which MPU units international students take by intake (General Studies / 通识课 / MPU all match),
  the campus address and how to get there from the airport, BRT and the free Sunway shuttle, the Monash Study app for
  finding rooms, and how to apply for or replace an M-Pass. Each links the official page. Importing the file again
  adds only the 4 new pairs.
  / `qa/mamo-topics.json` 新增通识课、交通、校园地图和 M-Pass 学生卡问答，根据马莫官网用中文写：国际学生按入学学期要修哪些 MPU 课（问 General Studies、通识课、MPU 都能答到），学校地址和从机场怎么来、BRT 和 Sunway 免费穿梭巴士，找教室用 Monash Study app，M-Pass 怎么申请和补办。每条附官网链接。再导入一次只会加这 4 条新的。

### Fixed / 修复
- **Parents' questions missed.** "您好，请问孩子怎么交学费" scored low because 您好, 孩子 and 家长 counted as topic
  words. They are stopwords now, so a parent's question matches like the student's.
  / 家长的问法匹配不上：“您好，请问孩子怎么交学费”里的您好、孩子、家长被当成了关键词，分数被拉低。现在这些词不计入匹配，家长问和学生问效果一样。
- **"你好在吗" went to the owner as a question.** Only a single greeting got the introduction; two greetings or
  "老师您好，请问" were forwarded. Any message made only of greetings now gets the introduction.
  / “你好在吗”会被当成问题转给作者：之前只有单个问候语才回自我介绍，两个连着说或者“老师您好，请问”都会转人工。现在只有问候语的消息都回自我介绍。
- The introduction lists questions for new students and parents (怎么报到 / 学费怎么交 / 从机场怎么去学校).
  / 自我介绍里加了新生和家长常问的例子。
- Removed `deploy-check.txt`, a one-off test log that was merged from a temporary branch.
  / 删掉了从临时分支合并进来的一次性测试记录 `deploy-check.txt`。

## 2026-10-22

### Added / 新增
- **Answers written from the 马莫百科 posts.** `qa/mamo-topics.json` has 12 Q&A pairs for what students ask most:
  选课 (WES), 缴费, Moodle, 交作业, 报到, 选上课时间 (Allocate), 交换, 入台证, 续签, 出勤, 毕业 and the common
  sites. Each answer has the key steps and official links from the post, and links the post itself. The owner imports
  it with `import-qa` after reading it (see OPERATIONS).
  / 根据马莫百科推文写的问答：`qa/mamo-topics.json` 有 12 组，覆盖同学最常问的选课（WES）、缴费、Moodle、交作业、报到、选上课时间（Allocate）、交换、入台证、续签、出勤、毕业和常用网站。每条答案写了推文里的关键步骤和官方链接，并附上推文链接。作者看过后用 `import-qa` 导入（见运维手册）。
- **Unanswered questions point to the 马莫百科 archive.** The "已转给作者" reply now also links
  https://monashhub.secureview.tech/mamo, which lists every post by topic.
  / 答不上来时附上马莫百科往期文章：回复"已转给作者"时，同时给出 Monash Hub 上按主题整理的全部推文 https://monashhub.secureview.tech/mamo 。

### Fixed / 修复
- **The server commands in OPERATIONS failed with "No module named wxbot".** They ran from the ssh login folder,
  and `wxbot` is only found from `/opt/wechat-bot`. Each command now starts with `cd /opt/wechat-bot`.
  / 运维手册里的服务器命令会报 "No module named wxbot"：它们在 ssh 登录后的目录里运行，而 `wxbot` 只有在 `/opt/wechat-bot` 里才找得到。现在每条命令前都加了 `cd /opt/wechat-bot`。
- **"怎么选课", "学费怎么交" and "Moodle怎么用" found no article** when only a post's title and summary were indexed
  (the body fetch fails sometimes). Students type Moodle, Allocate and 学费 where the posts say 学习平台, 课表系统 and
  缴费, single characters like 选 and 交 diluted the score, and jieba cut 报到 into 报 + 到. Article matching now maps
  those words, ignores one-character words, and lets one matched word count when it is what the post's title is about
  (generic words like 学生 or 指南 never do).
  / 只收录了标题和摘要的文章（正文偶尔抓不到）匹配不上"怎么选课""学费怎么交""Moodle怎么用"：同学打的是 Moodle、Allocate、学费，推文写的是学习平台、课表系统、缴费；"选""交"这种单字拉低了分数；jieba 还把"报到"切成了"报"和"到"。现在文章匹配会换成推文里的说法，忽略单字，标题讲的就是这个词时一个词也能命中（学生、指南这类泛词不算）。
- **"怎么申请宿舍" looked like "怎么申请交换".** Bigrams were taken across stopwords, so 怎么申请 left 么申 behind and
  two unrelated questions shared it. Multi-character stopwords now split the text before bigrams are taken.
  / "怎么申请宿舍"和"怎么申请交换"被当成很像：二字组跨过了停用词，"怎么申请"会多出一个"么申"。现在先按多字停用词切开再取二字组。

## 2026-10-11

### Fixed / 修复
- **A single failed ClawBot poll sent an alert.** iLink's CDN answers a long poll with HTTP 522 every hour or two, the retry
  two seconds later works, and the owner still got "ClawBot 收消息出错了". Poll errors are now logged at INFO and only the
  third failure in a row is an alert.
  / ClawBot 偶尔一次收消息失败也会推送提醒：iLink 的 CDN 每隔一两个小时会有一次轮询返回 HTTP 522，两秒后重试就好了，但作者还是会收到"ClawBot 收消息出错了"。现在单次失败只写普通日志，连续 3 次失败才提醒。
- **One slow Monash Hub call was reported as "连不上 Monash Hub".** A unit search that runs out of the 公众号 reply budget
  times out even when the Hub is up, and a timeout's message is empty, so the alert ended in "failed:" with no reason.
  A timeout is now an alert only after three in a row with no Hub answer in between (a refused connection still alerts at
  once), and the log line names the error and the time allowed.
  / Monash Hub 偶尔一次响应慢也会提醒"连不上 Monash Hub"：公众号回复的时间快用完时，课程搜索即使 Hub 正常也会超时，而且超时的报错内容是空的，提醒末尾只有"failed:"。现在超时要连续 3 次（中间 Hub 没有正常回过）才提醒，连接被拒绝仍然立刻提醒；日志里会写明是什么错误、给了多少秒。
- **MonashGuide could be logged out for days without anyone knowing.** The bot only checked the account's login when it
  started, and while waiting logged at INFO level, which never alerts. After the PC WeChat in `wxbot-wechat` lost its login,
  group @s went unanswered and the owner found out from the silence. `pcwx.watch` now checks every 10 minutes for as long as
  the bot runs, registers the callback again when the account is back, and after 10 minutes away sends a ClawBot alert
  (repeated every 6 hours) with the re-login steps.
  / MonashGuide 小号掉线可能好几天都没人知道：之前只在启动时检查一次登录，等待时只写普通日志，不会触发提醒。这次 `wxbot-wechat` 里的 PC 微信掉线后，群里 @ 都没有回复，是靠群里没反应才发现的。现在 `pcwx.watch` 在机器人运行期间每 10 分钟检查一次，小号重新登录后自动重新注册回调；掉线超过 10 分钟就给 ClawBot 推送提醒（每 6 小时重复一次），提醒里写了重新登录的步骤。

## 2026-10-09

### Fixed / 修复
- **Monash Hub outages were reported as "程序报了一个错误".** The alert pattern looked for `hub /ask`, but `hub._call` logs
  `hub POST /ask failed` and `hub GET /units/... failed`, so it never matched, and every path and error became its own
  alert kind. All Hub call failures are now one kind with the plain "连不上 Monash Hub" text. Failed sends and an expired
  iLink session have their own plain text too; the expired-session reminder repeats every 6 hours instead of 30 minutes.
  / Monash Hub 连不上时，告警之前只显示"程序报了一个错误"，而且不同接口各算一类，可能连发好几条。现在所有 Hub 调用失败合成一类，显示"连不上 Monash Hub"。消息发送失败和 ClawBot 登录过期也有了中文说明，登录过期每 6 小时提醒一次。
- Background tasks (handling each message, forwarding notes, sending alerts, attaching to MonashGuide) were started without
  keeping a reference, which lets Python garbage-collect them before they finish. They now go through `tasks.spawn`.
  / 后台任务之前没有保留引用，Python 可能在任务跑完前把它回收掉，现在统一用 `tasks.spawn` 启动。
- 「答 N ...」 for a question that was already answered added a second Q&A with the same question; it now corrects the
  existing one (and still sends the new answer to the asker).
  / 对已经答过的待答再发「答 N …」会多出一组重复的问答，现在改为更新原来那组，新答案照样发给提问人。
- The "N 答案" shortcut took "3门课都挂了怎么办" as an answer to 待答 #3. It now needs a space after the number.
  / 「编号 答案」快捷回复之前会把"3门课都挂了怎么办"当成对 #3 的回答，现在编号后面必须有空格。
- Missing Monash Hub i18n files at start-up were never logged, so the "读不到中文词典" alert could not fire.
  / 启动时就缺少 Monash Hub 中文词典文件的情况之前不会记日志，对应的告警也就发不出来。
- `mamo-sync-api` blocked the event loop with `time.sleep`; `/health` used a plain function (deprecated in aiohttp).
  / `mamo-sync-api` 里的 `time.sleep` 会卡住事件循环；`/health` 改成 async 处理函数。

### Added / 新增
- **Nightly backup** (issue #1): `python -m wxbot backup` writes a consistent copy of `kb.sqlite` (SQLite online backup) to
  `data/backups/` and keeps the newest 14; `wechat-bot-backup.timer` runs it at 03:30. `export-qa` / `import-qa` move the
  taught answers on their own, with no user data. The off-site copy is still to be set up on the server.
  / 每晚备份知识库：`python -m wxbot backup` 把 `kb.sqlite` 的一致副本写到 `data/backups/`，保留 14 份，由 `wechat-bot-backup.timer` 每天 03:30 运行。`export-qa` / `import-qa` 单独导出、导入教过的问答，不含用户数据。异地备份还需要在服务器上配置。
- **Stale outbox replies expire** (issue #5): a queued 公众号 reply older than `WXBOT_OUTBOX_DAYS` (30) is no longer
  shown and is counted in `统计`; one older than 3 days says which day it was written. `待答` shows how long each
  question has waited and flags those over 3 days with ⏰.
  / 待发回复超过 30 天不再显示，`统计` 里会列出条数；超过 3 天的回复会注明日期。`待答` 显示每个问题等了多久，超过 3 天加 ⏰。
- **`列表 [页码]`** (issue #4, part): every Q&A with its first phrasing and hit count, 20 per page.
  / 新命令 `列表`：分页列出所有问答和命中次数。
- **CI** (issue #12): GitHub Actions runs `ruff check --select E9,F` and the tests on every push to `main` and every pull request.
  / 加了 GitHub Actions：每次推送和 PR 都跑 ruff 基本检查和全部测试。
- **Tests for the iLink client, the ClawBot loop and the 马莫百科 sync** (issue #13, except the QR login): 524 as an empty
  poll, the tokenless retry, session expiry, dedupe and group handling in `Bot.process`, the update cursor only moving on a
  good poll, and `mamo.sync_from_hub`.
  / 补了 iLink 客户端、ClawBot 收消息循环和马莫百科同步的测试（扫码登录还没测）。
- **Alerts reach the owner when ClawBot is down** (issue #3, partly). With `WXBOT_OWNER_WXID` and MonashGuide set up, an
  alert that ClawBot cannot deliver (expired login, no iLink login) goes to the owner's own WeChat through MonashGuide.
  / ClawBot 掉线时告警改走 MonashGuide 发到作者自己的微信（需要配置 `WXBOT_OWNER_WXID` 和 MonashGuide）。

### Changed / 改动
- Docs: the READMEs describe the MonashGuide group-chat channel and its settings (they still said group chats were not
  possible), carry badges, and the Chinese docs are no longer hard-wrapped (GitHub showed a space at every line break).
  / 文档：README 补上 MonashGuide 群聊通道和相关配置（之前还写着群聊做不到），加了徽章；中文文档去掉手动换行（GitHub 会在换行处显示多余空格）。
- A unit answer reads each year's unit page from Monash Hub once instead of up to three times, which leaves more of the
  4-second 公众号 budget for the answer. SQLite indexes for the outbox, pending questions, the log and phrasings.
  / 一个课程问题对同一年的课程页只请求一次 Monash Hub（之前最多三次），给公众号 4 秒的时限留出余量；给待发、待答、日志和问法表加了索引。

## 2026-10-04

### Changed / 改动
- **Every reply links to Monash Hub.** Official pages each get their Chinese summary as well as the link. An FAQ answer links
  the Hub guide page it comes from (`page_slug`, added to Monash Hub's `/ask` the same day). Taught answers, articles and
  anything else without a Hub page of its own get a link to the Hub's search for the question. Matching official pages are
  shown under the 马莫百科 articles too, instead of being dropped. The introduction, the short 关注语 introduction and the
  "答不上来" reply carry the Hub link.
- **Every official link goes out with its Monash Hub page.** The bot reads the Hub's list of indexed official pages
  (`/guides`, 762 pages) in the background every 6 hours, and under any line with an official link (a taught answer, the
  owner's 「答」 reply, an FAQ's source) adds "📘 Monash Hub 中文全文" for the same page.
  / 每条回复都带 Monash Hub 链接：官方页面每条都有中文摘要和中文全文链接；FAQ 链到 Hub 上对应的指南页；人工教的问答、公众号文章等没有 Hub 页面的回答附 Hub 搜索链接；匹配到文章时也一起列出 Hub 上的官方页面；自我介绍、关注语和转人工的回复也加了 Hub 链接。
  / 回复里只要有官网链接（人工教的问答、Waldo 的人工回复、FAQ 原文），下面就附上 Hub 上同一页的中文全文链接。

### Fixed / 修复
- Official pages after the first had only the English link, although Monash Hub has a Chinese page for each. Every page in the
  list now gets its "📘 中文全文" link; the summary is still only on the first.
  / 官方页面列表里第 2、3 条之前只有官网英文链接，现在每条都附 Monash Hub 中文全文链接，摘要仍只给第一条。
- **"你能干什么" was forwarded to the owner.** Questions about the bot itself ("你会什么", "你是什么大模型", "能问什么",
  "你是真人吗") now get the introduction; in a group it says to @ the bot. The introduction lists units, degrees and
  policies, says it is not a chat model, and no longer uses FIT2004 (dropped from 2027) as the example.
  / 问机器人本身（"你能干什么""你是什么大模型"等）不再转人工，直接回自我介绍；群里会说明要 @ 它。介绍里不再拿已停开的 FIT2004 举例。
- Page titles from Monash Hub now carry the campus, so "（马来西亚校区）（马来西亚校区）" was doubled; and navigation crumbs
  ("• Handbook • 团队领导 …") were shown as a summary.
  / Hub 标题已自带校区，机器人又加了一遍；导航碎片被当成摘要显示。均已修复。
- Official pages keep Monash Hub's relevance order (only Australia-only pages move last); ranking every Malaysia page first put a
  pharmacy page above "internal course transfer" for 转专业.
  / 官方页面保留 Hub 的相关度顺序，只把澳洲专用页面放后面。
- Removed four taught answers (GPA / 绩点 / WAM / 平均分, 2026-09-27) that were copies of an old Hub reply and hid the Hub's
  current FAQ answers; backed up on the server first.
  / 删除了 4 条测试时存下的旧 Hub 回复（GPA、绩点、WAM、平均分），它们挡住了 Hub 现在更准确的 FAQ；删除前已在服务器上备份。

### Added / 新增
- **Faculty teach-out notices** (Monash Hub #143): unit answers show "📌 学院通知：这门课有变动" with the faculty's wording
  ("No longer offered - Replace with FIT3234") and its link.
  / 课程答案显示学院的停开/替代通知（原文照录，附链接）。
- **Areas of study by code** ("MMEDCHEM01介绍"): type, credit points, structure with unit codes and names, links.
  / 支持按专业方向代码查询（如 MMEDCHEM01），显示类型、学分、结构和课程。

## 2026-10-02 (4)

### Changed / 修改
- Article answers say "“马莫百科”公众号相关文章" (the group bot is itself called 马莫百科, so "马莫百科相关文章" read as its own).
  / 文章类回答改称「“马莫百科”公众号相关文章」，避免和机器人自己的昵称混淆。
- **The owner is asked where the question was asked.** With `WXBOT_OWNER_WXID` set: a group question the bot cannot answer
  @-s the asker and the owner in that group (every time); when the owner replies in the group @-ing the asker, the reply is
  learned as the answer. 公众号 and private-chat misses go to the owner's own WeChat through MonashGuide, where he can use
  「答」 and the other admin commands; ClawBot keeps only the alerts. If he is not in the group, he gets a private note.
  / 群里答不上来的问题直接在群里 @ 提问人和 Waldo；Waldo 在群里 @ 提问人回答后自动记进知识库。公众号和私聊答不上来的，由 MonashGuide 私聊发给 Waldo 的微信，在那里直接「答 编号」；ClawBot 只用来收告警。Waldo 不在群里时改为私聊通知。
- Group replies @ the asker by their WeChat nickname (was "@同学"); a hand-typed "@马莫百科" counts as a mention.
  / 群里回复用提问人的微信昵称 @ 对方；手打的「@马莫百科」也算 @ 机器人。

## 2026-10-02 (3)

### Added / 新增
- **Group chats through the MonashGuide personal account** (`wxbot/pcwx.py`): students @ it in a WeChat group or message it
  privately; it answers like the 公众号 and @-s the asker. Runs on the unofficial jwping/wxbot (PC WeChat in Docker) with a
  separate account; only @-mentions and private messages are read. Forwarded questions answered with 「答」 go back to the group.
  Owner's decision (2026-10-02), replacing the "tracking only" position of #15.
  / 通过 MonashGuide 个人号支持微信群：同学在群里 @ 它或私聊提问，机器人回答并 @ 提问人。基于非官方的 jwping/wxbot，用单独的小号；只读 @ 它的消息和私聊。转人工的问题回答后发回原群。

## 2026-10-02 (2)

### Added / 新增
- **Degrees**: a degree code (C2001) or name ("计算机科学学士要修多少学分") gets a degree card from `/courses`: type,
  credit points, years, campuses (Malaysia first), majors/minors, structure, with the Handbook and Monash Hub links. A degree
  the default year dropped is read from the year before, and the card says so.
  / 学位：问学位代码或学位名，回复学位卡片（学分、年限、校区、专业方向、辅修、课程结构，附官网和 Monash Hub 链接）。
- **Units by name** (#7): "编程范式有期末考试吗" finds FIT2102 by title and answers as if the code was given; an ambiguous
  name ("算法课") lists the matching units and asks for the code.
  / 按课名找课：能直接按课名回答；课名有歧义时列出候选课程，请对方回复课程代码。
- Official page lists put Monash Malaysia and all-campus pages before Australia-only ones, show the top page's summary and its
  Chinese full text on Monash Hub, and offer the Hub's related questions.
  / 官方页面列表把马来西亚校区和全校通用的页面排在澳洲专用页面前面，第一条附中文摘要和 Monash Hub 中文全文链接，并给出相关问题。

### Fixed / 修复
- A question about learning outcomes (`handbook_outcomes`) was treated as unanswered and forwarded to the owner.
  / 问学习目标时被当成答不上来、转了人工。
- Monash Hub being down no longer forwards questions to the owner (#9); the asker is told to try again in a few minutes.
  / Monash Hub 暂时连不上时不再转人工，只提示稍后再问。
- All Hub calls for one question share a 3.4 s budget, so a 公众号 reply is not cut off at WeChat's 5 s.
  / 一个问题的所有 Hub 请求共用 3.4 秒总时限，公众号不再超时。
- A 公众号 answer that took longer than 4 s was lost, together with any queued reply from the owner; it now waits in the
  outbox and is shown when the user sends anything (e.g. "1").
  / 公众号超过 4 秒才算完的答案（连同排队的人工回复）会丢；现在放进待发，用户随便发一条就能看到。
- "Nov 2026" / "Sem 2026" are no longer read as unit codes (which made the bot skip a taught Q&A).
  / "Nov 2026"、"Sem 2026" 不再被当成课程代码。
- The ClawBot admin chat no longer drops a repeated message for 5 minutes (only for 15 s, against redelivery).
  / ClawBot 管理后台重复发同一句话不再被吞 5 分钟（只在 15 秒内去重）。

## 2026-10-02

### Changed / 修改
- **"FIT2102学什么" now answers with the unit itself**: summary, learning outcomes, assessment, offerings, prerequisites,
  then the Handbook and Monash Hub links (≤ 1500 bytes), instead of only a link. Monash Hub's `/ask` returns a bare
  link block for a unit code with no intent keyword; the bot now fetches `/units/{code}?locale=zh`.
  / "FIT2102学什么"这类问题现在直接回答课程简介、学习目标、考核方式、开课安排和先修，最后才是官网链接，不再只给链接。
- **Falls back to the latest Handbook year that lists the unit** when the default year dropped it (FIT2004 and others are
  not in 2027), and says so; units in no year get "找不到，请检查课程代码" instead of being forwarded to the owner.
  / 默认年份的 Handbook 里没有这门课时，退回最近收录它的年份并说明；所有年份都没有的课提示检查课程代码。
- Workload text uses the website's Chinese instead of the English paragraph from `/ask`.
  / 工作量说明改用网站里的中文，不再贴英文长段落。

## 2026-09-27: first working version / 第一个可用版本

### Added / 新增
- **iLink (ClawBot) channel** with QR login, long-polling and send; used as the owner's admin console.
  / iLink（ClawBot）通道：扫码登录、长轮询、发送，作为作者的管理后台。
- **马莫百科 公众号 front door**: plaintext developer-mode callback at `wxbot.secureview.tech/mp`, signature check,
  retry de-duplication, passive replies within WeChat's 5 s / 2048-byte limits, an outbox for answers that arrive later.
  / 马莫百科公众号作为对外入口：明文模式回调、验签、重试去重、5 秒 / 2048 字节限制内的被动回复、迟到答案的待发队列。
- **Model-free answering**: taught Q&A (jieba words + CJK bigrams, IDF overlap), Monash Hub `/ask`, 马莫百科 articles
  (indexed from Monash Hub's post list every 6 h, or added by link).
  / 不用大模型的回答：教过的问答、Monash Hub、马莫百科文章（每 6 小时从 Monash Hub 的文章列表收录，或发链接收录）。
- **Owner commands** in WeChat: 教 / 也问 / 改 / 删 / 看 / 查 / 试 / 待答 / 答 / 忽略 / 收录 / 删文 / 关注语 / 统计.
  Answers can be given as `答 N …`, `N …`, or by quoting the "待答" note.
  / 作者的微信命令；回答待答问题可用 `答 N …`、`N …`，或引用待答通知。
- **Forward-to-owner flow**: unanswered questions become "待答 #N", the answer goes back to the asker and becomes a Q&A.
  / 转人工流程：答不上来的问题变成待答，回答发给提问人并记成问答。
- **Chinese answers from Monash Hub's own strings** (`?locale=zh`, `frontend/i18n` copies), official-link footer on every
  answer, machine-translation labels, an Australia-campus warning, English Handbook prose never pasted.
  / 用 Monash Hub 自己的中文回答，每条附官网链接，机器翻译会注明，澳洲校区页面有提示，不贴英文长段落。
- **Welcome (关注语)** on follow, on greetings, and before the answer to a new follower's first message; compacted
  when the answer needs the room. Editable with `关注语`.
  / 关注语：关注时、打招呼时、新用户第一条提问时先发；答案太长时自动精简。
- **Alerts to the owner's ClawBot chat** for slow replies, hub/iLink failures and handler errors, once per kind per 30 min.
  / 出问题时推送到作者的 ClawBot，同类问题 30 分钟内只提醒一次。
- Deployment: systemd units, nginx site, `install.sh`, `push.sh`; tests with a fake Monash Hub and fake 公众号 requests.
  / 部署：systemd 单元、nginx 站点、安装和推送脚本；带模拟 Monash Hub 和模拟公众号请求的测试。

### Fixed / 修复
- iLink on the international host answers long polls with HTTP 524 after ~15 s; treated as an empty poll.
  / 国际节点 15 秒后返回 524，按空轮询处理。
- Unit codes glued to Chinese ("FIT2004有期末考试吗") were missed by Monash Hub's `\b` regex; worked around in the bot,
  then fixed in Monash Hub itself and the workaround removed.
  / 课程代码紧贴中文时 Monash Hub 识别不出：先在机器人侧绕过，Monash Hub 修好后删除了绕过代码。
- A unit question is no longer taken by a taught Q&A that names no unit.
  / 课程问题不再被没提到该课程的教过问答截走。
- Match index is rebuilt when another process (CLI, sync timer) changes the database.
  / 其他进程修改数据库后，匹配索引会自动重建，不用重启。
- Commands accepted without a space before the id (`答1 …`).
  / `答1 …` 这种紧贴编号的写法也能识别。
