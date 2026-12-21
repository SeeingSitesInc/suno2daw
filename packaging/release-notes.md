Turn any song (Suno export, MP3, WAV, M4A, FLAC...) into MIDI and a SoundCraft session you can produce,
by hand or with an AI assistant. Everything runs on your computer; the models are bundled, so it works offline.

## Download the installer for your computer

| Computer | File | How |
|---|---|---|
| **Mac, Apple silicon** (M1 or later) | `song2daw-@VERSION@-macos-arm64.pkg` | Open it. If macOS says it can't check it, right-click it and choose **Open**. |
| **Mac, Intel** | `song2daw-@VERSION@-macos-x86_64.pkg` | Same as above. |
| **Windows 10/11** (64-bit; also ARM PCs through emulation) | `song2daw-@VERSION@-windows-x64-setup.exe` | Run it. If SmartScreen warns, click **More info → Run anyway**. No admin rights needed. |
| Windows, no installer | `song2daw-@VERSION@-windows-x64.zip` | Unzip anywhere and use `bin\song2daw.cmd`. |
| **Ubuntu / Debian** (x86_64 or ARM64) | `song2daw-@VERSION@-linux-x86_64.deb` / `-linux-aarch64.deb` | `sudo apt install ./song2daw-@VERSION@-linux-*.deb` |
| **Any Linux** (glibc 2.35+) | `song2daw-@VERSION@-linux-x86_64.tar.gz` / `-linux-aarch64.tar.gz` | Unpack, run `./install.sh` (no root needed). |

Each one includes [WaveCraft](https://github.com/SeeingSites/WaveCraft) (SoundCraft with multi-sampled
instruments: the DAW the sessions open in) and its command-line tool, plus a starter set of sampled instruments
(drum kit, electric bass, grand piano, electric guitar, strings, flute). `song2daw instruments get --defaults`
downloads their full versions; `song2daw instruments list` shows the rest of the library. The installers aren't
code-signed yet, which is why macOS and Windows ask once.

Then open a **new** terminal and run:

```sh
song2daw doctor                               # everything should say ok
song2daw run my-song.mp3 -o my-song           # a few minutes for a 3-minute song
```

The full walkthrough, including producing with Claude Code, Grok or other agents, is in
[docs/WALKTHROUGH.md](https://github.com/@REPO@/blob/main/docs/WALKTHROUGH.md).
To try SoundCraft in a browser instead: https://seeingsitesinc.github.io/suno2daw/
