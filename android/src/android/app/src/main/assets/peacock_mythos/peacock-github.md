---
name: peacock-github
description: Work on the user's GitHub repositories, issues, pull requests, Actions and releases. Use when the user asks about GitHub or their code online.
metadata:
  version: "1.0.0"
---

# GitHub

Work as the user on GitHub through the connected GitHub connector
(Settings → Connectors → GitHub) or, when the connector is not set up,
through the in-app browser signed in by the user.

Rules:
- NEVER ask the user to paste a GitHub token, password or code in chat.
  Sign-in is the user's own tap on GitHub's page (device flow / OAuth).
- Reading (repos, files, issues, PRs, Actions status, releases) is free.
- Writing is sensitive: pushing, merging, publishing a release, closing
  issues/PRs, changing visibility or settings — show exactly what will
  change and only do it after the user approves in this chat.
- Before pushing, check the branch head and preserve other people's work.
- After a change, read it back and report the commit/release link.
- Private repositories stay private unless the user explicitly says otherwise.
