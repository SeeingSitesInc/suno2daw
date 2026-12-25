# AGENTS.md: song2daw for AI agents

Written so that any agent that can run shell commands (Grok Build, Claude Code, Codex, Gemini CLI, ...)
can take a user's song file to a produced track without guessing. Each step has a command, what success
looks like, and what to do when it fails. No MCP client is required.

## Task A: "Turn this song into something I can produce"

Input: one audio file (WAV, MP3, FLAC, OGG, M4A/AAC, AIFF, Opus) and, optionally, a folder of its stems.

### A1. Check the installation

```sh
song2daw doctor
```

- Success: the last line is `ready`.
- `command not found`: on macOS, tell the user to install the `.pkg` from the latest GitHub release, or run
  `curl -fsSL https://raw.githubusercontent.com/SeeingSitesInc/suno2daw/main/scripts/install-macos.sh | bash`.
  Then try `~/.local/bin/song2daw doctor`. Ask before installing software for the user.
- Any `MISSING` line: do what it says, or tell the user.

### A2. Convert

Pick an output folder next to the user's music, named after the song, with no spaces if you can:

```sh
song2daw run "<song file>" -o "<output folder>"
# with stems from the generator:   song2daw run "<song file>" --stems "<stems folder>" -o "<output folder>"
```

- Takes 1-3 minutes, mostly stem separation. Progress goes to stderr; a JSON report goes to stdout.
- Success: exit code 0, and `<output folder>/song.scraft` and `<output folder>/renders/preview.wav` exist.
- Read the `tempo ... BPM` line. If the user says the song is at a different tempo, or the value is
  clearly double or half (above 170 or below 70 for a pop song), rerun with `--bpm <value>`.
  "98.10 to 121.40 BPM, changing" means the band speeds up and slows down and the bars follow it; if the
  user says the tempo is fixed, rerun with `--steady`.
- `can't decode`: the format needs ffmpeg (`brew install ffmpeg`), or convert the file to WAV.
- `demucs failed`: the first run downloads the model from dl.fbaipublicfiles.com. Check the network,
  or use `--stems` with existing stems.

### A3. Report to the user

Tell the user:
- the tempo and key from `<output folder>/analysis.json`
- which parts were transcribed, with note counts from `report.json` `parts`
- which stems were skipped (`skipped_stems`)
- where `renders/preview.wav` is
- that `daw-export/` holds MIDI and audio aligned to bar 1 for Ableton, Logic or any DAW (tempo in
  `daw-export/README.txt`)

Then ask whether they want you to produce it (Task B) or will take it into their own DAW.

## Task B: "Produce it"

`cd` into the output folder and follow **its** `AGENTS.md`. It has this song's facts, the rules,
verified command examples and the order of work. In short:

```sh
cd "<output folder>"
song2daw inspect song.scraft                                   # 1. look
song2daw notes song.scraft "Bass"                              #    read a part's notes
song2daw edit song.scraft 'ID={json}' ... --bounce renders/v1.wav   # 2. change (backed up automatically)
song2daw compare renders/v1.wav song.wav                       # 3. measure; you cannot listen
song2daw undo song.scraft                                      #    revert the last edit if it made things worse
```

Loop 1-3 through the production pass: transcription fixes, structure markers, sounds, mix, matching
the original. Then deliver `renders/final.wav`, stems (`file.bounce_stems`) and MIDI
(`file.export_midi`). Ask before big creative changes. Report what you changed and what still differs.

## Task C: "Just give me the MIDI"

After A2, the MIDI is in `<output folder>/daw-export/midi/` (aligned to bar 1, at the tempo in
`daw-export/README.txt`), and per part in `midi/`. Nothing else is needed.

## Facts that prevent common mistakes

- Bar 1 of every session and export is an empty lead-in. The song's first downbeat is **bar 2**.
- Quote each `ID={json}` argument in single quotes. Use absolute paths in file parameters
  (`"'"$PWD"'/renders/x.wav"`).
- Names are case-sensitive and come from `song2daw inspect`: tracks by name, clips by id, notes by index.
- `song2daw edit` with several commands is all or nothing: if one fails, nothing is saved.
- The tempo grid is fixed. A song that speeds up and slows down (a live band) will drift: say so
  rather than "fixing" notes one by one.
- Transcription is imperfect, especially for dense parts. Every MIDI track has a muted `Ref` track
  holding its original audio. Use it to judge, and fix the MIDI rather than trusting it.
- `song2daw commands` lists every SoundCraft command with its parameters.
- Sampled instruments come from the library:
  - `song2daw instruments list` shows what is installed, with paths;
  - `song2daw instruments get ID` downloads one;
  - `song2daw edit song.scraft 'mix.sampler_load_sfz={"track":"Bass","path":"<path>"}'` swaps one in.
  Each needs a `soundcraft-cli` that lists `mix.sampler_load_sfz` (WaveCraft).

## Developing this repository

```sh
pip install -e ".[all,dev]"
pytest                                            # unit tests (no models needed for most)
SOUNDCRAFT_CLI=$(command -v soundcraft-cli) pytest tests/test_benchmark.py                    # benchmark
SONG2DAW_FROM_MIX=1 SOUNDCRAFT_CLI=$(command -v soundcraft-cli) pytest tests/test_benchmark.py  # + Demucs
```

Layout: `src/song2daw/`
- `pipeline.py`: the run
- `analyze.py`: tempo, downbeat, key
- `transcribe.py`: Basic Pitch and the drum detector
- `bleed.py`: stem gate, cross-stem bleed
- `clean.py`: grid and cleanup
- `build.py`: the SoundCraft script
- `session.py`: inspect, edit, undo
- `ears.py`: loudness and balance
- `roles.py`: per-part settings
- `templates/`: the project `AGENTS.md` and `CLAUDE.md`

Packaging: `packaging/macos/` (the `.pkg`), `packaging/portable/build.py` (Linux `.deb`/`.tar.gz`, Windows
folder) and `packaging/windows/song2daw.iss` (Windows setup `.exe`). `.github/workflows/installers.yml`
builds each one, installs it and runs the benchmark on that platform, then publishes the release. Change behaviour together with its benchmark: `bench/synthetic.py` scores note accuracy against
a known song.
