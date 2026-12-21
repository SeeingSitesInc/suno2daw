# Walkthrough: from a song file to a session you can produce

This takes one song from an audio file to MIDI you can edit, a SoundCraft session, and a finished
production made with an AI assistant. It works with any song: a Suno track, another generator's
output, or a recording of your own, as WAV, MP3, FLAC, OGG, M4A/AAC, AIFF or Opus.

Time: about 10 minutes to install once, then 1-3 minutes per song to convert.

---

## 1. Install (once)

### Mac: the installer

1. Download `song2daw-<version>-macos-arm64.pkg` (Apple silicon: M1 or later) or
   `song2daw-<version>-macos-x86_64.pkg` (Intel) from the
   [latest release](https://github.com/SeeingSitesInc/suno2daw/releases/latest).
2. Open it. If macOS says it "can't be opened because Apple cannot check it for malicious software",
   right-click (or Control-click) the file, choose **Open**, then **Open** again. The package isn't
   signed with an Apple Developer ID yet.
3. Click through the installer. You can untick **SoundCraft** if you already have it.

It installs:
- **song2daw** in `/opt/song2daw`, with its own Python, the separation model and the transcription
  model, so it works offline.
- **SoundCraft**, the open-source DAW, in `/Applications`.
- The `song2daw` and `soundcraft-cli` commands in `/usr/local/bin`.

It needs about 1.5 GB.

### Mac without admin rights: the script

Open **Terminal** and paste:

```sh
curl -fsSL https://raw.githubusercontent.com/SeeingSitesInc/suno2daw/main/scripts/install-macos.sh | bash
```

Everything goes into `~/.song2daw`, and SoundCraft into `/Applications` (or `~/Applications`).

### Windows 10 or 11

1. Download `song2daw-<version>-windows-x64-setup.exe` from the
   [latest release](https://github.com/SeeingSitesInc/suno2daw/releases/latest). It also runs on ARM PCs
   (Snapdragon), through Windows' built-in x64 emulation.
2. Run it. If Windows SmartScreen says it "protected your PC", click **More info**, then **Run anyway**:
   the installer isn't code-signed yet. It needs no admin rights.
3. When it finishes, open a **new** PowerShell or Command Prompt window (the old ones don't see the
   new `PATH` yet).

It installs everything into `%LOCALAPPDATA%\Programs\song2daw` and adds **SoundCraft (song2daw)** to
the Start menu. Uninstall it from Settings > Apps. Prefer no installer? Unzip
`song2daw-<version>-windows-x64.zip` anywhere and run `bin\song2daw.cmd`.

On Windows, paths look like `C:\Users\you\Music\my-song.mp3` instead of `~/Music/my-song.mp3`. The
commands are otherwise the same.

### Linux (x86_64 or ARM64)

Ubuntu, Debian, Mint, Pop!_OS: download the `.deb` for your machine (`x86_64` for most PCs, `aarch64`
for ARM, like a Raspberry Pi 5) and install it:

```sh
sudo apt install ./song2daw-<version>-linux-x86_64.deb
```

Any other distribution (glibc 2.35 or newer), no root needed:

```sh
tar -xzf song2daw-<version>-linux-x86_64.tar.gz
./song2daw-<version>-linux-x86_64/install.sh       # into ~/.local; remove with ~/.local/share/song2daw/uninstall.sh
```

Both add **SoundCraft (song2daw)** to your app menu.

### Check

```sh
song2daw doctor
```

Every line should say `[ok]`, and the last one `ready`. If one says `MISSING`, it tells you what to do.

---

## 2. Get the song file

- **Suno:** open the song's menu (⋯), choose **Download**, and pick **WAV** if your plan offers it,
  otherwise **MP3**. WAV gives slightly cleaner stems. If your plan can download stems, get those too:
  they are better than separating the mix yourself (see step 3, "If you have stems").
- **Anything else:** any audio file you have the rights to use.

Works best on:
- songs at **one steady tempo**. Generated songs and most electronic and pop music qualify. A live band
  that speeds up and slows down will drift against the grid.
- clear, separate parts. A dense wall of sound transcribes less accurately.

---

## 3. Convert

```sh
song2daw run ~/Downloads/my-song.mp3 -o ~/Music/my-song
```

What happens, and what it prints:
1. `separating song.wav with Demucs`: the song is split into drums, bass, vocals, guitar, piano and
   other. This takes roughly half the song's length on an M-series Mac.
2. `tempo 104.00 BPM, key C major, first downbeat at 0.759s`. Check the tempo against what you hear.
   If it's double or half, run again with `--bpm 104`.
3. `skipping guitar: -43 dB below the mix`: parts that aren't in the song are left out.
4. `Bass: 123 raw notes -> 89 after cleanup` for each part. Cleanup removes duplicates, ghost notes
   and bleed from other parts, and snaps notes to the grid.
5. `building the SoundCraft session and rendering a preview`.

You get the folder `~/Music/my-song/`:

| | |
|---|---|
| `song.scraft` | the SoundCraft session |
| `renders/preview.wav` | the rebuilt song: the MIDI on SoundCraft's synths, plus the original vocal |
| `daw-export/` | MIDI and audio, all aligned to start at bar 1, for **any other DAW** (step 5) |
| `midi/` | cleaned MIDI per part (`midi/raw/` = before cleanup) |
| `AGENTS.md`, `CLAUDE.md` | instructions for an AI assistant (step 6) |
| `song.wav`, `separated/`, `analysis.json`, `report.json` | the converted original, the stems, and the data |

Useful options:

```sh
song2daw run song.mp3 -o out --bpm 87              # the tempo was detected as double or half
song2daw run song.mp3 -o out --snap-key            # force notes into the detected key
song2daw run song.mp3 -o out --quantize 0.7        # 70 % quantize: keeps some human feel
song2daw run song.mp3 -o out --parts drums,bass    # only some parts
song2daw run --stems ~/Downloads/my-song-stems -o out   # if you have stems
song2daw run song.mp3 --stems stems/ -o out        # stems, plus the full mix as the reference
```

Stem files are recognised by name: drums, bass, vocals/vox, piano/keys, guitar, other/synth/pad/strings.

---

## 4. Listen and look

1. Play `renders/preview.wav` to hear what the transcription caught.
2. Open `song.scraft` in **SoundCraft** (File > Open Session..., Cmd-O).
   - **Bar 1 is empty** on purpose. The song starts at bar 2, so notes that come slightly early have room.
   - One instrument track per part: Drums, Bass, Keys, Synths, and Vocal Melody if the song has
     singing. They play the MIDI.
   - **`Ref` tracks** (muted) hold the original stems and the original mix, lined up with the MIDI.
     Unmute a `Ref` and mute its MIDI track to compare what the transcription got right.
   - **Vocals** plays the real vocal audio. It is usually the part worth keeping.
   - **Instruments.** With WaveCraft, each part plays a sampled instrument: a drum kit, an electric
     bass, a grand piano, a guitar, strings, and a flute for the vocal melody.
     - Run `song2daw instruments list` to see the others.
     - To change one, run the conversion again with `--instrument bass=swagbass`.
     - For the full versions of the instruments (bigger downloads), run `song2daw instruments get --defaults`.
   - Space plays and stops. Select a MIDI clip to see and edit its notes in the MIDI Editor under the
     tracks. Cmd-= switches between the Edit and Mix windows.

---

### 4b. Or open it in a browser

SoundCraft also runs in a web browser, on a computer, an iPad or a phone, with nothing to install:
**https://seeingsitesinc.github.io/suno2daw/**. Everything runs on your device; nothing is uploaded.

A browser can't open a folder, so pack the project into one file first:

```sh
cd ~/Music/my-song
song2daw bundle song.scraft          # writes song.scraftz: the session plus its audio
```

Send `song.scraftz` to the device (AirDrop, iCloud Drive, email), open the site, click once (browsers
only start sound after a click or tap), then File > Open Session... and pick it, or drop it on the page.

- **Saving** downloads a new `.scraftz`. Open that one next time; the browser keeps nothing.
- **Memory:** the whole project lives in the tab's memory, about 90 MB for a 3-minute song with all its
  stems. A computer or iPad copes easily; a phone may reload the tab with larger projects.
- **Blank page?** Add `?webgl` to the address (`.../soundcraft/?empty&webgl`) to use the older graphics path.
- The desktop app reads normal `.scraft` folders, not `.scraftz`, so keep working from the folder on your Mac.

## 5. Produce in your own DAW (Ableton, Logic, FL Studio, Bitwig, Reaper...)

`daw-export/` is made for this. Everything in it starts at bar 1:

1. Create a new project. Set the tempo and time signature from `daw-export/README.txt`
   (for example 104.00 BPM, 4/4).
2. Drag every file in `daw-export/midi/` onto its own MIDI track, at **bar 1** (1.1.1). Pick
   instruments. Drums use General MIDI notes (36 kick, 38 snare, 42/46 hats), which map straight onto
   most drum racks and kits.
3. Drag `daw-export/audio/Original Song.wav` (and any `Stem - ...` files you want) to **bar 1**, with
   warping off.
4. Play. The MIDI lines up with the original song, and you can produce from there.

---

## 6. Produce with an AI assistant

The song folder is also a ready-made project for AI coding agents. They read `AGENTS.md` (or
`CLAUDE.md`), edit the session with commands, render it, and check the result against the original
with `song2daw compare`. They can't listen, so that comparison is how they hear.

### Claude Code

```sh
cd ~/Music/my-song
claude
```

The project's `.mcp.json` connects SoundCraft's MCP server, limited to this folder. Approve it when
asked. Then, for example:

> Check the bass and keys transcription against their Ref stems and fix wrong notes. Give the keys a
> softer patch, mark the song's sections, and get the mix within 1 LU of the original. Bounce
> renders/final.wav and tell me what you changed.

### Grok Build, Codex, Gemini CLI, or any agent that can run commands

No MCP is needed: everything works through `song2daw` commands in the shell.

```sh
cd ~/Music/my-song
grok          # or: codex, gemini, ...
```

Then:

> Read AGENTS.md and follow its production pass for this song. Start by checking the transcription,
> then mix to match song.wav. Ask me before any big creative change.

`AGENTS.md` gives the agent the song's facts and the rules: look first, every edit is backed up, `undo`
exists, measure after every change. It also has verified command examples for every kind of edit, and
an order of work. You can do the same steps yourself:

```sh
song2daw inspect song.scraft                       # what's in the session
song2daw notes song.scraft Bass                    # the bass notes
song2daw edit song.scraft 'mix.volume={"tracks":["Keys"],"db":-8}' --bounce renders/v2.wav
song2daw compare renders/v2.wav song.wav           # how it compares with the original
song2daw undo song.scraft                          # take the last edit back
```

To let an agent do the whole thing, conversion included, from your music folder: "Read
https://github.com/SeeingSitesInc/suno2daw/blob/main/AGENTS.md and turn ~/Downloads/my-song.mp3 into a
produced track."

---

## 7. Deliver

```sh
song2daw edit song.scraft --bounce renders/final.wav 'mix.volume={"tracks":["Keys"],"db":-8}'   # any last edit, plus the render
song2daw edit song.scraft 'file.bounce_stems={"dir":"'"$PWD"'/renders/stems"}'                 # one file per track
song2daw edit song.scraft 'file.export_midi={"path":"'"$PWD"'/renders/song.mid"}'              # all MIDI in one file
```

Or in SoundCraft: File > Bounce Mix / Bounce Stems / Export MIDI.

Before releasing anything, check that you have the rights to the source song. For generated songs,
that depends on the generator's terms and your plan.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| macOS blocks the installer | Right-click it, then Open. Or System Settings > Privacy & Security > Open Anyway |
| `song2daw: command not found` | Open a new Terminal window. After the script install, add `~/.local/bin` to PATH (the installer prints how) |
| Tempo is double or half | `--bpm` with the right value |
| Everything is shifted by a beat | The downbeat was misread. Shift the MIDI in the DAW, or rerun with `--bpm` |
| A part is missing | It was quieter than the gate. Try `--stem-gate -40` |
| Too many wrong notes in one part | Use its `Ref` stem to fix it by ear or with an agent, or try `--quantize 0.7` and `--snap-key` |
| `can't decode song.m4a` | `brew install ffmpeg`, or convert it to WAV first |
| Tempo drifts against the original | The song isn't at a steady tempo. The grid assumes a fixed one |
| Agent edits went wrong | `song2daw undo song.scraft` (repeat to go further back) |

Uninstall: `sudo /opt/song2daw/uninstall.sh` (add `--soundcraft` to remove SoundCraft too), or for the
script install, delete `~/.song2daw` and `~/.local/bin/song2daw`.
