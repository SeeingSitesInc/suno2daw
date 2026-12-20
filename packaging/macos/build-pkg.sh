#!/usr/bin/env bash
# Build the macOS installer package for the Mac it runs on. Run from the repository root:
#     packaging/macos/build-pkg.sh   -> dist/song2daw-<version>-macos-arm64.pkg  (Apple silicon)
#                                    -> dist/song2daw-<version>-macos-x86_64.pkg (Intel)
#
# What the package installs:
#   /opt/song2daw/            Python 3.11 (standalone), a venv with song2daw + Demucs + Basic Pitch,
#                             the Demucs htdemucs_6s weights (works offline), bin/song2daw, uninstall.sh
#   /opt/song2daw/bin/soundcraft-cli   WaveCraft's standalone CLI (same release)
#   /Applications/SoundCraft.app   the WaveCraft app (SoundCraft with multi-sampled instruments)
#   /usr/local/bin/song2daw, /usr/local/bin/soundcraft-cli   links (postinstall)
#
# Needs: uv (https://docs.astral.sh/uv/), gh (to fetch the SoundCraft release), sudo (the venv is built in
# place at /opt/song2daw because Python venvs can't be moved after creation).
set -euo pipefail

PREFIX=/opt/song2daw
ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT_DIR/pyproject.toml" | head -1)"
ARCH="$(uname -m)"; case "$ARCH" in arm64|x86_64) ;; *) echo "unsupported Mac: $ARCH"; exit 1;; esac
WORK="$ROOT_DIR/build/macos"
DIST="$ROOT_DIR/dist"
PKG="$DIST/song2daw-$VERSION-macos-$ARCH.pkg"
SOUNDCRAFT_TAG="${SOUNDCRAFT_TAG:-}"   # empty = latest release
# WaveCraft: SoundCraft with multi-sampled instruments, which song2daw's instrument library needs.
SOUNDCRAFT_REPO="${SOUNDCRAFT_REPO:-SeeingSites/WaveCraft}"

rm -rf "$WORK"; mkdir -p "$WORK" "$DIST"
sudo rm -rf "$PREFIX"; sudo mkdir -p "$PREFIX"; sudo chown "$(id -u):$(id -g)" "$PREFIX"

