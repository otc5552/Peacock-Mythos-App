#!/usr/bin/env bash
#
# Prepare Android sandbox assets:
#   1. Build the Alpine Linux aarch64 root file system, with Python 3 and the
#      office libraries already inside it
#   2. Download PRoot aarch64 static binary from Termux packages
#   3. Place both into src/android/app/src/main/assets/
#
# Usage: ./scripts/prepare_android_sandbox.sh [--force]
#
# Why the rootfs is built rather than downloaded as-is: a bare Alpine image
# ships no Python, so on a fresh install every document task needed network
# and an `apk add` before it could write a single .docx. The packages below
# are installed at build time with apk-tools' static binary against the
# aarch64 repositories — no emulation needed, because installing for another
# architecture is just unpacking files.
#
# Costs, measured on this build: the image goes from 3.9 MB compressed /
# 8.5 MB extracted to ~30 MB compressed / ~83 MB extracted. Most of that is
# the Python 3 standard library. pip is deliberately NOT included (another
# ~19 MB extracted); `apk add py3-pip` still works when there is network.
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ASSETS_DIR="$PROJECT_ROOT/src/android/app/src/main/assets"

ALPINE_VERSION="3.21"
ALPINE_RELEASE="3.21.3"
ALPINE_ARCH="aarch64"
ALPINE_BASE="https://dl-cdn.alpinelinux.org/alpine/v${ALPINE_VERSION}"
ALPINE_URL="${ALPINE_BASE}/releases/${ALPINE_ARCH}/alpine-minirootfs-${ALPINE_RELEASE}-${ALPINE_ARCH}.tar.gz"

# apk-tools for the build host (the runner is x86_64). 2.14.x is the branch
# Alpine 3.21 ships; pinning it keeps the index format matched to the repos.
APK_TOOLS_VERSION="2.14.14-r0"
APK_STATIC_URL="${ALPINE_BASE}/main/x86_64/apk-tools-static-${APK_TOOLS_VERSION}.apk"

# Termux proot package — aarch64 static binary
PROOT_VERSION="5.1.107-70"
PROOT_DEB_URL="https://packages.termux.dev/apt/termux-main/pool/main/p/proot/proot_${PROOT_VERSION}_aarch64.deb"

# Everything the document work needs, resolved by apk: the interpreter, the
# binary libraries python-docx/pptx/openpyxl sit on, reportlab for PDFs, and
# an Arabic font that actually carries Arabic glyphs.
SANDBOX_PACKAGES=(
    python3
    py3-lxml
    py3-pillow
    py3-reportlab
    py3-pypdf
    py3-typing-extensions
    font-noto-naskh-arabic
)

# Pure-Python packages apk does not carry (or carries only behind a heavy
# dependency): unpacked straight from their wheels. python-bidi is pinned to
# 0.4.2 because 0.6.x ships a compiled extension; 0.4.2 is pure Python and
# runs on any architecture.
PYTHON_WHEELS=(
    python-docx
    python-pptx
    openpyxl
    et_xmlfile
    arabic-reshaper
    "python-bidi==0.4.2"
    six
    XlsxWriter
)

force=0
for arg in "$@"; do
    case "$arg" in
        --force) force=1 ;;
        -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option $arg (try --help)" >&2; exit 2 ;;
    esac
done

mkdir -p "$ASSETS_DIR"

ROOTFS_FILE="$ASSETS_DIR/alpine-minirootfs.tar.gz"
PROOT_FILE="$ASSETS_DIR/proot-aarch64"

# --- Alpine rootfs, with Python and the office libraries baked in ---
if [ -f "$ROOTFS_FILE" ] && [ $force = 0 ]; then
    echo "✓ Alpine rootfs already exists: $ROOTFS_FILE"
