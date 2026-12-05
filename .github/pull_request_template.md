## Summary / 摘要

<!-- Describe what changed and why. / 说明改动内容与原因。 -->

## Linked Issue / 关联 Issue

<!-- Use `Closes #123` or `N/A`. -->
Closes #

## Verification & Sync / 验证与文档同步

- [ ] `.venv/bin/python -m pytest -q` passed / 单元测试通过
- [ ] `ruff check --select E9,F .` passed / Ruff 检查通过
- [ ] `python -m wxbot eval` run when routing/matching/LLM logic changed (or `N/A`) / 如涉及路由或匹配逻辑，已跑离线评测（或 `N/A`）
- [ ] `CHANGELOG.md`, `TODO.md`, `README*`, and `docs/OPERATIONS*.md` / `docs/ARCHITECTURE.md` synchronized (or `N/A`) / 变更日志、待办与文档已同步（或 `N/A`）
- [ ] Checked diff for secrets, tokens, `kb.sqlite`, user openids, or private infrastructure details / 已核查无密钥、用户数据或私网信息泄露
- [ ] After merge: verified deployed SHA, `/health`, and affected reply route (or `N/A`) / 合并后核对上线 SHA、`/health` 与受影响链路（或 `N/A`）

## Notes / 备注

<!-- Mention skipped checks, rollout risks, or follow-up Issues. / 说明跳过项、风险或后续 Issue。 -->
