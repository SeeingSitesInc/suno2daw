# Agent playbook: produce this song

For any AI agent that can run shell commands (Grok Build, Claude Code, Codex, Gemini CLI, ...). Everything
below works with plain commands; no MCP client is needed. Run every command from this folder.

## What is here

| | |
|---|---|
| Tempo | $bpm BPM, $beats_per_bar/4 |
| Key | $key (detector confidence $key_conf) |
| Length | $duration s |
| Timeline | bar 1 is an empty lead-in; **bar 2 beat 1 is the song's first downbeat** |

| Track | Plays | Notes | From stem |
|---|---|---|---|
$tracks

The session also holds `Verb` (a plate-reverb aux, fed by the `Verb Bus` sends), muted `Ref ...` audio
tracks with every original stem and `Ref Original Mix`, and an audible `Vocals` track if the song has
a voice.

Files: `song.scraft` (the session), `song.wav` (the original, converted), `midi/` (cleaned MIDI),
`midi/raw/` (before cleanup), `analysis.json`, `renders/` (your bounces go here).

## Rules

1. Look before you change: run `song2daw inspect song.scraft` first and after every change.
2. Every `song2daw edit` backs the session up first; `song2daw undo song.scraft` reverts the last edit.
   One `edit` call with several commands is one undo step. If any command in it fails, nothing is saved.
3. You cannot hear. After each change, bounce and measure:
   `song2daw compare renders/<name>.wav song.wav`. Act on its notes.
4. Ask the user before big creative changes: new sections, a different genre, deleting a part.
   Small, reversible fixes and mix moves you can make and then report.
5. Write files only inside this folder.

## Commands

```sh
song2daw inspect song.scraft                 # tracks, clip ids, instruments, inserts, volumes (JSON)
song2daw notes song.scraft "Bass"            # one track's notes: clip id, then notes by index
song2daw edit song.scraft 'ID={json}' ['ID={json}' ...] [--bounce renders/x.wav]
song2daw undo song.scraft
song2daw compare renders/x.wav song.wav      # loudness, tonal balance, width vs the original
song2daw commands                            # every SoundCraft command id with its parameters
```

Positions are `"bars_beats:BAR|BEAT|TICK"` strings (`"bars_beats:2|1|000"` = bar 2, beat 1), `{"seconds": x}`,
or sample numbers. MIDI timing is in ticks, 480 per quarter note. Tracks are named, clips are numbered
(ids from `inspect`), and notes within a clip are numbered by index (from `notes`).

Verified examples (quote each whole `ID={json}` argument in single quotes):

