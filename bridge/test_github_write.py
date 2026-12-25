"""GitHub writes: a branch, a file commit, and a pull request, without ever
returning the credential.

These are the actions the parity table tests (capability 4: read a repo, create
a branch and a commit, open a pull request). They are checked here against a
fake GitHub so the shape of every request is pinned before it ever runs on his
account.

Runs with plain python3:  python3 test_github_write.py
"""
import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import peacock_bridge as pb  # noqa: E402

CALLS = []


def fake_api(url, method="GET", payload=None, headers=None, timeout=25):
    CALLS.append({"url": url.replace("https://api.github.com/", ""),
                  "method": method, "payload": payload})
    if url.endswith("/repos/otc5552/demo"):
        return 200, {"default_branch": "main", "full_name": "otc5552/demo"}
    if "/git/ref/heads/" in url:
        return 200, {"object": {"sha": "abc123def456"}}
    if url.endswith("/git/refs"):
        return 201, {"ref": payload.get("ref"), "object": {"sha": payload.get("sha")}}
    if "/contents/" in url:
        return 201, {"content": {"path": "parity.txt"}, "commit": {"sha": "c0ffee"}}
    if url.endswith("/pulls"):
        return 201, {"html_url": "https://github.com/otc5552/demo/pull/7", "number": 7}
    return 404, {"error": "unexpected url in test"}


def with_fake_auth(fn):
    real_api, real_auth = pb._api_json, pb._github_auth_method
    pb._api_json = fake_api
    pb._github_auth_method = lambda: "env_token"
    CALLS.clear()
    try:
        return fn()
    finally:
        pb._api_json, pb._github_auth_method = real_api, real_auth


def check_create_branch():
    def run():
        code, out = pb._integration_execute(
            "github", "create_branch",
            {"owner": "otc5552", "repo": "demo", "branch": "parity-test"}, "C")
        assert code < 400, out
        assert out["data"]["ref"] == "refs/heads/parity-test", out
        posts = [c for c in CALLS if c["method"] == "POST"]
        assert len(posts) == 1, CALLS
        assert posts[0]["payload"] == {"ref": "refs/heads/parity-test", "sha": "abc123def456"}, posts
        assert any("/git/ref/heads/main" in c["url"] for c in CALLS), "the base sha must be resolved from the default branch"
        assert "Bearer" not in json.dumps(out), "no credential may leak into the result"
    return with_fake_auth(run)


def check_put_file():
    def run():
        code, out = pb._integration_execute(
            "github", "put_file",
            {"owner": "otc5552", "repo": "demo", "branch": "parity-test",
             "path": "notes/parity.txt", "content": "hello from parity",
             "message": "parity: add a file"}, "C")
        assert code < 400, out
        put = [c for c in CALLS if c["method"] == "PUT"]
        assert len(put) == 1, CALLS
        body = put[0]["payload"]
        assert body["branch"] == "parity-test", body
        assert base64.b64decode(body["content"]).decode() == "hello from parity", body
        assert body["message"] == "parity: add a file", body
        assert "/contents/notes/parity.txt" in put[0]["url"], put[0]["url"]
    return with_fake_auth(run)


def check_create_pull():
    def run():
        code, out = pb._integration_execute(
            "github", "create_pull",
            {"owner": "otc5552", "repo": "demo", "head": "parity-test",
             "base": "main", "title": "parity check"}, "C")
        assert code < 400, out
        assert out["data"]["html_url"].endswith("/pull/7"), out
        post = [c for c in CALLS if c["method"] == "POST"][0]
        assert post["payload"]["head"] == "parity-test", post
        assert post["payload"]["base"] == "main", post
    return with_fake_auth(run)


def check_missing_branch_is_refused():
    def run():
        code, out = pb._integration_execute(
            "github", "create_branch", {"owner": "otc5552", "repo": "demo"}, "C")
        assert code == 400 and "branch required" in json.dumps(out), out
        assert CALLS == [], "nothing may be sent when the input is incomplete"
    return with_fake_auth(run)


