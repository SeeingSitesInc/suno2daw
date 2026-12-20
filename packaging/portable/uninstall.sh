#!/bin/sh
# Remove what install.sh added.
set -eu
DEST="${SONG2DAW_HOME:-$HOME/.local/share/song2daw}"
BIN="${BIN_DIR:-$HOME/.local/bin}"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
for tool in song2daw soundcraft soundcraft-cli; do
  case "$(readlink "$BIN/$tool" 2>/dev/null)" in "$DEST"/*) rm -f "$BIN/$tool" ;; esac
done
rm -f "$APPS/song2daw-soundcraft.desktop"
rm -rf "$DEST"
echo "song2daw removed. Your song projects were not touched."
