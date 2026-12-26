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
import os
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


# --- git over SSH: the write path that needs no token at all -----------------


def with_git(auth, fake_git, fn):
    real = (pb._run_git, pb._api_json, pb._github_auth_method)
    pb._run_git = fake_git
    pb._api_json = fake_api
    pb._github_auth_method = lambda: auth
    CALLS.clear()
    try:
        return fn()
    finally:
        pb._run_git, pb._api_json, pb._github_auth_method = real


def git_ok(argv, cwd, timeout=180):
    if argv[0] == "rev-parse":
        return 0, "a" * 40, ""
    return 0, "", ""


def check_a_branch_goes_over_git_when_there_is_no_token():
    """auth_method git_ssh means clone -> checkout -> commit -> push, and the
    GitHub API is never touched."""
    calls = []

    def fake(argv, cwd, timeout=180):
        calls.append(list(argv))
        return git_ok(argv, cwd, timeout)

    def run():
        code, out = pb._integration_execute(
            "github", "create_branch",
            {"owner": "otc5552", "repo": "demo", "branch": "ssh-1"}, "C")
        assert code < 400, out
        assert out["auth_method"] == "git_ssh", out
        assert out["data"]["sha"] == "a" * 40, out
        assert out["data"]["ref"] == "refs/heads/ssh-1", out
        assert out["data"]["pushed"] is True, out
        assert CALLS == [], "the API must not be called for a git write: %s" % CALLS
        verbs = []
        for c in calls:
            i = 0
            while i + 1 < len(c) and c[i] == "-c":
                i += 2
            verbs.append(c[i])
        assert verbs == ["clone", "checkout", "commit", "diff", "rev-parse", "push"], calls
        assert calls[-1][-1] == "HEAD:refs/heads/ssh-1", calls[-1]
        assert calls[0][-2].startswith("git@github.com:otc5552/demo.git"), calls[0]
    return with_git("git_ssh", fake, run)


def check_put_file_over_git_writes_the_real_content():
    seen = {}

    def fake(argv, cwd, timeout=180):
        if argv[0] == "add":
            path = os.path.join(cwd, argv[-1])
            with open(path, encoding="utf-8") as fh:
                seen["content"] = fh.read()
            seen["argv"] = list(argv)
        return git_ok(argv, cwd, timeout)

    def run():
        code, out = pb._integration_execute(
            "github", "put_file",
            {"owner": "otc5552", "repo": "demo", "path": "notes/ssh.txt",
             "content": "written by git, no token", "branch": "ssh-1"}, "C")
        assert code < 400, out
        assert seen.get("content") == "written by git, no token", seen
        assert seen["argv"][-1] == "notes/ssh.txt", seen
        assert out["data"]["path"] == "notes/ssh.txt", out
        assert CALLS == [], "the API must not be called for a git write"
    return with_git("git_ssh", fake, run)


def check_a_failing_key_is_reported_not_hidden():
    """No key: the honest answer is the git error, never a fake success."""
    def fake(argv, cwd, timeout=180):
        if argv[0] == "clone":
            return 128, "", "git@github.com: Permission denied (publickey)."
        return git_ok(argv, cwd, timeout)

    def run():
        code, out = pb._integration_execute(
            "github", "create_branch",
            {"owner": "otc5552", "repo": "demo", "branch": "ssh-2"}, "C")
        assert code >= 400, out
        assert out["failed_step"] == "clone", out
        assert out["auth_method"] == "git_none", out
        assert len(out["attempts"]) == 2, out
        assert "publickey" in out["attempts"][0]["detail"], out
        assert CALLS == [], "no API call may go out when git cannot reach the repo"
    return with_git("none", fake, run)


def check_a_path_outside_the_repo_is_refused():
    calls = []

    def fake(argv, cwd, timeout=180):
        calls.append(list(argv))
        return git_ok(argv, cwd, timeout)

    def run():
        for bad in ("../secrets.txt", "/etc/passwd", "a/../../b"):
            code, out = pb._integration_execute(
                "github", "put_file",
                {"owner": "otc5552", "repo": "demo", "path": bad, "content": "x"}, "C")
            assert code == 400, (bad, out)
        assert calls == [], "nothing may run for a path outside the repo"
    return with_git("git_ssh", fake, run)


