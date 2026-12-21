#!/usr/bin/env bash
# Build everything the Gradle build needs but does not build itself:
#   rclone.aar (gomobile, deps/rclone-mobile)        -> app/libs/rclone.aar
# Peacock Mythos: the proot binary and the Alpine root file system are gone. The
# phone is a client of the laptop over the bridge and carries no Linux runtime of
# its own, so there is nothing to build for one. rclone.aar stays: it is the
# account's backup and public-watch sync.
#
#   bash scripts/android/build-natives.sh [--force]
set -euo pipefail

force=0
for arg in "$@"; do
  case "$arg" in
    --force) force=1 ;;
    -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option $arg (try --help)" >&2; exit 2 ;;
  esac
done
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
ASSETS="$NM_APP_MAIN/assets"
JNI="$NM_APP_MAIN/jniLibs/arm64-v8a"
LIBS="$NM_GRADLE_DIR/app/libs"
ALIGNMENT_CHECK="$NM_ROOT/scripts/android/native_alignment.py"

if [ $force = 1 ] || [ ! -f "$LIBS/rclone.aar" ] || [ -n "$(find "$NM_ANDROID/deps/rclone-mobile" \
  -type f \( -name '*.go' -o -name go.mod -o -name go.sum \) ! -name '*_test.go' -newer "$LIBS/rclone.aar" -print -quit)" ] \
  || ! python3 "$ALIGNMENT_CHECK" "$LIBS/rclone.aar" >/dev/null 2>&1; then
  echo "== rclone.aar (gomobile)"
  command -v gomobile >/dev/null || go install golang.org/x/mobile/cmd/gomobile@latest
  command -v gobind >/dev/null || go install golang.org/x/mobile/cmd/gobind@latest
  gomobile init
  (cd "$NM_ANDROID" && bash deps/build_rclone_android.sh)
  mkdir -p "$LIBS"
  cp "$NM_ANDROID/deps/build/rclone/rclone.aar" "$LIBS/rclone.aar"
else
  echo "== rclone.aar: present"
fi

python3 "$ALIGNMENT_CHECK" "$LIBS/rclone.aar"
ls -la "$LIBS/rclone.aar"
