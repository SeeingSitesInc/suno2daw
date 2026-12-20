# Production pass checklist

Work top to bottom. Bounce and compare after each stage.

## 1. Fix the transcription
- Solo each MIDI track against its `Ref` stem (mute the MIDI, unmute the Ref, and compare the note lists with
  `midi.notes`). Remove stray notes, fix wrong octaves (bass especially) and fill in missing chord tones.
- `event.extract_chords` on the Keys/Synths tracks gives the chord for each bar. Use it to correct notes
  that fight the harmony.
- Drums: check kick and snare placement first, then hats. Add ghost notes and fills by hand where the
  transcription missed them.

## 2. Arrangement
- Add section markers (`markers.add`): intro, verse, pre, chorus, bridge, outro.
- Tighten repeated sections: copy the best-played chorus over weaker copies.
- Optional: extend or rearrange only when the user asks for it.

## 3. Sound design
- Pick instruments per part (built-ins, samples through `sampler`, or the user's CLAP/VST3 plugins).
- Layer if it helps, for example a sub sine under the bass, or a pad an octave above the keys.

## 4. Mix
- Gain-stage the faders so the mix peaks around -6 dBFS before the master processing.
- EQ to carve space: high-pass everything but kick and bass, and leave room for the vocal at 1-4 kHz.
- Compress drums and bass, and send keys, synths and vocal to the reverb.
- Pan: keep kick, snare, bass and vocal in the centre, and spread the other parts.

## 5. Master and deliver
- A `maximizer` on the master path, to reach the reference loudness (`song2daw compare` tells you the gap).
- Bounce `renders/final.wav` and stems (`file.bounce_stems`), export MIDI (`file.export_midi`), and save.
- Report what changed and what still sounds unlike the original.
