# song2daw

Turn any song (an audio file) into stems, clean MIDI, and an editable session that you, or an AI agent
like Claude or Grok, can produce. Built with AI-generated songs from Suno and similar tools in mind, but
any WAV, MP3, FLAC, OGG, M4A/AAC, AIFF or Opus file works.

```
song.mp3 ─► WAV ─► stems ─► tempo / downbeat / key ─► MIDI per part ─► bleed removal ─► cleanup ─► session ─► produce
                   Demucs   librosa beat grid        Basic Pitch +     across stems,     grid,      SoundCraft   you, Claude, Grok,
                   + gate   + downbeat + key          drum detector     silent stems out  overtones  + DAW export or your own DAW
```

**New here? Read the [walkthrough](docs/WALKTHROUGH.md).** **An AI agent? Read [AGENTS.md](AGENTS.md).**
Not affiliated with Suno or ArtCraft.

## Install

Download the installer for your computer from the [latest release](https://github.com/SeeingSitesInc/suno2daw/releases/latest).
Each one bundles everything: its own Python, the separation and transcription models (so it works
offline), ffmpeg, a starter set of sampled instruments, and [WaveCraft](https://github.com/SeeingSites/WaveCraft),
the open-source DAW the sessions open in: a fork of [SoundCraft](https://github.com/storytold/soundcraft)
with multi-sampled instruments.

| Computer | File |
|---|---|
| Mac, Apple silicon | `song2daw-<ver>-macos-arm64.pkg` |
| Mac, Intel | `song2daw-<ver>-macos-x86_64.pkg` |
| Windows 10/11 x64 (ARM PCs run it through emulation) | `song2daw-<ver>-windows-x64-setup.exe`, or the portable `.zip` |
| Ubuntu/Debian, x86_64 or ARM64 | `song2daw-<ver>-linux-x86_64.deb` / `-linux-aarch64.deb` |
| Any Linux, x86_64 or ARM64 | `song2daw-<ver>-linux-x86_64.tar.gz` / `-linux-aarch64.tar.gz` (unpack, run `./install.sh`) |

The installers aren't code-signed yet: on a Mac right-click the `.pkg` and choose **Open**; on Windows
click **More info → Run anyway**.

**Mac without admin rights:**

```sh
curl -fsSL https://raw.githubusercontent.com/SeeingSitesInc/suno2daw/main/scripts/install-macos.sh | bash
```

**From source** (Python 3.10 or 3.11; Basic Pitch doesn't support 3.12+ yet):

```sh
pip install "song2daw[all] @ git+https://github.com/SeeingSitesInc/suno2daw"
./scripts/install-soundcraft.sh      # builds soundcraft-cli (needs Rust; on Linux also libasound2-dev)
```

Then run `song2daw doctor`. It checks everything and says what's missing.

## What you get

`song2daw run song.mp3 -o my-song/` writes:

| File | What it is |
|---|---|
| `song.scraft` | SoundCraft session: one instrument track per part, playing the cleaned MIDI; a plate-reverb bus; every original stem plus the original song on muted `Ref` tracks, lined up with the MIDI; the real vocal on an audible `Vocals` track |
| `daw-export/` | MIDI per part plus the original song and stems, all aligned to **start at bar 1**, with the tempo in `README.txt`. Drop them into Ableton, Logic, FL Studio, Bitwig or Reaper at 1.1.1 and they line up |
| `renders/preview.wav` | The rebuilt song |
| `midi/`, `midi/raw/` | Cleaned MIDI per part, and the same before cleanup |
| `AGENTS.md`, `CLAUDE.md`, `.mcp.json` | A ready-made project for AI agents: the song's facts, rules, verified commands and a production pass. Shell commands for any agent, and MCP for Claude Code |
| `song.wav`, `separated/`, `analysis.json`, `report.json`, `session.steps` | The converted original, the stems, tempo/key/downbeat, the run report, and the commands that built the session |

Produce it with an agent:

```sh
cd my-song && claude     # MCP is set up by .mcp.json
cd my-song && grok       # or codex, gemini...: "Read AGENTS.md and follow its production pass"
```

Agents can't listen, so `song2daw compare render.wav song.wav` measures a render against the original:
loudness (ITU BS.1770, matching SoundCraft's own meter), tonal balance in six bands, and stereo width.
It prints plain-language notes like "air band +4.7 dB vs reference (too much)".

## Instruments

Each part is played by a **sampled instrument** from a library of free recordings (public domain,
CC0 and CC-BY). Without the library, parts are played by synths:

| Part | Starter instrument | License |
|---|---|---|
| Drums | Muldjord Kit (rock kit) | CC-BY-4.0 |
| Bass | Growlybass (electric bass) | CC0 |
| Keys | Splendid Grand Piano | public domain |
| Guitar | Green electric guitar | CC0 |
| Synths/other | Violin section | CC0 |
| Vocal melody | Ixox Flute | CC-BY-4.0 |

- **Starter set.** The installers include a slimmed-down copy of each instrument above (about 30 MB),
  with fewer velocity layers and shorter notes.
- **Full versions and more instruments.** `song2daw instruments get` downloads them:
  - the full versions: `get --defaults`;
  - one instrument: `get wurlitzer`;
  - every instrument for one part: `get --part bass`.
- **What's available.** The catalog also has a second drum kit, more basses, electric pianos (Wurlitzer,
  CP80, Pianet), a guitar, saxophones, and a chamber orchestra (strings, brass, woodwinds, mallets,
  timpani). `song2daw instruments list` shows it.
- **Choosing instruments for a run.** Pick one per part with `--instrument bass=swagbass`. Use
  `--instruments synth` to use the synths instead.
- **Your own SFZ instruments.** `song2daw instruments add my-library/piano.sfz` adds one to the library.

Each instrument is rendered with its controls at their defaults. Microphones are mixed down, and
round robins and keyswitches are reduced to the default sound. The result is a flat SFZ that any
sampler plays. After the session is built, each part's volume is set to match the loudness of the
stem it came from.

Sampled instruments need [WaveCraft](https://github.com/SeeingSites/WaveCraft), which adds
`mix.sampler_load_sfz` to SoundCraft. With plain SoundCraft, `--instruments auto` (the default)
uses the synths. If you use a CC-BY instrument in music you share, credit it. `CREDITS.md` in the
library folder (`song2daw instruments path`) lists the credits.

## Try SoundCraft in a browser

SoundCraft has a browser version. This repository publishes it on GitHub Pages:
**https://seeingsitesinc.github.io/suno2daw/** (on a phone, tablet or any computer; nothing is uploaded).
Run `song2daw bundle song.scraft` in a project folder and open the `song.scraftz` it writes there with
File > Open Session. See [the walkthrough](docs/WALKTHROUGH.md#4b-or-open-it-in-a-browser).

## Usage

```sh
song2daw run song.mp3 -o out/                    # convert, separate, transcribe, build, render
song2daw run --stems song-stems/ -o out/         # use stems you already have (a generator's stem export)
song2daw run song.mp3 --stems song-stems/ -o out/   # stems, plus the full song as the reference
song2daw run song.wav -o out/ --bpm 87           # override the tempo (when detection picks half or double time)
song2daw run song.wav -o out/ --snap-key         # move out-of-key notes to the nearest scale tone
song2daw run song.wav -o out/ --parts drums,bass # only some parts
song2daw run song.wav -o out/ --quantize 0.7     # 70 % quantize: keeps some feel
song2daw run song.wav -o out/ --stem-gate -40    # keep quieter stems (by default, stems < -30 dB vs the mix are skipped)

song2daw inspect song.scraft                     # session summary: tracks, clip ids, instruments (JSON)
song2daw notes song.scraft Bass                  # one track's notes
song2daw edit song.scraft 'mix.volume={"tracks":["Keys"],"db":-8}' --bounce renders/v2.wav   # backed up first
song2daw undo song.scraft                        # revert the last edit
song2daw bundle song.scraft                      # one .scraftz file for SoundCraft in the browser
song2daw compare renders/v2.wav song.wav         # what to change to match the original
song2daw ears render.wav                         # loudness, balance and width as JSON
song2daw analyze song.wav                        # tempo, downbeat and key only
song2daw commands                                # every SoundCraft command and its parameters
song2daw doctor                                  # check the installation
```

Stems are recognised by filename: `drums`, `bass`, `vocals`/`vox`, `piano`/`keys`, `guitar`,
`other`/`synth`/`pad`/`strings`. Demucs (`htdemucs_6s`) produces exactly those names. Words that every
name shares are taken as the song's title, so `Bass Drop (Keys).wav` is the keys. Stems can be in any
format the song can (MP3 and M4A too).

Running into a folder again rebuilds the project there. The session that was there comes back with
`song2daw undo song.scraft`, and a `song.wav`, `CLAUDE.md` or `.mcp.json` of your own is kept.

| Part | Transcribed with | Cleanup | Plays on |
|---|---|---|---|
| drums | band-split onset detector, General MIDI notes (36 kick, 38 snare, 42/46 hats) | 1/16 grid, duplicates merged | `drum_synth` |
| bass | Basic Pitch, split at re-attacks | octave ghosts removed, one note at a time (lowest) | `subtractive_synth` |
| piano, guitar, other | Basic Pitch, split at re-attacks | overtones removed, fragments joined, 1/16 grid | `subtractive_synth` |
| vocals | Basic Pitch with stricter onsets → "Vocal Melody" | one note at a time (highest) | `subtractive_synth`; the real vocal audio stays in the session |

Instruments, ranges, levels and sends per part are in `src/song2daw/roles.py`.

## How well it works

`bench/synthetic.py` renders a known 16-bar arrangement (drums, bass, keys, synth arp, lead line at
104 BPM, starting 0.73 s in) to stems with SoundCraft. It then runs the pipeline and scores the MIDI
note by note: pitch must match exactly and the onset must be within 1/8 beat. There are two modes.

**From stems** (`--stems`, the best case: clean, isolated parts):

| | Raw F1 | After cleanup F1 | Precision | Recall |
|---|---|---|---|---|
| Drums | 0.99 | 0.99 | 0.99 | 0.99 |
| Bass | 0.55 | 0.76 | 0.82 | 0.71 |
| Keys (chords) | 0.84 | 0.97 | 0.94 | 1.00 |
| Synth arp | 0.81 | 1.00 | 1.00 | 1.00 |
| Lead line | 0.96 | 0.96 | 1.00 | 0.93 |

**From one mixed file** (`--from-mix`: the stems are summed and the full pipeline runs, Demucs
included, as it would on a real song; measured before hats under a snare were written, which adds to
the drums):

| | After cleanup F1 | Precision | Recall |
|---|---|---|---|
| Drums | 0.91 | 0.99 | 0.83 |
| Bass | 0.76 | 0.77 | 0.75 |
| Keys | 0.65 | 0.70 | 0.61 |
| All pitched parts pooled (was each note captured by *some* track?) | 0.72 | 0.71 | 0.72 |

In both modes tempo comes out at 104.0 BPM and the first downbeat within 0.03 s. In from-mix mode
Demucs put the synth arp and the lead into its one "other" stem, which is why the pooled score is the
fair number for those two parts. The empty `guitar` and `vocals` stems (about 45-50 dB under the mix)
were skipped instead of producing hundreds of phantom notes. Demucs varies a little from run to run.

Two steps exist because of what separation does to transcription:
- **Stem gate:** stems more than 30 dB under the mix are skipped (`--stem-gate`). Without it, the
  vocal stem of an instrumental becomes a track of invented notes.
- **Bleed removal:** when one pitch starts at the same moment in two stems, the copy whose fundamental
  is more than 12 dB quieter in its own stem's audio is dropped (`--keep-bleed` turns this off). Notes
  with no energy at their pitch, 15 dB under the stem's median note, are also dropped. Real
  doublings at similar levels survive.

Real songs are denser than this benchmark, so plan on a correction pass. Fixing transcription against
the `Ref` stems is the first item in the producer checklist for that reason.

- **Octave phantoms:** a transcriber often also hears the note an octave below the one played. Where
  the octave above is louder and the lower pitch is 6 dB or more weaker in the audio, the lower note
  is dropped. With the benchmark's other parts bled into each stem on purpose, that removed 116 of
  160 phantoms and none of 601 real notes.

**Tempo that moves.** When the beats clearly leave a straight grid (a live band speeding up, a slow
ending), song2daw follows them: the session, the MIDI files and `daw-export/` get a tempo map with one
tempo per bar, and notes are placed on those bars. On drum loops sliding from 98 to 122 BPM, wandering
like a live band or switching tempo each section, beats land within 0.07 of a beat (95th percentile).
`--steady` keeps one tempo whatever the beats do.

Known weak spots:
- some octave phantoms remain in busy stems, mostly where another part really is playing that note.
- a hi-hat struck with a very bright snare can't be heard apart from it, so it is written only where
  the hats keep an even pulse on both sides.
- bass notes re-struck while the previous one is still ringing are sometimes merged.
- a sudden slow-down over the last few beats is smoothed, so the very last notes can be up to half a
  beat out.

Separation of the 41 s benchmark took 16 s on a 4-core cloud CPU (htdemucs_6s, one shift), so about
0.4x the song's length plus model start-up. A GPU is much faster. The first run downloads about 80 MB of model weights from `dl.fbaipublicfiles.com`.

## Tests

```sh
pip install -e ".[transcribe,dev]"
pytest                                                      # unit tests, a few seconds
SOUNDCRAFT_CLI=$(which soundcraft-cli) pytest tests/test_benchmark.py   # the benchmark, ~30 s
SONG2DAW_FROM_MIX=1 SOUNDCRAFT_CLI=$(which soundcraft-cli) pytest tests/test_benchmark.py  # + Demucs, ~1.5 min
```

## Notes

- **Rights:** use songs you have the rights to. For generated songs, that depends on the generator's
  terms and your plan.
- **SoundCraft** is pre-alpha. The headless parts used here (MIDI import, instruments, inserts, sends,
  bounce, MCP) work well. Its own audio-to-MIDI is monophonic, which is why this tool exists.
- SoundCraft is a Pro Tools-style linear DAW: you arrange on a timeline, and there is no clip-launching
  session view. For that workflow, use `daw-export/` in Ableton or any other DAW.

## License

MIT. Uses [Basic Pitch](https://github.com/spotify/basic-pitch) (Apache-2.0),
[Demucs](https://github.com/facebookresearch/demucs) (MIT), [librosa](https://librosa.org) (ISC) and
drives [SoundCraft](https://github.com/storytold/soundcraft) (MIT or Apache-2.0).
