# Peacock Mythos Android Deployment Report

Date: 2026-12-20

## Original project
Peacock Mythos (github.com/otc5552/Peacock-Mythos-App), GPL-3.0-or-later, Android app based on OpenMinis 1.13 subtree: Kotlin/Compose, Linux sandbox (proot/Alpine), browser automation, tools, persistent memory, provider catalogue, background agent service, accessibility/device integration. Fork: otc5552/peacockMythos, being renamed Peacock-Mythos-App (a pre-existing Peacock-Mythos repo prevented that exact name).

## Changes
- App label Peacock Mythos in all locales; applicationId com.peacockai.mythos. Kotlin package and Gradle namespace intentionally kept (upstream AGENTS.md: never rename them, keeps subtree pullable).
- Launcher icons replaced with Peacock logo (all densities, day/night).
- New first provider in providers.json (all five catalogue copies): peacock-mythos, OpenAI protocol, base http://100.111.86.87:8080/v1, default chat/hands model peacock-mythos-4.4, auth none/key. Editable in app provider settings (custom base URL support already upstream). Streaming is upstream provider behaviour for OpenAI-compatible endpoints.
- Cleartext HTTP already enabled upstream with network security config, required for local/Tailscale endpoint.
- README Peacock Mythos header with attribution; LICENSE/NOTICE/THIRD_PARTY notices preserved.
- Existing .github/workflows/android.yml builds arm64 debug APK (JDK21, NDK r27c, natives, unit tests); artifact renamed PeacockMythos-debug-apk. Workflow file cannot be pushed via integration (403 known), parent must update it in browser; existing workflow in fork already builds APK on push.

## Model integration (verified earlier today)
Peacock Bridge on laptop listens 8080, discovers live llama-server port (62775 at check), /health returned mythos ok HTTP 200, endpoints /v1/chat/completions, /v1/models, /agent/command, Tailscale clients only. Model Peacock Mythos 4.4 at D:\AI\Models\Peacock-Mythos-4.4, context 32768.

## Tests
- Done: architecture inspection, provider JSON validity, string/applicationId edits verified by grep, bridge health verified on laptop.
- Not done locally: Gradle build/unit tests (no JDK21/NDK here, untrusted scripts not run locally per instruction); CI android.yml is the build/test path. On-device install, chat round-trip, permissions, network drop/reconnect: pending APK from CI and user phone test. No success claimed for these.

## Remaining
Rename repo, update workflow artifact name in browser if desired, wait CI, download APK, install, select Peacock Mythos 4.4 provider, test chat/tools/permissions. Adaptive icon foreground still upstream vector; legacy mipmaps replaced.