def check_issues_still_need_an_api_login():
    """SSH writes code; an issue or a PR has no git route, and says so."""
    def fake(argv, cwd, timeout=180):
        return git_ok(argv, cwd, timeout)

    def run():
        for action, args in (
            ("create_issue", {"title": "x"}),
            ("create_pull", {"head": "b"}),
        ):
            code, out = pb._integration_execute(
                "github", action, dict(args, owner="otc5552", repo="demo"), "C")
            assert code == 409, (action, out)
            assert out["auth_method"] == "git_ssh", out
            assert CALLS == [], "no API call may go out without a token"
    return with_git("git_ssh", fake, run)


def check_https_is_tried_first_when_that_is_what_works():
    """On his laptop git holds an HTTPS credential and no SSH key: the order
    must follow the detected method, not a hardcoded SSH URL."""
    order = []

    def fake(argv, cwd, timeout=180):
        if argv[0] == "clone":
            order.append(argv[-2])
        return git_ok(argv, cwd, timeout)

    def run():
        code, out = pb._integration_execute(
            "github", "create_branch",
            {"owner": "otc5552", "repo": "demo", "branch": "h-1"}, "C")
        assert code < 400, out
        assert order and order[0].startswith("https://github.com/otc5552/demo.git"), order
        assert out["data"]["transport"] == "https", out
        assert out["auth_method"] == "git_https", out
    return with_git("git_https", fake, run)


# --- the write side of the secret rule -------------------------------------


def check_a_token_in_the_content_is_refused():
    """A public repo leaks on push, so the secret must never reach a commit."""
    calls = []

    def fake(argv, cwd, timeout=180):
        calls.append(list(argv))
        return git_ok(argv, cwd, timeout)

    def run():
        for content in (
            "token: ghp_" + "a" * 24,
            "api_key = sk-" + "b" * 24,
            "password = hunter2hunter2",
            "-----BEGIN RSA PRIVATE KEY-----",
            "كلمة السر: 12345678",
        ):
            code, out = pb._integration_execute(
                "github", "put_file",
                {"owner": "otc5552", "repo": "demo", "path": "notes/ok.txt",
                 "content": content}, "C")
            assert code == 403, (content, out)
            assert out["status"] == "refused", out
            assert "فيه سر" in out["error"], out
            assert content not in json.dumps(out, ensure_ascii=False), "the secret must not be echoed back"
        assert calls == [], "nothing may be cloned for a refused file"
        assert CALLS == []
    return with_git("git_https", fake, run)


def check_a_secret_path_is_refused():
    def fake(argv, cwd, timeout=180):
        return git_ok(argv, cwd, timeout)

    def run():
        for path in (".env", "config/.env.local", "deploy/key.pem", "certs/server.key",
                     "secrets/db.txt", "id_rsa", "my-token.txt", "credentials.json"):
            code, out = pb._integration_execute(
                "github", "put_file",
                {"owner": "otc5552", "repo": "demo", "path": path, "content": "hello"}, "C")
            assert code == 403, (path, out)
            assert out["rule"] == "secret-path", (path, out)
    return with_git("git_https", fake, run)


def check_a_normal_file_still_goes_through():
    def fake(argv, cwd, timeout=180):
        return git_ok(argv, cwd, timeout)

    def run():
        code, out = pb._integration_execute(
            "github", "put_file",
            {"owner": "otc5552", "repo": "demo", "path": "notes/readme.txt",
             "content": "hello from peacock, no secrets here"}, "C")
        assert code < 400, out
    return with_git("git_https", fake, run)


def check_the_staged_scan_stops_a_push():
    """Belt and braces: even if the file we wrote looks clean, a staged file
    that carries a secret stops the whole push."""
    order = []

    def fake(argv, cwd, timeout=180):
        verb = argv[0]
        if verb == "diff":
            order.append("diff")
            return 0, "notes/leak.txt", ""
        if verb == "push":
            order.append("push")
        if verb == "rev-parse":
            return 0, "b" * 40, ""
        return 0, "", ""

    real_staged = pb._staged_secret

    def fake_staged(repo_dir):
        return {"rule": "secret-content", "reason": "محتوى فيه نمط سر: notes/leak.txt"}

    pb._staged_secret = fake_staged
    try:
        def run():
            code, out = pb._integration_execute(
                "github", "put_file",
                {"owner": "otc5552", "repo": "demo", "path": "notes/clean.txt",
                 "content": "nothing secret"}, "C")
            assert code == 403, out
            assert out["rule"] == "secret-content", out
            assert "push" not in order, "a secret in the commit must stop the push: %s" % order
        return with_git("git_https", fake, run)
    finally:
        pb._staged_secret = real_staged


