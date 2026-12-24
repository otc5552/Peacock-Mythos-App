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

## Not persisted yet
These flags are produced by Unsloth Studio's launcher, not by
`GemmaAutostart\config.json` (that file has no thread or draft fields). So a
reboot puts the machine back on `-t 6` + draft. To make it durable either set
it in Studio's own settings, or add a logon task that re-applies the line when
it sees `-t 6`.

`scripts/gemma-restore.bat` is the exact original launch line, byte for byte.
`scripts/gemma-tune-t12.bat` is the winning one.
