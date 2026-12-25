# Model settings on the laptop (Dec 24, 2026)

## What is live now
`llama-server` runs with **`-t 12 -tb 12`, no draft model, no `-ngl`**.
Measured on his laptop with `say ok` and `max_tokens=32`:

| setting | prefill tok/s | generation tok/s | total ms | prompt cache |
|---|---|---|---|---|
| original: `-t 6` + `--model-draft` (spec) | 0.54 | **0.157** | 172,857 | 687 |
| `-t 12`, no draft, cold | 1.60 | 2.07 | 10,469 | 0 |
| `-t 12`, no draft, warm (3 runs) | 1.54 / 3.84 / 2.17 | 1.89 / 0.99 / 0.92 | 4,188 / 2,379 / 3,445 | 10 |
| `-t 12` + `-ngl 20` (GPU) | 0.60 | 0.207 | 30,213 | 0 |

Generation went from 0.157 to roughly 1-2 tok/s, prefill from 0.54 to 1.5-3.8.

## Why GPU offload was rejected
`-ngl 20` on the 4 GB Quadro P2000 made it **slower**, not faster: 0.207 tok/s
against 2.07. Each layer moved to the card costs more in PCIe traffic than the
card gives back for a 12B IQ4 model. 24 and 28 layers were not tried because
the direction was already clear and each try costs a model reload.

## What this means for a reply
A real 60-token answer: **35-50 s** (60 / ~1.5 tok/s plus prefill), against
6+ minutes before. A greeting is answered without the model at all (fast path),
measured at 2-329 ms.

## How it stays fast across a reboot
The flags come from Unsloth Studio's launcher, not from
`GemmaAutostart\config.json` (that file has no thread or draft fields), so a
reboot brings the old line back. `scripts/keep-model-fast.ps1` runs at logon
from the Startup folder and does exactly one thing: if the model came back on
the slow line, it restarts it with `-t 12` and no draft. It waits up to five
minutes for the model to appear, logs every run to
`C:\Users\SmarTech\PeacockBridge\keep-model-fast.log`, and if the launch line
is not the one it expects it leaves it alone and logs that instead.

First run on Dec 24 logged `already fast (pid 26028); nothing done`.

What this project puts on his machine, in one place:
- `C:\Users\SmarTech\PeacockBridge\keep-model-fast.ps1` (the script above)
- `...\Start Menu\Programs\Startup\Peacock-KeepModelFast.lnk` (its Startup shortcut)
- `C:\Users\SMarTech\PeacockBridge\keep-model-fast.log` (its log)
- `C:\Users\SMarTech\LaptopBridge\bridge.py` + `.bak` (the queue bridge, updated by the installer or swap-bridge.ps1)
- `C:\Users\SMarTech\PeacockBridge\peacock_bridge.py` + `.bak` (the backend the app talks to)

Remove it with:
```
del "C:\Users\SmarTech\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup\Peacock-KeepModelFast.lnk"
del C:\Users\SmarTech\PeacockBridge\keep-model-fast.ps1
```
(`schtasks` was tried first and refused: creating an onlogon task needs
elevation, the Startup folder does not.)

## The installer that failed, and the swap that worked
`install-bridge-update.ps1` could not update the bridge on this machine:
its download step wrote to `%TEMP%` and `Get-FileHash` then failed to read that
file, so the run refused at the hash check. The same URL downloads fine with
`Invoke-WebRequest` to a plain path. `scripts/swap-bridge.ps1` does the same
job from a file already on disk (pinned hash, compile check, backup, stop only
the pid the heartbeat names, restart) and is what actually shipped the narrowed
guard. Use it when the installer fails the same way.

`scripts/gemma-restore.bat` is the exact original launch line, byte for byte.
`scripts/gemma-tune-t12.bat` is the winning one.

## How to check the four denials, and what a 409 does not prove
The deny list refuses money, outbound messages as him, deletes outside the work
folder, and credential changes, at the executor and at the integration entry
point. Two things are easy to misread later:

- **A live 403 needs a connected integration.** On Dec 24 Gmail was not
  connected, so the same body returned **409 setup_required**, which is the
  honest answer for a disconnected account. It is not evidence either way about
  the deny.
- **The deny itself is covered by `bridge/test_hard_deny.py`** (12 checks, every
  one sending `approved` and `explicit_approved` true) plus the integration
  entry-point checks with `integration_status` stubbed to `ready`.

When Gmail is connected, the first thing to re-run is this exact body against
`POST /integrations/action`; it must come back **403** with nothing sent:

```json
{"integration":"gmail","action":"send_email","approved":true,
 "explicit_approved":true,"args":{"to":"x@example.com","subject":"t","body":"b"}}
```
