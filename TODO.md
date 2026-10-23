# TODO / 待办

Every item with code or a decision behind it has a GitHub issue; this file is the ordered overview.
Tick an item here when its issue is closed. / 每一项都有对应的 GitHub issue，这里是按优先级排的总览；issue 关闭后在这里打勾。

Issues: https://github.com/Waldo0926/wechat-bot/issues

## Do first / 优先做

- [ ] [#1](https://github.com/Waldo0926/wechat-bot/issues/1) Back up `kb.sqlite`: nightly local backup and `export-qa` are done; add `data/backups` to the off-site pull / 备份知识库：每晚本地备份和导出已完成，还差把 `data/backups` 加进异地备份
- [ ] [#3](https://github.com/Waldo0926/wechat-bot/issues/3) Second alert channel for when ClawBot itself is down: MonashGuide fallback, daily reminder and `/health` are in the code; still to do by the owner: set `WXBOT_OWNER_WXID` and point an outside check at `/health` / ClawBot 掉线时的备用告警：MonashGuide 兜底、每日提醒和 `/health` 已在代码里，还差作者设置 `WXBOT_OWNER_WXID` 并让外部监控访问 `/health`
- [x] [#10](https://github.com/Waldo0926/wechat-bot/issues/10) Retention and privacy for stored questions and openids / 提问数据的保留期限与隐私
- [ ] [#2](https://github.com/Waldo0926/wechat-bot/issues/2) Move off the VPS (paid until ~2027-02): the plan is in `docs/OPERATIONS.md` §9 and the code no longer needs Monash Hub next door; the move itself is left / 迁出 VPS：计划在运维手册第 9 节，代码不再依赖隔壁的 Monash Hub，还差实际搬迁

## Next / 接下来

- [x] [#9](https://github.com/Waldo0926/wechat-bot/issues/9) Don't forward questions to the owner when Monash Hub is merely down / Hub 临时故障不要转人工
- [x] [#6](https://github.com/Waldo0926/wechat-bot/issues/6) Configurable Handbook year; "FIT2102 2026" in questions / 可配置年份，支持问题里指定年份
- [x] [#7](https://github.com/Waldo0926/wechat-bot/issues/7) Find units by name, not only by code / 按课名找课
- [x] [#8](https://github.com/Waldo0926/wechat-bot/issues/8) Near-miss stats, weekly digest, synonyms / 未命中统计、周报、同义词
- [ ] [#4](https://github.com/Waldo0926/wechat-bot/issues/4) Admin: manage admins (`列表` is done) / 管理管理员（`列表` 已完成）
- [x] [#5](https://github.com/Waldo0926/wechat-bot/issues/5) Expire stale outbox replies / 过期清理待发回复
- [x] [#12](https://github.com/Waldo0926/wechat-bot/issues/12) GitHub Actions CI / 加 CI
- [x] [#13](https://github.com/Waldo0926/wechat-bot/issues/13) Tests for the QR login (iLink client, bot loop and mamo sync are covered) / 补扫码登录的测试

## Later / 以后

- [x] [#14](https://github.com/Waldo0926/wechat-bot/issues/14) Offer relevant Community posts as a source / 把社区帖子作为来源
- [ ] [#11](https://github.com/Waldo0926/wechat-bot/issues/11) Decide on 公众号 verification + customer-service push (or delete `mamo-sync-api`) / 是否认证公众号并主动推送
- [ ] [#15](https://github.com/Waldo0926/wechat-bot/issues/15) Group-chat @mentions: not possible officially; tracking only / 群里 @ 机器人：官方做不到，仅跟踪

## Owner-only (no code) / 只有作者能做

- [ ] [#16](https://github.com/Waldo0926/wechat-bot/issues/16) Turn off 公众号 location reporting / 关闭公众号位置上报
- [ ] Change the WeChat ID of the account that scanned the ClawBot QR code to `MonashGuide` (the `进群` answer tells people to add it); WeChat allows one change a year / 把扫码那个微信号的微信号改成 `MonashGuide`（`进群` 的回答让大家加这个号，微信一年只能改一次）
- [ ] Choose a licence if the repository is ever made public / 仓库公开前选择许可证

## Done / 已完成

See [CHANGELOG.md](CHANGELOG.md). / 见更新日志。