else
    WORK="$(mktemp -d)"
    trap 'rm -rf "$WORK"' EXIT

    echo "== base image: Alpine ${ALPINE_RELEASE} ${ALPINE_ARCH}"
    curl -fSL -o "$WORK/base.tar.gz" "$ALPINE_URL"
    mkdir -p "$WORK/rootfs"
    tar -xzf "$WORK/base.tar.gz" -C "$WORK/rootfs"

    echo "== apk-tools ${APK_TOOLS_VERSION} (host binary, target arch ${ALPINE_ARCH})"
    curl -fSL -o "$WORK/apk-tools.apk" "$APK_STATIC_URL"
    tar -xzf "$WORK/apk-tools.apk" -C "$WORK" sbin/apk.static
    APK="$WORK/sbin/apk.static"
    chmod +x "$APK"

    # --no-scripts: post-install scripts would exec aarch64 binaries (python
    # byte-compiles its stdlib in one) and the build host can't run them.
    # --no-chown: the build user is not root; ownership is irrelevant anyway,
    # because the app unpacks this image as its own uid on the phone.
    echo "== installing ${#SANDBOX_PACKAGES[@]} packages into the image"
    "$APK" --root "$WORK/rootfs" --arch "$ALPINE_ARCH" --initdb \
        --no-scripts --no-chown --keys-dir "$WORK/rootfs/etc/apk/keys" -U \
        --repository "${ALPINE_BASE}/main" \
        --repository "${ALPINE_BASE}/community" \
        add "${SANDBOX_PACKAGES[@]}"

    PYVER="$(ls "$WORK/rootfs/usr/lib" | grep -E '^python3\.[0-9]+$' | head -1)"
    if [ -z "$PYVER" ]; then
        echo "Error: no python3 library directory in the image" >&2
        exit 1
    fi
    SITE_PACKAGES="$WORK/rootfs/usr/lib/$PYVER/site-packages"
    echo "== python: $PYVER, site-packages: $SITE_PACKAGES"

    echo "== pure-Python wheels: ${PYTHON_WHEELS[*]}"
    mkdir -p "$WORK/wheels"
    # --only-binary with no --platform: these are all py3-none-any wheels, so
    # the host's own tags accept them and nothing gets compiled.
    python3 -m pip download --quiet --no-deps --only-binary=:all: \
        --dest "$WORK/wheels" "${PYTHON_WHEELS[@]}"
    for wheel in "$WORK"/wheels/*.whl; do
        python3 - "$wheel" "$SITE_PACKAGES" <<'PY'
import sys, zipfile
wheel, target = sys.argv[1], sys.argv[2]
name = wheel.rsplit("/", 1)[-1]
if "none-any" not in name:
    sys.exit(f"Error: {name} is not a pure-Python wheel; it cannot run on aarch64")
with zipfile.ZipFile(wheel) as z:
    z.extractall(target)
print("   +", name)
PY
    done

    # Byte-code caches for site-packages are dead weight (the app runs Python
    # with PYTHONDONTWRITEBYTECODE=1 anyway). The standard library's own cache
    # is kept: without it every `python3` start re-compiles the stdlib.
    find "$SITE_PACKAGES" -name "__pycache__" -type d -prune -exec rm -rf {} +
    find "$SITE_PACKAGES" -name "*.pyc" -delete

    # reportlab pulls in all of DejaVu (10 MB). It only needs one sans face to
    # exist; Arabic comes from Noto Naskh.
    DEJAVU="$WORK/rootfs/usr/share/fonts/dejavu"
    if [ -d "$DEJAVU" ]; then
        find "$DEJAVU" -type f \
            ! -name "DejaVuSans.ttf" ! -name "DejaVuSans-Bold.ttf" \
            ! -name "DejaVuSansMono.ttf" -delete
    fi

    echo "== packing"
    tar -czf "$ROOTFS_FILE" -C "$WORK/rootfs" .
    echo "✓ Built: $ROOTFS_FILE ($(du -h "$ROOTFS_FILE" | cut -f1) compressed, $(du -sh "$WORK/rootfs" | cut -f1) extracted)"
fi

# --- PRoot binary ---
if [ -f "$PROOT_FILE" ] && [ $force = 0 ]; then
    echo "✓ PRoot binary already exists: $PROOT_FILE"
else
    echo "Downloading PRoot ${PROOT_VERSION} aarch64 from Termux..."

    TMPDIR="$(mktemp -d)"
    trap 'rm -rf "$TMPDIR"' EXIT

    DEB_FILE="$TMPDIR/proot.deb"
    curl -fSL -o "$DEB_FILE" "$PROOT_DEB_URL"

    # Extract .deb (it's an ar archive containing data.tar.xz)
    cd "$TMPDIR"
    ar x "$DEB_FILE"

    # Extract data archive
    if [ -f "data.tar.xz" ]; then
        tar xf data.tar.xz
    elif [ -f "data.tar.gz" ]; then
        tar xzf data.tar.gz
    elif [ -f "data.tar.zst" ]; then
        zstd -d data.tar.zst -o data.tar
        tar xf data.tar
    else
        echo "Error: Could not find data archive in .deb"
        ls -la "$TMPDIR"
        exit 1
    fi

    # Find the proot binary
    PROOT_BIN=$(find "$TMPDIR" -name "proot" -type f | head -1)
    if [ -z "$PROOT_BIN" ]; then
        echo "Error: Could not find proot binary in extracted .deb"
        find "$TMPDIR" -type f
        exit 1
    fi

    cp "$PROOT_BIN" "$PROOT_FILE"
    chmod +x "$PROOT_FILE"
    cd "$PROJECT_ROOT"

    echo "✓ Extracted PRoot binary: $PROOT_FILE ($(du -h "$PROOT_FILE" | cut -f1))"
fi

echo ""
echo "Assets ready in: $ASSETS_DIR"
ls -lh "$ASSETS_DIR"
