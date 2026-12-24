@echo off
rem The launch line this laptop was running before the Dec 24 latency work.
rem Saved byte for byte from the running process; run this to go back.
set EXE=C:\Users\SmarTech\.unsloth\llama.cpp\build\bin\Release\llama-server.exe
set MDL=C:\Users\SmarTech\.cache\huggingface\hub\models--unsloth--gemma-4-12b-it-GGUF\snapshots\fc034cfff751157913579611efad8462ac1be606\gemma-4-12b-it-IQ4_XS.gguf
set DRF=C:\Users\SmarTech\.cache\huggingface\hub\models--unsloth--gemma-4-12b-it-GGUF\snapshots\fc034cfff751157913579611efad8462ac1be606\mtp-gemma-4-12b-it.gguf
set KEY=C:\Users\SmarTech\AppData\Local\GemmaAutostart\secrets\opencode-api-key.txt
taskkill /F /IM llama-server.exe >nul 2>&1
timeout /t 3 /nobreak >nul
powershell -NoProfile -Command "Start-Process -FilePath \"%EXE%\" -ArgumentList '--host 127.0.0.1 --port 8888 -m %MDL% --alias unsloth/gemma-4-12b-it-GGUF -c 16384 --parallel 1 --flash-attn on --no-context-shift --cache-type-k q8_0 --cache-type-v q8_0 --fit on --fit-ctx 16384 --fit-target 512 -t 6 -tb 6 -b 2048 -ub 1024 --load-mode mmap --jinja --reasoning off --cache-prompt --cache-ram 512 --metrics --prio 2 --api-key-file %KEY% --model-draft %DRF% --spec-type draft-mtp --spec-draft-n-max 2' -WindowStyle Hidden"
echo RESTORED
