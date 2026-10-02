# Changelog / 更新日志

All notable changes, newest first. Entries are bilingual: English / 中文.
There are no version numbers yet; the bot is deployed from `main` with `deploy/push.sh`.

## 2026-10-02

### Changed / 变更
- **"FIT2102学什么" now answers with the unit itself** — summary, learning outcomes, assessment, offerings, prerequisites,
  then the Handbook and Monash Hub links (≤ 1500 bytes) — instead of only a link. Monash Hub's `/ask` returns a bare
  link block for a unit code with no intent keyword; the bot now fetches `/units/{code}?locale=zh`.
  / "FIT2102学什么"这类问题现在直接回答课程简介、学习目标、考核方式、开课安排和先修，最后才是官网链接，不再只给链接。
- **Falls back to the latest Handbook year that lists the unit** when the default year dropped it (FIT2004 and others are
  not in 2027), and says so; units in no year get "找不到，请检查课程代码" instead of being forwarded to the owner.
  / 默认年份的 Handbook 里没有这门课时，退回最近收录它的年份并说明；所有年份都没有的课提示检查课程代码。
- Workload text uses the website's Chinese instead of the English paragraph from `/ask`.
  / 工作量说明改用网站里的中文，不再贴英文长段落。

## 2026-09-27 — first working version / 第一个可用版本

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
- Unit codes glued to Chinese ("FIT2004有期末考试吗") were missed by Monash Hub's `\b` regex — worked around in the bot,
  then fixed in Monash Hub itself and the workaround removed.
  / 课程代码紧贴中文时 Monash Hub 识别不出：先在机器人侧绕过，Monash Hub 修好后删除了绕过代码。
- A unit question is no longer taken by a taught Q&A that names no unit.
  / 课程问题不再被没提到该课程的教过问答截走。
- Match index is rebuilt when another process (CLI, sync timer) changes the database.
  / 其他进程修改数据库后，匹配索引会自动重建，不用重启。
- Commands accepted without a space before the id (`答1 …`).
  / `答1 …` 这种紧贴编号的写法也能识别。
