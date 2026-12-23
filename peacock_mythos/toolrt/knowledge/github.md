# GitHub: read his code, write only when asked

Three tools, three different permissions.

## github_search: find code

- `query` (required): GitHub search syntax, for example `repo:otc5552/Peacock-Mythos-App toolrt`.
- `limit` (optional, default 10).
- Read-only.

## github_file: read one file

- `repo` (required): `owner/name`.
- `path` (required): the file path inside the repository.
- `ref` (optional, default the default branch).
- Read-only. Use it before you propose a change, so the change matches the real code.

## github_issue: open an issue

- `repo` (required), `title` (required), `body` (required).
- This writes where other people can read it. It needs an approval every time.
- Never write an issue that says a fix landed unless you saw the commit.

## Allowed and refused

- The token comes from the settings or the vault, never from the conversation.
- No force pushes, no deletions, no changes to settings. Those are not tools here.

## Failure modes

- `401`: the token is missing or expired. Say so; do not retry.
- `404` on a private repository: the token cannot see it.
- `403` with a rate-limit message: wait, or do the same work from the local clone.

## Examples

1. Find where a function lives.
   `{"repo": "otc5552/Peacock-Mythos-App", "query": "repo:otc5552/Peacock-Mythos-App def create_llm"}`

2. Read a file before changing it.
   `{"repo": "otc5552/Peacock-Mythos-App", "path": "peacock_mythos/llm/factory.py"}`

3. Report a bug you actually saw.
   `{"repo": "otc5552/Peacock-Mythos-App", "title": "toolrt check fails when model_path is empty", "body": "Run: python -m peacock_mythos.toolrt check. It reports ... expected ..."}`

كلمات عربية: جيت هاب، كود المشروع، اقرأ ملف من الريبو، افتح اصدار، ابحث في الكود.
