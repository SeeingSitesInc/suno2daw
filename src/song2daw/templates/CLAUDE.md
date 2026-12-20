# Producer brief

You are producing this song in **SoundCraft**, a DAW you drive through its MCP server (`soundcraft`,
configured in `.mcp.json`, confined to this folder). `song2daw` turned an AI-generated song into stems
and MIDI and built the session below. Your job is to turn it into a finished production that the user
can edit further.

## The song

| | |
|---|---|
| Tempo | $bpm BPM, $beats_per_bar/4 |
| Key | $key (detector confidence $key_conf; trust your ears on the MIDI over this) |
| Length | $duration s of original audio |
| Timeline | bar 1 is a lead-in; **bar 2 beat 1 is the song's first downbeat**. The original audio starts at $offset s |

| Track | Plays | Notes | From stem |
|---|---|---|---|
$tracks

Plus `Verb` (plate reverb aux fed by the `Verb Bus` sends), muted `Ref ...` tracks holding every
original stem and `Ref Original Mix`, and an audible `Vocals` audio track when the song has vocals.

Files: `song.scraft` (the session), `midi/` (cleaned MIDI), `midi/raw/` (before cleanup),
`analysis.json`, `session.steps` (the commands that built the session), `renders/` (put bounces here).

## How to work

1. `open_session` with `song.scraft`, then `inspect_session` to see the tracks, clips and mixer.
2. Make changes with `execute` / `batch`. Check each one by inspecting again: SoundCraft returns the
   undo label, and anything can be reverted with `edit.undo`.
3. Bounce to `renders/` with `bounce_mix` (it reports peak and LUFS). Then measure it against the original:
   `song2daw compare renders/<file>.wav song.wav` (via Bash). This tells you about
   loudness, tonal balance and width, because you cannot listen. Iterate until the notes it prints are acceptable.
4. Save with `save_session` (`replace: true` to keep working in `song.scraft`), or save versions
   as `song-v2.scraft` and so on.

Ask the user before large creative changes (new sections, swapping genre, deleting parts). Small, reversible
mix and clean-up moves you can just make and report.

## SoundCraft command cheat sheet (verified)

- Discover: `list_commands`; every command has a params doc. Positions are samples, `{"seconds": x}` or
  `"bars_beats:5|1|000"`. Tracks by name or id, clips by id.
- No MCP? Everything also works from the shell: see `AGENTS.md` (`song2daw inspect / notes / edit / undo`).
- MIDI: `midi.notes {clip}` lists a clip's notes; `midi.note_add {clip, pitch, start_ticks, length_ticks,
  velocity}`, `midi.note_edit {clip, index, ...}`, `midi.note_delete {clip, indices}`, `midi.notes_move {clip,
  indices, ticks, semitones}`; notes are addressed by index; 480 ticks per quarter note.
  `event.quantize {grid:"1/16", strength, swing, clips}`, `event.transpose {semitones, clips}`.
- Arrange: `edit.copy`/`edit.paste {tracks, at}`, `edit.duplicate {tracks, start, end}`, `edit.repeat
  {count}`, `markers.add {name, at}` for sections, `event.extract_chords {tracks, start, end}` names each bar's
  chord (it needs the range).
- Sound: `mix.instrument {track, plugin, params}` with built-ins `subtractive_synth`, `drum_synth`
  (General MIDI drums: 36 kick, 38 snare, 42/46 hats), `sampler` (load any audio with `mix.sampler_load
  {track, path, params:{root_note}}`), or `clap:...`/`vst3:...`/`au:...` plugins.
  Sampled instruments (WaveCraft): `mix.sampler_load_sfz {track, path}` loads a multi-sampled instrument.
  `song2daw instruments list` shows the library (drum kits, basses, pianos, electric pianos, guitars,
  strings, brass, woodwinds) with each instrument's `path`; `song2daw instruments get ID` downloads one.
  The table above says which instrument each track uses.
  `mix.instrument_param {track, param, value}`. Synth params: `osc2_semitones`, `osc2_detune`, `osc_mix`,
  `cutoff`, `resonance`, `filter_env_amount`, `amp_attack/decay/sustain/release`, `filter_*`, `glide`,
  `velocity`, `level`.
- Mix: `mix.volume {tracks, db}`, `mix.pan {tracks, pan, index}` (stereo tracks: index 0 = left, 1 = right), `mix.mute`, `mix.solo`,
  `mix.insert {track, slot, plugin, params}` with `eq_7band`, `eq_1band`, `compressor`, `expander_gate`,
  `de_esser`, `maximizer`, `channel_strip`, `room_reverb`, `plate_reverb`, `mod_delay`, `chorus`,
  `flanger`, `phaser`, `saturator`, `lofi`, `auto_pan`, ...
- Sends need a bus: `mix.new_bus {name}`, then an aux `track.new {kind:"aux", name}`, then
  `track.input {tracks:[aux], input: bus}`, then `mix.send {track, bus, level_db}`.
- `file.import_midi {path}` creates a new instrument track named after the MIDI track.
- Render: `bounce_mix`, `file.bounce_stems {dir}`, `file.export_midi`.

See `producer-checklist.md` for the production pass order.
