"""Separation leaves quiet copies of every part in the other stems ("bleed"), and the transcriber writes
them out as real notes. This module removes them.

* ``stem_level_db``: a stem's loudness relative to the mix. Stems far below the mix (the vocal stem of an
  instrumental, the guitar stem of a song with no guitar) hold only bleed and residue, and are skipped.
* ``remove_bleed``: when two stems hold the same pitch starting at the same moment, compare how loud
  that pitch actually is in each stem's audio (constant-Q energy at the note's fundamental, just after its
  onset). The copy that is much quieter is bleed and is dropped. A real doubling (two parts playing the
  same note at similar levels) survives.
* ``drop_suboctaves``: a transcriber often hears a note an octave below the one played as well. In the
  audio such a phantom's own pitch is far quieter than the octave above it.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import librosa
import numpy as np

from .notes import Note

SR = 22050
HOP = 256
FMIN_MIDI = 21  # A0


def stem_level_db(stem: str | Path, mix: str | Path) -> float:
    def rms_db(p: str | Path) -> float:
        y, _ = librosa.load(str(p), sr=SR, mono=True)
        return float(20 * np.log10(np.sqrt(np.mean(y ** 2)) + 1e-12))
    return rms_db(stem) - rms_db(mix)


class PitchEnergy:
    """Constant-Q magnitude of one stem, one bin per semitone from A0, in absolute (not normalised) dB,
    so values from different stems compare directly."""

    def __init__(self, path: str | Path):
        y, _ = librosa.load(str(path), sr=SR, mono=True)
        C = np.abs(librosa.cqt(y, sr=SR, hop_length=HOP, fmin=librosa.midi_to_hz(FMIN_MIDI),
                               n_bins=88, bins_per_octave=12))
        self.db = 20 * np.log10(C + 1e-9)

    def at(self, note: Note, window: float = 0.1) -> float:
        row = note.pitch - FMIN_MIDI
        if not 0 <= row < self.db.shape[0]:
            return -180.0
        f0 = int(note.start * SR / HOP)
        f1 = max(f0 + 1, int(min(note.end, note.start + window) * SR / HOP))
        seg = self.db[row, f0:f1]
        return float(seg.max()) if seg.size else -180.0


def remove_bleed(parts: dict[str, list[Note]], energies: dict[str, PitchEnergy], *,
                 margin_db: float = 12.0, onset_tol: float = 0.06) -> tuple[dict[str, list[Note]], dict[str, int]]:
    """Drop notes that are much quieter copies of a note in another stem. Returns the kept notes per part
    and how many were dropped from each."""
    level = {k: [energies[k].at(n) for n in notes] for k, notes in parts.items() if k in energies}
    keys = list(level)
    dropped = {k: set() for k in parts}
    # Index every note by pitch for quick cross-stem lookup.
    by_pitch: dict[int, list[tuple[str, int, Note]]] = {}
    for k in keys:
        for i, n in enumerate(parts[k]):
            by_pitch.setdefault(n.pitch, []).append((k, i, n))
    for k in keys:
        for i, n in enumerate(parts[k]):
            mine = level[k][i]
            for k2, j, m in by_pitch.get(n.pitch, ()):
                if k2 == k or abs(m.start - n.start) > onset_tol:
                    continue
                if level[k2][j] - mine > margin_db:
                    dropped[k].add(i)
                    break
    kept = {k: [n for i, n in enumerate(notes) if i not in dropped[k]] for k, notes in parts.items()}
    return kept, {k: len(v) for k, v in dropped.items()}


def drop_weak(notes: list[Note], energy: PitchEnergy, floor_db: float = -15.0) -> tuple[list[Note], int]:
    """Drop notes whose fundamental, in their own stem, is ``floor_db`` or more below the stem's median
    note. On the benchmark, real notes sit within ~9 dB of the median and a tail of wrong ones 16-40 dB
    below it."""
    if len(notes) < 8:
        return notes, 0
    levels = np.array([energy.at(n) for n in notes])
    keep = levels >= np.median(levels) + floor_db
    return [n for n, k in zip(notes, keep) if k], int((~keep).sum())


def drop_suboctaves(notes: list[Note], energy: PitchEnergy, margin_db: float = 6.0) -> tuple[list[Note], int]:
    """Drop phantom notes an octave below real ones: a quieter note under a louder one an octave up, whose
    own pitch is ``margin_db`` or more below that octave in the audio. On the benchmark's stems with other
    parts bled into them this drops 116 of 160 phantoms and none of the 601 real notes, whose octaves sit
    no more than ~4 dB over them. Not for a bass line, where the lower note is the one to trust."""
    above: dict[int, list[Note]] = {}
    for n in notes:
        above.setdefault(n.pitch, []).append(n)

    def phantom(n: Note) -> bool:
        louder = any(m.velocity > n.velocity and min(m.end, n.end) - max(m.start, n.start) > 0.5 * n.duration
                     for m in above.get(n.pitch + 12, ()))
        return louder and energy.at(replace(n, pitch=n.pitch + 12), 0.15) - energy.at(n, 0.15) >= margin_db

    kept = [n for n in notes if not phantom(n)]
    return kept, len(notes) - len(kept)