def check_my_repos_falls_back_to_the_public_list():
    """No login: list the real public repos instead of guessing a name."""
    seen = {}

    def fake(url, method="GET", payload=None, headers=None, timeout=25):
        seen["url"] = url.replace("https://api.github.com/", "")
        return 200, [{"name": "demo", "full_name": "otc5552/demo",
                      "html_url": "https://github.com/otc5552/demo"}]

    real_api, real_auth = pb._api_json, pb._github_auth_method
    pb._api_json = fake
    pb._github_auth_method = lambda: "none"
    try:
        code, out = pb._integration_execute("github", "my_repos", {}, "A")
        assert code == 200, out
        assert out["public_fallback"] is True, out
        assert out["action"] == "my_repos", out
        assert seen["url"].startswith("users/otc5552/repos"), seen
        assert out["data"] and out["data"][0]["full_name"] == "otc5552/demo", out
    finally:
        pb._api_json, pb._github_auth_method = real_api, real_auth


def check_a_write_to_main_becomes_a_branch():
    """main is never written directly, over either transport."""
    calls = []

    def fake_git(argv, cwd, timeout=180):
        calls.append(list(argv))
        return git_ok(argv, cwd, timeout)

    def run_git_side():
        code, out = pb._integration_execute(
            "github", "put_file",
            {"owner": "otc5552", "repo": "demo", "path": "notes/a.txt",
             "content": "hello", "branch": "main"}, "C")
        assert code < 400, out
        pushed = [c for c in calls if c[0] == "push"]
        assert pushed and "refs/heads/main" not in pushed[0][-1], pushed
        assert pushed[0][-1].startswith("HEAD:refs/heads/peacock/"), pushed
        assert out["data"]["protected_branch_avoided"] is True, out
    with_git("git_https", fake_git, run_git_side)

    def run_api_side():
        code, out = pb._integration_execute(
            "github", "put_file",
            {"owner": "otc5552", "repo": "demo", "path": "notes/a.txt",
             "content": "hello", "branch": "main"}, "C")
        assert code < 400, out
        puts = [c for c in CALLS if c["method"] == "PUT"]
        assert puts and puts[0]["payload"]["branch"].startswith("peacock/"), puts
        refs = [c for c in CALLS if c["url"].endswith("/git/refs")]
        assert refs, "a working branch must be created first: %s" % CALLS
        assert refs[0]["payload"]["ref"].startswith("refs/heads/peacock/"), refs
        assert refs[0]["payload"]["sha"], refs
    with_git("env_token", fake_git, run_api_side)


CHECKS = [check_create_branch, check_put_file, check_create_pull,
          check_missing_branch_is_refused, check_not_connected_says_so,
          check_the_agent_routes_a_branch_request_to_the_write,
          check_the_agent_routes_a_commit_request_to_put_file,
          check_the_agent_routes_a_pull_request_request,
          check_a_commit_question_is_still_a_read,
          check_his_own_repo_runs_without_a_card,
          check_a_write_to_someone_elses_repo_is_refused_at_the_executor,
          check_a_branch_goes_over_git_when_there_is_no_token,
          check_put_file_over_git_writes_the_real_content,
          check_a_failing_key_is_reported_not_hidden,
          check_a_path_outside_the_repo_is_refused,
          check_issues_still_need_an_api_login,
          check_https_is_tried_first_when_that_is_what_works,
          check_a_token_in_the_content_is_refused,
          check_a_secret_path_is_refused,
          check_a_normal_file_still_goes_through,
          check_the_staged_scan_stops_a_push,
          check_my_repos_falls_back_to_the_public_list,
          check_a_write_to_main_becomes_a_branch]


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
