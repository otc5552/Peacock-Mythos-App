"""Measure a GGUF model on this laptop without touching the one he uses.

It starts its own llama-server on a spare port, asks three things (a greeting, a
32-token answer, a 60-token answer), reads the server's own timings for prefill
and generation speed, prints one table, and kills the server it started. The
model on port 8888 is never stopped, restarted or reconfigured.

    python bench_model.py --model C:\\path\\to\\model.gguf
    python bench_model.py --model ... --port 8899 --threads 12

The key: llama-server needs one. This reads the same key file the backend uses
and never prints it - only status codes and timings come out.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

LLAMA = Path(r"C:\Users\SMarTech\.unsloth\llama.cpp\build\bin\Release\llama-server.exe")
KEY_FILE = (
    Path(os.environ.get("LOCALAPPDATA", "")) / "GemmaAutostart" / "secrets" / "opencode-api-key.txt"
)

PROMPTS = [
    ("greeting", "سلام", 8),
    ("short", "قول جملة واحدة عن القاهرة", 32),
    ("long", "اشرح في فقرة قصيرة إيه الفرق بين الذاكرة والقرص الصلب", 60),
]


def key():
    try:
        return KEY_FILE.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""


def call(port, token, message, max_tokens, timeout=600):
    body = json.dumps(
        {
            "model": "bench",
            "stream": False,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": message}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    if token:
        req.add_header("Authorization", "Bearer " + token)
    started = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    wall = time.time() - started
    timings = payload.get("timings") or {}
    usage = payload.get("usage") or {}
    return {
        "wall_s": round(wall, 2),
        "prefill_tok_s": round(float(timings.get("prompt_per_second") or 0), 2),
        "gen_tok_s": round(float(timings.get("predicted_per_second") or 0), 2),
        "prompt_tokens": timings.get("prompt_n") or usage.get("prompt_tokens"),
        "completion_tokens": timings.get("predicted_n") or usage.get("completion_tokens"),
        "reply": (payload.get("choices") or [{}])[0].get("message", {}).get("content", "")[:120],
    }


def wait_ready(port, token, seconds=300):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/health")
            if token:
                req.add_header("Authorization", "Bearer " + token)
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(3)
    return False


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--port", type=int, default=8899)
    parser.add_argument("--threads", type=int, default=12)
    parser.add_argument("--ctx", type=int, default=4096)
    parser.add_argument("--keep", action="store_true", help="leave the server running")
    args = parser.parse_args(argv)

    model = Path(args.model)
    if not model.is_file():
        print(f"model not found: {model}")
        return 2
    if not LLAMA.is_file():
        print(f"llama-server not found: {LLAMA}")
        return 2
    token = key()

    argv_llama = [
        str(LLAMA),
        "--host",
        "127.0.0.1",
        "--port",
        str(args.port),
        "-m",
        str(model),
        "--alias",
        "bench",
        "-c",
        str(args.ctx),
        "--parallel",
        "1",
        "--flash-attn",
        "on",
        "--jinja",
        "--reasoning",
        "off",
        "-t",
        str(args.threads),
        "-tb",
        str(args.threads),
        "--metrics",
    ]
    if KEY_FILE.is_file():
        argv_llama += ["--api-key-file", str(KEY_FILE)]
    print(f"starting: {model.name}")
    proc = subprocess.Popen(argv_llama, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_ready(args.port, token):
            print("the server did not become ready; nothing measured")
            return 3
        rows = []
        for name, prompt, max_tokens in PROMPTS:
            try:
                result = call(args.port, token, prompt, max_tokens)
            except Exception as exc:
                rows.append((name, "FAILED", f"{type(exc).__name__}: {exc}"))
                continue
            rows.append((name, result["wall_s"], result))
            time.sleep(1)
        print("")
        print("| case | wall s | prefill tok/s | gen tok/s | prompt tok | out tok |")
        print("| --- | --- | --- | --- | --- | --- |")
        for name, _wall, data in rows:
            if isinstance(data, str):
                print(f"| {name} | - | - | - | - | {data} |")
            else:
                print(
                    "| {} | {} | {} | {} | {} | {} |".format(
                        name,
                        data["wall_s"],
                        data["prefill_tok_s"],
                        data["gen_tok_s"],
                        data["prompt_tokens"],
                        data["completion_tokens"],
                    )
                )
        return 0
    finally:
        if not args.keep:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except Exception:
                proc.kill()
            print("stopped the benchmark server; the model on 8888 was never touched")


if __name__ == "__main__":
    sys.exit(main())