echo "== Python 3.11 and song2daw into $PREFIX"
export UV_PYTHON_INSTALL_DIR="$PREFIX/python" UV_CACHE_DIR="$WORK/uv-cache"
uv python install 3.11
PY="$(uv python find --python-preference only-managed 3.11)"
case "$PY" in "$PREFIX"/*) ;; *) echo "managed Python landed outside $PREFIX: $PY"; exit 1;; esac
uv venv --python "$PY" "$PREFIX/venv"
CMAKE_POLICY_VERSION_MINIMUM=3.5 uv pip install --python "$PREFIX/venv/bin/python" \
  --only-binary llvmlite --only-binary numba "$ROOT_DIR[all]"

echo "== Demucs weights (htdemucs_6s) into $PREFIX/models"
# Demucs fetches from Hugging Face (newer releases) or Meta's server (older): cache both places in the bundle.
TORCH_HOME="$PREFIX/models" HF_HOME="$PREFIX/models/hf" \
  "$PREFIX/venv/bin/python" -c "from demucs.pretrained import get_model; get_model('htdemucs_6s')"
# (Hugging Face keeps files as hash-named blobs, so look for size, not extension.)
find "$PREFIX/models" -type f -size +10M | grep -q . \
  || { echo "Demucs weights did not land in $PREFIX/models"; find "$PREFIX/models" | head; exit 1; }

echo "== starter instruments into $PREFIX/instruments"
"$PREFIX/venv/bin/python" -m song2daw instruments starter "$PREFIX/instruments"

mkdir -p "$PREFIX/bin"
cat > "$PREFIX/bin/song2daw" <<'SH'
#!/bin/sh
# song2daw launcher: the bundled models (offline) and the bundled soundcraft-cli.
export SONG2DAW_MODELS=/opt/song2daw/models
export TORCH_HOME="${TORCH_HOME:-/opt/song2daw/models}"
export HF_HOME="${HF_HOME:-/opt/song2daw/models/hf}"
export SONG2DAW_STARTER="${SONG2DAW_STARTER:-/opt/song2daw/instruments}"
export SOUNDCRAFT_CLI="${SOUNDCRAFT_CLI:-/opt/song2daw/bin/soundcraft-cli}"
exec /opt/song2daw/venv/bin/song2daw "$@"
SH
chmod 755 "$PREFIX/bin/song2daw"
cp "$ROOT_DIR/packaging/macos/uninstall.sh" "$PREFIX/uninstall.sh"; chmod 755 "$PREFIX/uninstall.sh"
cp "$ROOT_DIR/LICENSE" "$PREFIX/LICENSE"
cp "$ROOT_DIR/docs/WALKTHROUGH.md" "$PREFIX/WALKTHROUGH.md"
find "$PREFIX" -name '__pycache__' -type d -prune -exec rm -rf {} +

echo "== SoundCraft from $SOUNDCRAFT_REPO (the app, and the standalone soundcraft-cli)"
mkdir -p "$WORK/dl" "$WORK/app-root" "$WORK/cli"
gh release view ${SOUNDCRAFT_TAG:+"$SOUNDCRAFT_TAG"} -R "$SOUNDCRAFT_REPO" --json tagName,assets \
  --jq '.tagName, (.assets[].name)'
gh release download ${SOUNDCRAFT_TAG:+"$SOUNDCRAFT_TAG"} -R "$SOUNDCRAFT_REPO" -D "$WORK/dl" \
  -p '*-macos-universal.dmg' -p 'soundcraft-cli-*-macos-universal.zip'
DMG="$(ls "$WORK"/dl/*.dmg | head -1)"
MNT="$WORK/mnt"; mkdir -p "$MNT"
hdiutil attach -nobrowse -readonly -mountpoint "$MNT" "$DMG" >/dev/null
APP="$(find "$MNT" -maxdepth 2 -name '*.app' -print | head -1)"
ditto "$APP" "$WORK/app-root/SoundCraft.app"
hdiutil detach "$MNT" >/dev/null
codesign --verify --deep --strict "$WORK/app-root/SoundCraft.app"
ditto -x -k "$(ls "$WORK"/dl/soundcraft-cli-*.zip | head -1)" "$WORK/cli"
CLI="$(find "$WORK/cli" -type f -name soundcraft-cli | head -1)"
[ -n "$CLI" ] || { echo "no soundcraft-cli in the CLI zip"; find "$WORK/cli"; exit 1; }
codesign --verify --strict "$CLI"
ditto "$CLI" "$PREFIX/bin/soundcraft-cli"
"$PREFIX/bin/soundcraft-cli" --version
basename "$DMG" > "$PREFIX/SOUNDCRAFT_VERSION"

echo "== packages"
pkgbuild --root "$PREFIX" --install-location "$PREFIX" --identifier com.seeingsites.song2daw \
  --version "$VERSION" --scripts "$ROOT_DIR/packaging/macos/scripts" "$WORK/song2daw-core.pkg"
pkgbuild --analyze --root "$WORK/app-root" "$WORK/app.plist"
plutil -replace 0.BundleIsRelocatable -bool NO "$WORK/app.plist"
pkgbuild --root "$WORK/app-root" --component-plist "$WORK/app.plist" --install-location /Applications \
  --identifier com.seeingsites.song2daw.soundcraft --version "$VERSION" "$WORK/soundcraft-app.pkg"

sed -e "s/@VERSION@/$VERSION/g" -e "s/@ARCH@/$ARCH/g" "$ROOT_DIR/packaging/macos/distribution.xml" > "$WORK/distribution.xml"
productbuild --distribution "$WORK/distribution.xml" --resources "$ROOT_DIR/packaging/macos/resources" \
  --package-path "$WORK" "$PKG"
ls -lh "$PKG"
echo "$PKG"
