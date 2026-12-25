"""Note model and Standard MIDI File I/O.

Notes are kept in two time bases:

* ``Note``: seconds, straight from a transcriber.
* ``BeatNote``: beats (quarter notes) on the session's tempo grid, after ``clean.retime``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import mido

PPQ = 480
DRUM_CHANNEL = 9  # MIDI channel 10


@dataclass(frozen=True)
class Note:
    start: float  # seconds
    end: float  # seconds
    pitch: int
    velocity: int = 100

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class BeatNote:
    start: float  # beats from bar 1, beat 1 of the session
    end: float  # beats
    pitch: int
    velocity: int = 100

    @property
    def duration(self) -> float:
        return self.end - self.start

    def with_(self, **kw) -> "BeatNote":
        return replace(self, **kw)


def write_midi(
    path: str | Path,
    notes: list[BeatNote],
    bpm: float | list[tuple[float, float]],
    *,
    name: str = "",
    channel: int = 0,
    numerator: int = 4,
    denominator: int = 4,
) -> Path:
    """Write ``notes`` as a type-1 SMF at ``bpm``: one tempo, or (beat, BPM) where each starts.
    Beats become ticks at ``PPQ``."""
    path = Path(path)
    mid = mido.MidiFile(type=1, ticks_per_beat=PPQ)
    meta = mido.MidiTrack()
    tempos = [(0.0, bpm)] if isinstance(bpm, (int, float)) else bpm
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(tempos[0][1]), time=0))
    meta.append(mido.MetaMessage("time_signature", numerator=numerator, denominator=denominator, time=0))
    at = 0
    for beat, value in tempos[1:]:
        tick = round(beat * PPQ)
        meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(value), time=tick - at))
        at = tick
    mid.tracks.append(meta)

    track = mido.MidiTrack()
    if name:
        track.append(mido.MetaMessage("track_name", name=name, time=0))
    events: list[tuple[int, int, int, int]] = []  # (tick, order, pitch, velocity); offs sort before ons
    for n in notes:
        on = max(0, round(n.start * PPQ))
        off = max(on + 1, round(n.end * PPQ))
        vel = int(min(127, max(1, n.velocity)))
        events.append((on, 1, n.pitch, vel))
        events.append((off, 0, n.pitch, 0))
    events.sort()
    now = 0
    for tick, kind, pitch, vel in events:
        msg_type = "note_on" if kind == 1 else "note_off"
        track.append(mido.Message(msg_type, note=pitch, velocity=vel, channel=channel, time=tick - now))
        now = tick
    track.append(mido.MetaMessage("end_of_track", time=0))
    mid.tracks.append(track)
    path.parent.mkdir(parents=True, exist_ok=True)
    mid.save(path)
    return path


def read_midi_seconds(path: str | Path) -> list[Note]:
    """Read every note of a MIDI file in seconds, following its tempo map."""
    mid = mido.MidiFile(path)
    notes: list[Note] = []
    open_notes: dict[tuple[int, int], tuple[float, int]] = {}
    t = 0.0
    for msg in mid:  # iterating a MidiFile yields messages with time in seconds
        t += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            open_notes[(msg.channel, msg.note)] = (t, msg.velocity)
        elif msg.type in ("note_off", "note_on"):
            key = (msg.channel, msg.note)
            if key in open_notes:
                start, vel = open_notes.pop(key)
                if t > start:
                    notes.append(Note(start, t, msg.note, vel))
    notes.sort(key=lambda n: (n.start, n.pitch))
    return notes
