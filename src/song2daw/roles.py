"""What each stem becomes: how it is transcribed and cleaned, and its SoundCraft instrument."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

AUDIO_EXTS = {".wav", ".flac", ".aif", ".aiff", ".mp3", ".ogg", ".m4a", ".aac", ".opus"}


@dataclass(frozen=True)
class Role:
    name: str  # track name in the session
    transcriber: str  # "pitch" (polyphonic), "lead" (one note at a time), "drums", or "none"
    pitch_range: tuple[int, int] = (0, 127)
    monophonic: bool = False  # keep one note at a time (lowest for bass, highest for leads)
    keep_lowest: bool = False
    grid: float = 0.25  # quantize grid in beats (0.25 = 1/16 note)
    min_beats: float = 0.125  # drop notes shorter than this after quantizing
    instrument: str = "subtractive_synth"
    instrument_params: dict = field(default_factory=dict)
    inserts: tuple[tuple[str, dict], ...] = ()
    reverb_send_db: float | None = None
    volume_db: float = 0.0
    match_offset_db: float = 0.0  # level matching: sit this far from the stem's loudness
    color: int = 0


ROLES: dict[str, Role] = {
    "drums": Role(
        "Drums", "drums", instrument="drum_synth", grid=0.25, min_beats=0.0,
        inserts=(("compressor", {}),), volume_db=-2.0, color=1,
    ),
    "bass": Role(
        "Bass", "pitch", pitch_range=(23, 60), monophonic=True, keep_lowest=True,
        instrument_params={"cutoff": 700.0, "resonance": 15.0, "amp_sustain": 85.0, "amp_release": 80.0},
        inserts=(("eq_7band", {}), ("compressor", {})), volume_db=-3.0, color=2,
    ),
    "piano": Role(
        "Keys", "pitch", pitch_range=(36, 96),
        instrument_params={"cutoff": 4000.0, "amp_attack": 3.0, "amp_decay": 900.0, "amp_sustain": 35.0,
                           "amp_release": 400.0},
        reverb_send_db=-10.0, volume_db=-6.0, color=3,
    ),
    "guitar": Role(
        "Guitar", "pitch", pitch_range=(40, 88),
        instrument_params={"cutoff": 2500.0, "amp_attack": 2.0, "amp_decay": 600.0, "amp_sustain": 40.0},
        reverb_send_db=-12.0, volume_db=-7.0, color=4,
    ),
    "other": Role(
        "Synths", "pitch", pitch_range=(36, 100),
        instrument_params={"amp_attack": 120.0, "amp_release": 900.0, "cutoff": 3000.0},
        reverb_send_db=-8.0, volume_db=-9.0, color=5,
    ),
    "vocals": Role(
        "Vocal Melody", "lead", pitch_range=(45, 84), monophonic=True, grid=0.25, min_beats=0.25,
        instrument_params={"amp_attack": 20.0, "cutoff": 3500.0, "glide": 40.0},
        reverb_send_db=-10.0, volume_db=-8.0, color=6, match_offset_db=-8.0,
    ),
}

# Filename keywords for each role: Demucs names ("drums.wav") and common Suno/DAW stem names.
_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("vocals", ("vocal", "vox", "voice", "lead_vocal", "backing")),
    ("drums", ("drum", "kick", "snare", "perc", "beat")),
    ("bass", ("bass", "808", "sub")),
    ("piano", ("piano", "keys", "keyboard", "organ", "rhodes")),
    ("guitar", ("guitar", "gtr")),
    ("other", ("other", "synth", "pad", "strings", "lead", "fx", "instrument", "melody")),
]


def role_for_stem(path: str | Path) -> str | None:
    stem = re.sub(r"[^a-z0-9]+", "_", Path(path).stem.lower())
    for role, words in _KEYWORDS:
        if any(w in stem for w in words):
            return role
    return None


def find_stems(folder: str | Path) -> dict[str, Path]:
    """Map role -> stem file for every audio file in ``folder`` whose name says what it is.

    Two files for one role (say, "lead vocal" and "backing vocal"): the first, by name, wins; the rest are
    returned under ``role:2``, ``role:3``... so nothing is silently dropped.
    """
    found: dict[str, Path] = {}
    for f in sorted(Path(folder).iterdir()):
        if f.suffix.lower() not in AUDIO_EXTS:
            continue
        role = role_for_stem(f)
        if role is None:
            continue
        key, i = role, 2
        while key in found:
            key, i = f"{role}:{i}", i + 1
        found[key] = f
    return found


def role_of(key: str) -> Role:
    return ROLES[key.split(":")[0]]
