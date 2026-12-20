#!/bin/sh
# Remove song2daw. SoundCraft.app stays unless you pass --soundcraft.
set -e
[ "$(id -u)" = 0 ] || exec sudo "$0" "$@"
rm -f /usr/local/bin/song2daw
[ "$(readlink /usr/local/bin/soundcraft-cli 2>/dev/null)" = /opt/song2daw/bin/soundcraft-cli ] && rm -f /usr/local/bin/soundcraft-cli
if [ "${1:-}" = "--soundcraft" ]; then
  rm -rf /Applications/SoundCraft.app
  pkgutil --forget com.seeingsites.song2daw.soundcraft >/dev/null 2>&1 || true
fi
pkgutil --forget com.seeingsites.song2daw >/dev/null 2>&1 || true
rm -rf /opt/song2daw
echo "song2daw removed"
