# Security Policy / 安全策略

## Reporting a vulnerability / 漏洞报告

If you discover a security or privacy issue (such as webhook signature bypass, unauthorized admin command execution, credential exposure, or personal-data leakage), please **do not** open a public GitHub Issue.

Report it privately via GitHub's **Security Advisories** tab on this repository (`Security` → `Report a vulnerability`), including:
- Affected component or route (`mp.py`, `ilink.py`, `pcwx.py`, `web.py`, `brain.py`, `kb.py`, etc.)
- Steps to reproduce or a minimal redacted proof of concept
- Potential impact

## Security and privacy boundaries

- **Webhook & channel authentication**: WeChat Official Account requests validate signatures; `/web/ask` and relay endpoints are restricted to configured origins/tokens.
- **Admin authority**: Only explicitly configured owner/admin IDs can modify Q&As, inspect unanswered queues, or trigger admin actions.
- **Minimal personal data**: User openids and question logs are subject to automatic retention pruning, and any user can erase their stored records by sending `删除我的数据`.
- **No secrets in Git**: Tokens, API keys, `.env` files, `kb.sqlite`, session credentials, and private infrastructure details must never be committed to this repository.
