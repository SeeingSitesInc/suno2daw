#!/usr/bin/env bash
# song2daw installer for macOS (Apple silicon or Intel), no admin rights needed:
#     curl -fsSL https://raw.githubusercontent.com/SeeingSitesInc/song2daw/main/scripts/install-macos.sh | bash
#
# Installs into ~/.song2daw (its own Python 3.11, song2daw, Demucs, Basic Pitch, the separation model),
# puts `song2daw` in ~/.local/bin, and installs SoundCraft.app (official signed release) into
# /Applications, or ~/Applications when /Applications isn't writable, unless it is already there.
#
# Options (environment variables):
#   SONG2DAW_HOME=dir      install somewhere else (default ~/.song2daw)
#   SONG2DAW_SOURCE=spec   what to pip-install (default: this repo's main branch; a local checkout path works)
#   SKIP_SOUNDCRAFT=1      don't install SoundCraft.app
#   SKIP_MODELS=1          don't pre-download the Demucs weights (they download on first use instead)
set -euo pipefail

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || die "this installer is for macOS (see README for Linux)"
HOME_DIR="${SONG2DAW_HOME:-$HOME/.song2daw}"
SOURCE="${SONG2DAW_SOURCE:-git+https://github.com/SeeingSitesInc/song2daw}"
BIN_DIR="$HOME/.local/bin"
mkdir -p "$HOME_DIR" "$BIN_DIR"

if ! command -v uv >/dev/null 2>&1; then
  say "Installing uv (Python manager) from astral.sh"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi
command -v uv >/dev/null || die "uv did not install; see https://docs.astral.sh/uv/"

say "Python 3.11 and song2daw into $HOME_DIR (PyTorch is large: expect a few minutes)"
export UV_PYTHON_INSTALL_DIR="$HOME_DIR/python"
uv python install 3.11
uv venv --allow-existing --python "$(uv python find --python-preference only-managed 3.11)" "$HOME_DIR/venv"
case "$SOURCE" in
  git+*|http*) SPEC="song2daw[all] @ $SOURCE" ;;
  *) SPEC="$SOURCE[all]" ;;
esac
CMAKE_POLICY_VERSION_MINIMUM=3.5 uv pip install --python "$HOME_DIR/venv/bin/python" \
  --only-binary llvmlite --only-binary numba "$SPEC"

if [ -z "${SKIP_MODELS:-}" ]; then
  say "Downloading the Demucs separation model (~80 MB)"
  TORCH_HOME="$HOME_DIR/models" HF_HOME="$HOME_DIR/models/hf" "$HOME_DIR/venv/bin/python" -c \
    "from demucs.pretrained import get_model; get_model('htdemucs_6s')"
fi

if [ -z "${SKIP_INSTRUMENTS:-}" ]; then
  say "Downloading the starter instruments (~30 MB)"
  "$HOME_DIR/venv/bin/python" -m song2daw instruments starter "$HOME_DIR/instruments" \
    || say "Could not get the instruments now; later: song2daw instruments get --defaults"
fi

cat > "$BIN_DIR/song2daw" <<SH
#!/bin/sh
export SONG2DAW_MODELS="$HOME_DIR/models"
export TORCH_HOME="\${TORCH_HOME:-$HOME_DIR/models}"
export HF_HOME="\${HF_HOME:-$HOME_DIR/models/hf}"
export SONG2DAW_STARTER="\${SONG2DAW_STARTER:-$HOME_DIR/instruments}"
export SOUNDCRAFT_CLI="\${SOUNDCRAFT_CLI:-$HOME_DIR/bin/soundcraft-cli}"
exec "$HOME_DIR/venv/bin/song2daw" "\$@"
SH
chmod 755 "$BIN_DIR/song2daw"

if [ -z "${SKIP_SOUNDCRAFT:-}" ]; then
  say "Downloading SoundCraft (latest official release)"
  TMP="$(mktemp -d)"
  SOUNDCRAFT_REPO="${SOUNDCRAFT_REPO:-SeeingSites/WaveCraft}" "$HOME_DIR/venv/bin/python" - "$TMP" <<'PY'
import json, os, sys, urllib.request
dest = sys.argv[1]
repo = os.environ["SOUNDCRAFT_REPO"]
names = None
# 1. The release page redirect: no API, no rate limit.
try:
    req = urllib.request.Request(f"https://github.com/{repo}/releases/latest", method="HEAD")
    tag = urllib.request.urlopen(req).geturl().rstrip("/").rsplit("/", 1)[-1]
    ver = tag[1:] if tag.startswith("v") else tag
    base = f"https://github.com/{repo}/releases/download/{tag}"
    names = {"cli.zip": f"{base}/soundcraft-cli-{ver}-macos-universal.zip",
             "soundcraft.dmg": f"{base}/soundcraft-{ver}-macos-universal.dmg"}
    for kind, url in names.items():
        print(f"  {url.rsplit('/', 1)[-1]}")
        urllib.request.urlretrieve(url, f"{dest}/{kind}")
except Exception as e:  # 2. The API (authenticated when GITHUB_TOKEN is set), which lists exact names.
    print(f"  (release page lookup failed: {e}; asking the GitHub API)")
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest")
    if os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    rel = json.load(urllib.request.urlopen(req))
    want = {"cli.zip": lambda n: n.startswith("soundcraft-cli-") and n.endswith("-macos-universal.zip"),
            "soundcraft.dmg": lambda n: n.endswith("-macos-universal.dmg") and not n.startswith("soundcraft-cli-")}
    for kind, ok in want.items():
        asset = next(a for a in rel["assets"] if ok(a["name"]))
        print(f"  {asset['name']}")
        urllib.request.urlretrieve(asset["browser_download_url"], f"{dest}/{kind}")
PY
  mkdir -p "$HOME_DIR/bin"
  ditto -x -k "$TMP/cli.zip" "$TMP/cli-x"
  ditto "$(find "$TMP/cli-x" -type f -name soundcraft-cli | head -1)" "$HOME_DIR/bin/soundcraft-cli"
  chmod 755 "$HOME_DIR/bin/soundcraft-cli"
  ln -sf "$HOME_DIR/bin/soundcraft-cli" "$BIN_DIR/soundcraft-cli"
  if [ -d /Applications/SoundCraft.app ] || [ -d "$HOME/Applications/SoundCraft.app" ]; then
    say "SoundCraft.app already installed (kept as is)"
  else
    hdiutil attach -nobrowse -readonly -mountpoint "$TMP/mnt" "$TMP/soundcraft.dmg" >/dev/null
    APP="$(find "$TMP/mnt" -maxdepth 2 -name '*.app' -print | head -1)"
    DEST=/Applications; [ -w "$DEST" ] || { DEST="$HOME/Applications"; mkdir -p "$DEST"; }
    ditto "$APP" "$DEST/SoundCraft.app"
    hdiutil detach "$TMP/mnt" >/dev/null
    say "SoundCraft installed in $DEST"
  fi
  rm -rf "$TMP"
fi

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) say "Add $BIN_DIR to your PATH:  echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.zshrc && source ~/.zshrc" ;;
esac
"$BIN_DIR/song2daw" doctor || true
say "Done. Try:  song2daw run ~/Downloads/song.mp3 -o ~/Music/my-song"
