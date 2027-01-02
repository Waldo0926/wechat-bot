# Q&A Review Due Checklist / 问答复查到期清单

This checklist tracks curated Q&A entries in `qa/*.json` that need periodic
confirmation by the owner. Answers are never rewritten automatically; update
them only after confirming against current official Monash sources, then move
each item's `review_after` forward to the next annual review date (every
December, e.g. `2027-12-01`).

本清单用于跟踪 `qa/*.json` 中需要由本人定期确认的问答条目。系统不会自动改写任何答案内容，确认最新官方口径后再手动更新，并将对应条目的 `review_after` 顺延至下一次年度复查日期（每年 12 月集中检查，例如 `2027-12-01`）。

Generate the live due list from files or SQLite at any time:

```bash
python -m wxbot qa-reviews --as-of 2027-01-02
python -m wxbot qa-reviews --db --as-of 2027-01-02
```

## Due as of 2027-01-02 (12 items mentioning 2026 only) / 截至 2027-01-02 已到期（12 条仅提及 2026 年）

| File / 文件 | First phrasing / 首个问法 | `review_after` | Reason / 标记原因 |
| --- | --- | --- | --- |
| `qa/mamo-topics.json` | 通识课是什么 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/mamo-topics.json` | 本地生要修哪些MPU | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/mamo-topics.json` | MPU有什么变化 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/mamo-topics.json` | 什么是hurdle | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/mamo-topics.json` | 学校打印机怎么用 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/mamo-topics.json` | 新生签证怎么申请 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/mamo-topics.json` | 怎么注册Monash账号 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/parents-topics.json` | 高考多少分能申请 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/parents-topics.json` | 雅思要多少分 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/parents-topics.json` | 可以申请奖学金吗 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/parents-topics.json` | 学生签证多少钱 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |
| `qa/parents-topics.json` | 一个月生活费大概多少 | `2026-12-01` | Mentions 2026 without 2027 / 仅提及 2026 年 |

## Upcoming annual review (87 items) / 下一次年度复查（87 条）

All remaining 87 entries across `qa/hub-topics.json` (4), `qa/mamo-topics.json`
(58), `qa/parents-topics.json` (18), and `qa/tools-topics.json` (7) carry
`review_after: "2027-12-01"` for the annual December review pass.
