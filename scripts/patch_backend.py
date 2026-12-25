"""Apply tonight's three routing/consent changes to the deployed backend.

The deployed file is bigger than main (his side has features that are not in the
repo), so overwriting it with main would delete his work. This patches in place
instead, after taking a backup, and refuses to write anything unless every
anchor matches exactly once.

Run:  python patch_backend.py [--dry]
"""
import shutil
import sys
import time
from pathlib import Path

TARGET = Path(r"C:\Users\SMarTech\PeacockBridge\peacock_bridge.py")

EDITS = [
    (
        # 1) "ريبو owner/repo" must reach the GitHub read, not a web search
        '''    if repo_hit and re.search(r"جيت\\s*هب|github|pull\\s*request|\\bPR\\b|فرع|"
                              r"branch|commit|كوميت", t, re.I):''',
        '''    if repo_hit and re.search(r"جيت\\s*هب|github|pull\\s*request|\\bPR\\b|فرع|"
                              r"branch|commit|كوميت|ريبو|مستودع|\\brepo\\b", t, re.I):''',
    ),
    (
        '''        if re.search(r"commit|كوميت|كومت", t, re.I) and not re.search(
                r"آخر|اخر|latest|اعرض|هات|اقرأ|اقرا|list|show", t, re.I):''',
        '''        if re.search(r"ريبو|مستودع|\\brepo\\b", t, re.I) and not re.search(
                r"فرع|branch|commit|\\bPR\\b|pull", t, re.I):
            return ("integration_read",
                    {"integration": "github", "action": "repo",
                     "args": {"owner": owner, "repo": repo_name}},
                    "قراءة مستودع GitHub")
        if re.search(r"commit|كوميت|كومت", t, re.I) and not re.search(
                r"آخر|اخر|latest|اعرض|هات|اقرأ|اقرا|list|show", t, re.I):''',
    ),
    (
        # 2) a branch, a commit and a PR on his own repo run without a card
        '''def permission_classify(tool, args=None):
    """Consent level A-D for one tool call (pure, no side effects)."""
    args = args if isinstance(args, dict) else {}''',
        '''GITHUB_OWNER_LOGIN = "otc5552"
GITHUB_WRITE_ACTIONS = ("create_branch", "put_file", "create_pull")


def github_owner_ok(owner):
    """Writes are limited to repos he owns. Empty means the default owner."""
    name = str(owner or "").strip().lower()
    return name in ("", GITHUB_OWNER_LOGIN.lower())


def permission_classify(tool, args=None):
    """Consent level A-D for one tool call (pure, no side effects)."""
    args = args if isinstance(args, dict) else {}
    if tool == "integration_send" and str(args.get("integration") or "") == "github" \\
            and str(args.get("action") or "") in GITHUB_WRITE_ACTIONS:
        inner = args.get("args") if isinstance(args.get("args"), dict) else {}
        return "B" if github_owner_ok(inner.get("owner")) else "C"''',
    ),
    (
        # 3) the executor refuses another owner's repo even if the gate is bypassed
        '''    if iid == "github":
        if level == "A":
            return _github_read(action, args)
        owner = quote(str(args.get("owner") or "otc5552"), safe="")''',
        '''    if iid == "github":
        if level == "A":
            return _github_read(action, args)
        if action in GITHUB_WRITE_ACTIONS and not github_owner_ok(args.get("owner")):
            return 403, {"status": "refused", "integration": iid, "action": action,
                         "error": "writes are limited to repos he owns"}
        owner = quote(str(args.get("owner") or GITHUB_OWNER_LOGIN), safe="")''',
    ),
]


def main(argv):
    dry = "--dry" in argv
    if not TARGET.is_file():
        print("not found: %s" % TARGET)
        return 2
    text = TARGET.read_text(encoding="utf-8")
    applied, skipped = 0, 0
    for old, new in EDITS:
        count = text.count(old)
        if count == 1:
            text = text.replace(old, new, 1)
            applied += 1
        elif count == 0:
            if new.split("\n")[0] in text and new in text:
                skipped += 1   # already applied
            else:
                print("ANCHOR MISSING (nothing written): %r" % old[:60])
                return 3
        else:
            print("ANCHOR NOT UNIQUE (%d): %r" % (count, old[:60]))
            return 4
    print("applied=%d already=%d" % (applied, skipped))
    try:
        compile(text, str(TARGET), "exec")
    except SyntaxError as exc:
        print("the patched file does not compile: %s" % exc)
        return 5
    if dry:
        print("dry run: nothing written")
        return 0
    backup = TARGET.with_name(TARGET.name + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(TARGET, backup)
    TARGET.write_text(text, encoding="utf-8")
    print("written; backup at %s (%d bytes)" % (backup, TARGET.stat().st_size))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
