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


def _words(path: str | Path) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", Path(path).stem.lower()) if w]


def role_for_stem(path: str | Path) -> str | None:
    return _role_in(_words(path))


def _role_in(name: list[str]) -> str | None:
    stem = "_".join(name)
    for role, words in _KEYWORDS:
        if any(w in stem for w in words):
            return role
    return None


def _shared(names: list[list[str]]) -> int:
    """How many words every name starts with."""
    n = 0
    while all(len(w) > n for w in names) and len({w[n] for w in names}) == 1:
        n += 1
    return n


def _roles_by_name(files: list[Path]) -> dict[Path, str | None]:
    """Each file's role. The words all the names share are the song's title, not the part: in "Bass Drop
    (Drums)", "Bass Drop (Keys)" and "Bass Drop" only what differs counts, and the last one, with
    nothing left, is the whole song."""
    names = [_words(f) for f in files]
    if len(names) > 1:
        head = _shared(names)
        rest = [w[head:] for w in names]
        tail = _shared([w[::-1] for w in rest])
        rest = [w[:len(w) - tail] for w in rest]
        if any(_role_in(w) for w in rest):
            names = rest
    return {f: _role_in(w) for f, w in zip(files, names)}


def find_stems(folder: str | Path) -> dict[str, Path]:
    """Map role -> stem file for every audio file in ``folder`` whose name says what it is.

    Two files for one role (say, "lead vocal" and "backing vocal"): the first, by name, wins; the rest are
    returned under ``role:2``, ``role:3``... so nothing is silently dropped. An "instrumental" beside the
    separate instruments is all of them again, so it is left out; beside only a vocal, it is a part.
    """
    found: dict[str, Path] = {}
    roles = _roles_by_name(sorted(f for f in Path(folder).iterdir() if f.suffix.lower() in AUDIO_EXTS))
    whole = {f for f in roles if "instrumental" in _words(f)}
    if any(role not in (None, "vocals") for f, role in roles.items() if f not in whole):
        roles = {f: role for f, role in roles.items() if f not in whole}
    for f, role in roles.items():
        if role is None:
            continue
        key, i = role, 2
        while key in found:
            key, i = f"{role}:{i}", i + 1
        found[key] = f
    return found


def role_of(key: str) -> Role:
    return ROLES[key.split(":")[0]]