```sh
# MIDI: fix notes in clip 9 (clip ids from inspect, note indices from notes)
song2daw edit song.scraft 'midi.note_edit={"clip":9,"index":0,"pitch":57,"velocity":70}'
song2daw edit song.scraft 'midi.notes_move={"clip":9,"indices":[1,2],"semitones":12}'
song2daw edit song.scraft 'midi.note_delete={"clip":9,"indices":[3]}'
song2daw edit song.scraft 'midi.note_add={"clip":9,"pitch":72,"start_ticks":3840,"length_ticks":480,"velocity":90}'
song2daw edit song.scraft 'event.quantize={"grid":"1/8","strength":80,"clips":[9]}'
song2daw edit song.scraft 'event.transpose={"semitones":-12,"clips":[9]}'

# Harmony and structure
song2daw edit song.scraft 'event.extract_chords={"tracks":["Keys"],"start":"bars_beats:2|1|000","end":"bars_beats:18|1|000"}'
song2daw edit song.scraft 'markers.add={"name":"Chorus","at":"bars_beats:18|1|000"}'
song2daw edit song.scraft 'edit.duplicate={"tracks":["Keys"],"start":"bars_beats:2|1|000","end":"bars_beats:4|1|000"}'

# Sound
song2daw edit song.scraft 'mix.instrument={"track":"Keys","plugin":"subtractive_synth","params":{"cutoff":2500,"amp_attack":5}}'
song2daw edit song.scraft 'mix.instrument_param={"track":"Bass","param":"cutoff","value":400}'
song2daw edit song.scraft 'mix.sampler_load={"track":"Keys","path":"'"$$PWD"'/samples/piano-C4.wav","params":{"root_note":60}}'
song2daw instruments list                     # sampled instruments: [starter]/[full] = installed, with paths
song2daw instruments get wurlitzer            # download one (then use its path below)
song2daw edit song.scraft 'mix.sampler_load_sfz={"track":"Keys","path":"/path/from/instruments/list/instrument.sfz"}'

# Mix (stereo tracks have two pan knobs: index 0 = left, 1 = right)
song2daw edit song.scraft 'mix.volume={"tracks":["Keys"],"db":-8}'
song2daw edit song.scraft 'mix.pan={"tracks":["Keys"],"pan":-0.6,"index":0}' 'mix.pan={"tracks":["Keys"],"pan":0.2,"index":1}'
song2daw edit song.scraft 'mix.insert={"track":"Drums","slot":1,"plugin":"saturator"}'
song2daw edit song.scraft 'mix.insert_param={"track":"Drums","slot":1,"param":"drive","value":3}'
song2daw edit song.scraft 'mix.send={"track":"Synths","bus":"Verb Bus","level_db":-12}'
song2daw edit song.scraft 'mix.mute={"tracks":["Ref Bass"],"value":false}'

# Deliver
song2daw edit song.scraft --bounce renders/final.wav 'mix.volume={"tracks":["Keys"],"db":-8}'
song2daw edit song.scraft 'file.bounce_stems={"dir":"'"$$PWD"'/renders/stems"}'
song2daw edit song.scraft 'file.export_midi={"path":"'"$$PWD"'/renders/song.mid"}'
```

Built-in instruments: `subtractive_synth` (params `osc2_semitones`, `osc2_detune`, `osc_mix`, `cutoff`,
`resonance`, `filter_env_amount`, `amp_attack`, `amp_decay`, `amp_sustain`, `amp_release`, `filter_attack`,
`filter_decay`, `filter_sustain`, `filter_release`, `glide`, `velocity`, `level`), `drum_synth` (General
MIDI: 36 kick, 38 snare, 42 closed hat, 46 open hat) and `sampler` (any audio file across the keyboard).
Effects for `mix.insert`: `eq_7band`, `eq_1band`, `compressor`, `expander_gate`, `de_esser`, `maximizer`,
`channel_strip`, `room_reverb`, `plate_reverb`, `mod_delay`, `chorus`, `flanger`, `phaser`, `saturator`,
`lofi`, `auto_pan`, `pitch_shifter`, and others (`song2daw commands`). Use full paths (`$$PWD/...`) in
file parameters.

## The production pass

Work in this order. Bounce and compare after each stage.

1. **Check the transcription.** For each MIDI track, run `notes` and compare with its `Ref` stem. Use
   `event.extract_chords` on Keys/Synths to get each bar's chord, then fix notes that fight it: wrong
   octaves (bass especially), missing chord tones, stray short notes. Drums: kick and snare first,
   then hats.
2. **Mark the structure.** Add markers for intro, verse, chorus, bridge and outro.
3. **Sound design.** Choose an instrument or patch for each part.
4. **Mix.** Gain-stage so the mix peaks around -6 dBFS. Pan the parts apart, keeping kick, snare, bass
   and vocal centred. Send keys, synths and vocals to the reverb.
5. **Match the original.** Use `song2daw compare renders/x.wav song.wav` until loudness is within 1 LU and
   no band is off by 3 dB or more, or the user prefers otherwise.
6. **Deliver.** Bounce `renders/final.wav` and the stems, export the MIDI, then report what you changed and
   what still differs from the original.

## If something fails

- `error: ... no track named` → names are case-sensitive. Get them from `inspect`.
- `bad parameters` → run `song2daw commands | grep <id>` and read the parameter list.
- The session looks wrong after an edit → `song2daw undo song.scraft`.
- `soundcraft-cli not found` → `song2daw doctor` says what's missing.
