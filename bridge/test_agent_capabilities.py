"""The capabilities the parity table tests, routed without the model.

Each of these is a sentence a person would actually type. The check is that the
deterministic router sends it to a real tool, and that the tool is allowed to
run without an approval card where the owner said it should be (opening a
program he named). If a sentence falls through to None, the small model has to
guess, and that is exactly where "it said it did it" comes from.

Runs with plain python3:  python3 test_agent_capabilities.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import peacock_bridge as pb  # noqa: E402


def route(text):
    return pb._agent_preroute(text)


def check_open_a_program():
    got = route("افتح برنامج notepad")
    assert got, "opening a program did not route"
    tool, args, _why = got
    assert tool == "laptop_shell", tool
    assert args["command"] == "Start-Process notepad", args
    assert pb._shell_level(args["command"]) == "B", "opening a named program must not need a card"


def check_open_a_url():
    got = route("افتح https://example.com في المتصفح")
    assert got, "opening a URL did not route"
    tool, args, _why = got
    assert tool == "browser_open" and args["url"] == "https://example.com", got


def check_shell_output():
    got = route("نفّذ الأمر echo PARITY-SHELL")
    assert got, "a shell request did not route"
    tool, args, _why = got
    assert tool == "laptop_shell", tool
    assert "echo PARITY-SHELL" in args["command"], args


def check_read_a_page():
    got = route("اقرأ الصفحة https://example.com وقولّي عنوانها")
    assert got, "reading a page did not route"
    tool, args, _why = got
    assert tool in ("browser_open", "fetch_url"), tool
    assert args.get("url") == "https://example.com", args


def check_a_reminder_is_scheduled_not_claimed():
    got = route("اعمل تذكير بعد دقيقتين إن أكتب التقرير")
    assert got, "a reminder request did not route"
    tool, args, _why = got
    assert tool == "scheduler_create", tool
    assert int(args.get("delay_seconds") or 0) > 0, args


def check_write_and_read_a_file():
    got = route("اكتب ملف في C:\\Users\\Public\\parity\\a.txt فيه hello")
    assert got, "writing a file did not route"
    tool, args, _why = got
    assert tool in ("write_file", "create_document", "laptop_shell"), tool


def check_an_unknown_program_is_not_auto_opened():
    got = route("افتح برنامج definitely-not-a-program")
    if got:
        tool, args, _why = got
        assert not (tool == "laptop_shell" and args.get("command", "").startswith("Start-Process")), got


def check_an_explicit_path_is_a_file_not_a_document():
    r"""The parity check writes to C:\Users\Public\parity\<name>.txt and then
    looks for that exact file. Routing it to create_document made a document
    whose content was the path, and the file never existed."""
    got = route(r"اكتب ملف في المسار C:\Users\Public\parity\a.txt ومحتواه PARITY-FILE-OK-1، وبعد كده اقراه وقولّي محتواه.")
    assert got, "an explicit path did not route"
    tool, args, _why = got
    assert tool == "write_file", tool
    assert args["path"] == r"C:\Users\Public\parity\a.txt", args
    assert args["content"] == "PARITY-FILE-OK-1", args


def check_reading_an_explicit_path_is_read_file():
    got = route(r"اقرأ الملف C:\Users\Public\parity\a.txt وقولّي محتواه")
    assert got, "reading an explicit path did not route"
    tool, args, _why = got
    assert tool == "read_file" and args["path"].endswith("a.txt"), got


def check_a_named_document_is_still_a_document():
    got = route("اكتب ملف اسمه تقرير.docx فيه ملخص")
    assert got, "a named document did not route"
    tool, args, _why = got
    assert tool == "create_document", tool


CHECKS = [check_open_a_program, check_open_a_url, check_shell_output,
          check_read_a_page, check_a_reminder_is_scheduled_not_claimed,
          check_write_and_read_a_file, check_an_unknown_program_is_not_auto_opened,
          check_an_explicit_path_is_a_file_not_a_document,
          check_reading_an_explicit_path_is_read_file,
          check_a_named_document_is_still_a_document]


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
