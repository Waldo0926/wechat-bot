# TODO / 待办

> Every item with code or a decision behind it has a GitHub Issue (`priority:P0`–`P3`, `area:*`); this file is the prioritized overview and must link to Issues rather than drifting into a separate list. Tick an item here only when its Issue is closed with verification evidence.
>
> 每一项任务都以 GitHub Issue 为唯一事实源，本文件是按优先级排列的总览；Issue 关闭并附验证证据后在这里打勾。

- Issues: https://github.com/Waldo0926/wechat-bot/issues
- Architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- Operations & migration runbook: [`docs/OPERATIONS.md`](docs/OPERATIONS.md) ([简体中文](docs/OPERATIONS.zh-CN.md))
- Shipped history: [`CHANGELOG.md`](CHANGELOG.md)

## P1 — Operations & migration / 优先推进

Follow the [operations runbook](docs/OPERATIONS.md) to verify the calendar API and import the revised calendar and withdrawal answers after deploy. / 部署后按运维手册核对校历 API 并导入更新的假期和退课问答。

- [ ] Drop `--ignore-vuln GHSA-rr9w-vmjp-9cg9` from `.github/workflows/test.yml` once Pillow 13.1.0 is on PyPI / Pillow 13.1.0 发布后移除 CI 里对应的豁免
- [ ] [#2](https://github.com/Waldo0926/wechat-bot/issues/2) Move off the VPS (paid until ~2027-02): the migration plan is in `docs/OPERATIONS.md` §9 and the code no longer requires Monash Hub on the same host; the cutover itself remains / 迁出 VPS：方案已在运维手册第 9 节，代码不再依赖同机 Monash Hub，还差实际切换

## P2 — Quality & evaluation / 评测与优化

- [ ] [#114](https://github.com/Waldo0926/wechat-bot/issues/114) Evaluate local OpenAI-compatible LLM fallback latency and quote-only accuracy via `python -m wxbot eval` under the 4-second Official Account reply budget / 使用 `wxbot eval` 评测本地大模型兜底的 4 秒预算延迟与 quote-only 准确率

## Owner-only (no code) / 仅作者手动操作

- [ ] Change the WeChat ID of the account that scanned the ClawBot QR code to `MonashGuide` (the `进群` answer directs students there; WeChat allows one change per year) / 将扫码微信号的微信号改为 `MonashGuide`（微信一年仅可修改一次）

## Completed / 已完成

- [x] [#1](https://github.com/Waldo0926/wechat-bot/issues/1) Back up `kb.sqlite`: nightly local backup, `export-qa`, and automated daily off-site SQLite snapshot pull with integrity verification / 备份知识库：每晚本地备份、导出与每日异地自动拉取校验已完成
- [x] [#3](https://github.com/Waldo0926/wechat-bot/issues/3) Second alert channel for when ClawBot itself is down: MonashGuide fallback, daily reminder, `/health` 503 check, and external 5-minute Upptime monitor / ClawBot 掉线备用告警与外部 `/health` 监控已上线
- [x] [#4](https://github.com/Waldo0926/wechat-bot/issues/4) Admin commands: list all Q&A, manage admins / 列出全部问答、管理管理员
- [x] [#5](https://github.com/Waldo0926/wechat-bot/issues/5) Expire stale outbox replies / 过期清理待发回复
- [x] [#6](https://github.com/Waldo0926/wechat-bot/issues/6) Configurable Handbook year; `"FIT2102 2026"` in questions / 可配置年份，支持问题中指定年份
- [x] [#7](https://github.com/Waldo0926/wechat-bot/issues/7) Find units by name, not only by code / 按课名查课
- [x] [#8](https://github.com/Waldo0926/wechat-bot/issues/8) Near-miss stats, weekly digest, synonyms / 未命中统计、周报、同义词
- [x] [#9](https://github.com/Waldo0926/wechat-bot/issues/9) Don't forward questions to the owner when Monash Hub is merely down / Hub 临时故障不转人工
- [x] [#10](https://github.com/Waldo0926/wechat-bot/issues/10) Retention and privacy for stored questions and openids (`删除我的数据`) / 提问数据保留期限与隐私删除
- [x] [#11](https://github.com/Waldo0926/wechat-bot/issues/11) Decided on 公众号 verification & customer-service push / 已敲定公众号认证与主动推送结论
- [x] [#12](https://github.com/Waldo0926/wechat-bot/issues/12) GitHub Actions CI (`ruff`, `pytest`, `pip-audit`) / 接入 CI 与依赖安全审计
- [x] [#13](https://github.com/Waldo0926/wechat-bot/issues/13) Tests for QR login, iLink client, bot loop, and mamo sync / 补齐登录与核心链路测试
- [x] [#14](https://github.com/Waldo0926/wechat-bot/issues/14) Offer relevant Community posts as a source / 接入社区帖子来源
- [x] [#15](https://github.com/Waldo0926/wechat-bot/issues/15) Group-chat @mentions limitation documented and closed / 群内 @ 机器人官方限制已记录结案
- [x] [#16](https://github.com/Waldo0926/wechat-bot/issues/16) Turn off 公众号 location reporting / 已关闭公众号位置上报
- [x] Added `LICENSE` and prepared the repository for public release / 已补齐 `LICENSE` 并完成公开仓库合规整理

For full release history and rationale, see [`CHANGELOG.md`](CHANGELOG.md).