def check_not_connected_says_so():
    real_api, real_auth = pb._api_json, pb._github_auth_method
    pb._api_json = fake_api
    pb._github_auth_method = lambda: "none"
    CALLS.clear()
    try:
        code, out = pb._integration_execute(
            "github", "create_pull",
            {"owner": "otc5552", "repo": "demo", "head": "b"}, "C")
        text = json.dumps(out, ensure_ascii=False)
        assert code >= 400, out
        assert "setup" in text.lower() or "github" in text.lower(), text
        assert CALLS == [], "no call may go out without a credential"
    finally:
        pb._api_json, pb._github_auth_method = real_api, real_auth


def check_the_agent_routes_a_branch_request_to_the_write():
    """A request that says "branch" is a write, not a repo summary."""
    pre = pb._agent_preroute("اعمل فرع اسمه parity-test على otc5552/laptop-bridge")
    assert pre, "preroute did not fire"
    tool, args, _why = pre
    assert tool == "integration_send", tool
    assert args.get("action") == "create_branch", args
    assert args["args"].get("branch") == "parity-test", args
    assert args["args"].get("repo") == "laptop-bridge", args


def check_the_agent_routes_a_commit_request_to_put_file():
    pre = pb._agent_preroute(
        "اعمل commit في otc5552/laptop-bridge فيه ملف parity.txt مكتوب فيه hello")
    assert pre, "preroute did not fire"
    tool, args, _why = pre
    assert tool == "integration_send" and args.get("action") == "put_file", args
    assert args["args"].get("path") == "parity.txt", args
    assert "hello" in args["args"].get("content", ""), args


def check_the_agent_routes_a_pull_request_request():
    pre = pb._agent_preroute("افتح PR من parity-test على otc5552/laptop-bridge")
    assert pre, "preroute did not fire"
    tool, args, _why = pre
    assert tool == "integration_send" and args.get("action") == "create_pull", args
    assert args["args"].get("head") == "parity-test", args


def check_a_commit_question_is_still_a_read():
    """The greedy branch must not turn a question into a write."""
    pre = pb._agent_preroute("GitHub: latest commit title in otc5552/Peacock-Mythos-App")
    tool, args, _why = pre
    assert args.get("action") == "commits", args


def check_his_own_repo_runs_without_a_card():
    """He asked not to be asked before things run on his machine. A branch, a
    commit and a pull request on HIS repo execute; another owner's repo still
    gets a card, and email is untouched."""
    for action in ("create_branch", "put_file", "create_pull"):
        level = pb.permission_classify("integration_send", {
            "integration": "github", "action": action,
            "args": {"owner": "otc5552", "repo": "demo"}})
        assert level == "B", (action, level)
    default_owner = pb.permission_classify("integration_send", {
        "integration": "github", "action": "create_branch", "args": {"repo": "demo"}})
    assert default_owner == "B", default_owner
    other = pb.permission_classify("integration_send", {
        "integration": "github", "action": "create_branch",
        "args": {"owner": "someone-else", "repo": "demo"}})
    assert other == "C", "another owner's repo must still need a card: %s" % other
    mail = pb.permission_classify("integration_send", {
        "integration": "gmail", "action": "send_email", "args": {}})
    assert mail == "C", "email is not a repo write and keeps its card: %s" % mail


def check_a_write_to_someone_elses_repo_is_refused_at_the_executor():
    code, out = pb._integration_execute(
        "github", "create_pull",
        {"owner": "someone-else", "repo": "demo", "head": "b"}, "C")
    assert code == 403, out
    assert "limited to repos he owns" in json.dumps(out), out


CHECKS = [check_create_branch, check_put_file, check_create_pull,
          check_missing_branch_is_refused, check_not_connected_says_so,
          check_the_agent_routes_a_branch_request_to_the_write,
          check_the_agent_routes_a_commit_request_to_put_file,
          check_the_agent_routes_a_pull_request_request,
          check_a_commit_question_is_still_a_read,
          check_his_own_repo_runs_without_a_card,
          check_a_write_to_someone_elses_repo_is_refused_at_the_executor]


def main():
    failed = 0
    for check in CHECKS:
        try:
            check()
            print("PASS %s" % check.__name__)
        except Exception as exc:
            failed += 1
            print("FAIL %s: %s: %s" % (check.__name__, type(exc).__name__, exc))
    print("%d/%d passed" % (len(CHECKS) - failed, len(CHECKS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
