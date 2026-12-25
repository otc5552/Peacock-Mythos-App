#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The install tool: only a named program, from its own download, verified.

No network and no installs: _run_powershell is replaced with a stub that
writes the file the download step expects and answers the later steps.
"""
import importlib.util, os, re, tempfile
from pathlib import Path

os.environ["PEACOCK_INSTALL_DIR"] = tempfile.mkdtemp(prefix="peacock-install-")
spec = importlib.util.spec_from_file_location("pb", "peacock_bridge.py")
pb = importlib.util.module_from_spec(spec); spec.loader.exec_module(pb)

CHECKS = 0
def check(cond, label):
    global CHECKS
    CHECKS += 1
    assert cond, label

def fake_runner(download_ok=True, run_exit=0, found=True, version="1.2.3"):
    calls = []
    def run(script, timeout=120):
        calls.append(script)
        if "Invoke-WebRequest" in script:
            if not download_ok:
                return 1, "", "404 not found"
            out = re.search(r'-OutFile "([^"]+)"', script).group(1)
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_bytes(b"x" * 2048)
            return 0, "downloaded 2048", ""
        if "Start-Process" in script:
            return 0, "exit %d" % run_exit, ""
        if "Test-Path" in script:
            return 0, "found" if found else "missing", ""
        return 0, version, ""
    return run, calls

# 1) something that is not a vendor link is refused before anything runs
run, calls = fake_runner()
pb._run_powershell = run
check(pb.install_program("C:/Downloads/setup.exe").startswith("error:"),
      "a local path is not a vendor download")
check(calls == [], "nothing ran for a refused request")

# 2) a failed download never reaches the installer
run, calls = fake_runner(download_ok=False)
pb._run_powershell = run
out = pb.install_program("https://vendor.example/app.exe", name="app.exe")
check(out.startswith("error:"), "a failed download is an error")
check(not any("Start-Process" in c for c in calls), "installer never ran")

# 3) the happy path: download, silent install, verify the file
run, calls = fake_runner()
pb._run_powershell = run
out = pb.install_program("https://vendor.example/app.exe", name="app.exe",
                         verify_path="C:/Program Files/App/app.exe")
check("اتسطّب" in out and "موجود" in out, "reports what landed: " + out)
check(any('ArgumentList "/S"' in c for c in calls), "runs silently by default")

# 4) a version command is reported back
run, calls = fake_runner(version="App 4.5.6")
pb._run_powershell = run
out = pb.install_program("https://vendor.example/app.exe", name="app.exe",
                         verify_command="app --version")
check("4.5.6" in out, "the verified version is in the report: " + out)

print("ALL INSTALL TOOL TESTS PASSED (%d checks)" % CHECKS)
