# Peacock Mythos: the newest builds

Replaced on every green build from `main`. Nothing here is a store release.

## Android (arm64-v8a phones)

`app-debug.apk`: debug-signed, so Android asks you to allow installing from this source.

- On a computer: `adb install -r app-debug.apk`
- On the phone: open the downloaded file and allow the install.

## Windows (x64)

Two ways to run it; both carry their own runtime, so no Python is needed on the machine.

- `Peacock Mythos-Desktop-<version>-win-x64.exe`: the installer. Windows SmartScreen says
  "Windows protected your PC" because there is no code-signing certificate; choose
  More info, then Run anyway.
- `Peacock Mythos-Desktop-<version>-win-x64-portable.zip`: unzip anywhere and run
  `Peacock Mythos.exe` inside. Nothing is installed.

## The model

Both apps talk to a model through the `peacock-mythos` provider, which points at
`http://127.0.0.1:8080/v1` by default. Run your `llama-server` on the same machine (or
point the base URL at wherever it runs) in Settings, and the app uses it.

## Checksums

`apk.sha256`, `SHA256SUMS-windows.txt`.
