"""Audio stem -> notes in seconds.

* Pitched stems: Spotify's Basic Pitch (polyphonic, ONNX model, CPU-friendly).
* Drums: a band-split onset detector that writes General MIDI drum notes (36 kick, 38 snare, 42 closed hat,
  46 open hat), the map SoundCraft's ``drum_synth`` plays. It is a heuristic: good on the punchy, separated
  drums Demucs gives, weak on ghost notes, toms and cymbals. ``transcribe_drums`` is the place to plug in
  a learned drum-transcription model.
"""

from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np

from .notes import Note
from .roles import Role

KICK, SNARE, CLOSED_HAT, OPEN_HAT = 36, 38, 42, 46


def transcribe_pitched(path: str | Path, role: Role, *, onset_threshold: float = 0.5,
                       frame_threshold: float = 0.3, min_note_ms: float = 80.0) -> list[Note]:
    try:
        from basic_pitch import FilenameSuffix, build_icassp_2022_model_path
        from basic_pitch.inference import predict
    except ImportError as e:  # pragma: no cover - depends on the optional extra
        raise RuntimeError("pitched transcription needs Basic Pitch: pip install 'song2daw[transcribe]'") from e
    lo, hi = role.pitch_range
    model = build_icassp_2022_model_path(FilenameSuffix.onnx)
    model_output, _, events = predict(
        str(path), model,
        onset_threshold=onset_threshold,
        frame_threshold=frame_threshold,
        minimum_note_length=min_note_ms,
        minimum_frequency=float(librosa.midi_to_hz(lo)),
        maximum_frequency=float(librosa.midi_to_hz(hi)),
        multiple_pitch_bends=False,
        melodia_trick=True,
    )
    notes = []
    for start, end, pitch, amplitude, *_ in events:
        vel = int(np.clip(round(30 + 97 * float(amplitude)), 1, 127))
        notes.append(Note(float(start), float(end), int(pitch), vel))
    notes = split_reattacks(notes, model_output["onset"])
    if role.monophonic:
        notes = split_at_audio_onsets(notes, path)
    notes.sort(key=lambda n: (n.start, n.pitch))
    return notes


def split_at_audio_onsets(notes: list[Note], path: str | Path, min_piece: float = 0.08) -> list[Note]:
    """For a one-note-at-a-time part (bass, a lead line), any clear onset in the stem is a new note, even
    where the pitch tracker heard one long tone. Cut every note at the onsets that fall inside it."""
    y, sr = librosa.load(str(path), sr=22050, mono=True)
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=256)
    onsets = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=256, units="time",
                                        backtrack=False, delta=0.1)
    out: list[Note] = []
    for n in notes:
        start = n.start
        for t in onsets:
            if start + min_piece < t < n.end - min_piece:
                out.append(Note(start, float(t), n.pitch, n.velocity))
                start = float(t)
        out.append(Note(start, n.end, n.pitch, n.velocity))
    return out


def split_reattacks(notes: list[Note], onsets: np.ndarray, threshold: float = 0.6,
                    min_piece: float = 0.08) -> list[Note]:
    """Split a note where its own pitch is struck again.

    Basic Pitch joins repeated hits of one pitch into a single long note when the sound sustains between
    them (a bass playing eighth notes on one root, say). Its onset activations still peak at every hit, so
    each note is cut at the peaks of its own pitch's onset curve that lie inside it.
    """
    from basic_pitch.note_creation import MIDI_OFFSET, model_frames_to_time

    times = model_frames_to_time(onsets.shape[0])
    out: list[Note] = []
    for n in notes:
        col = n.pitch - MIDI_OFFSET
        if not 0 <= col < onsets.shape[1] or n.duration < 2 * min_piece:
            out.append(n)
            continue
        lo, hi = np.searchsorted(times, [n.start + min_piece, n.end - min_piece])
        curve = onsets[:, col]
        cuts = [float(times[i]) for i in range(max(lo, 1), min(hi, len(curve) - 1))
                if curve[i] >= threshold and curve[i] >= curve[i - 1] and curve[i] > curve[i + 1]]
        start = n.start
        for c in cuts:
            out.append(Note(start, c, n.pitch, n.velocity))
            start = c
        out.append(Note(start, n.end, n.pitch, n.velocity))
    return out


def _band_flux(S: np.ndarray, freqs: np.ndarray, lo: float, hi: float) -> np.ndarray:
    band = S[(freqs >= lo) & (freqs < hi)]
    flux = np.maximum(0.0, np.diff(np.log1p(band * 50.0), axis=1)).mean(axis=0)
    return np.concatenate([[0.0], flux])


def _peaks(env: np.ndarray, rel_threshold: float, min_gap: int) -> np.ndarray:
    if env.max() <= 0:
        return np.zeros(0, int)
    env = env / env.max()
    return librosa.util.peak_pick(env, pre_max=2, post_max=2, pre_avg=6, post_avg=6,
                                  delta=rel_threshold, wait=min_gap)


def transcribe_drums(path: str | Path, *, sr: int = 44100, sensitivity: float = 0.5) -> list[Note]:
    """Kick, snare and hi-hats from a drum stem. ``sensitivity`` 0..1: higher finds quieter hits."""
    y, _ = librosa.load(str(path), sr=sr, mono=True)
    hop = 256
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    times = librosa.frames_to_time(np.arange(S.shape[1]), sr=sr, hop_length=hop)
    thr = float(np.interp(sensitivity, [0, 1], [0.25, 0.04]))
    gap = max(1, int(0.05 * sr / hop))  # 50 ms between hits of one drum

    low = _band_flux(S, freqs, 30, 120)
    mid = _band_flux(S, freqs, 180, 1200)
    noise = _band_flux(S, freqs, 1500, 5000)
    high = _band_flux(S, freqs, 7000, 16000)

    def energy(frame: int, lo: float, hi: float, span: int = 6) -> float:
        sel = (freqs >= lo) & (freqs < hi)
        return float(S[sel, frame:frame + span].mean()) if frame < S.shape[1] else 0.0

    notes: list[Note] = []
    for f in _peaks(low, thr, gap):
        lowness = energy(f, 30, 120) / (energy(f, 120, 16000) + 1e-9)
        # Measured on rendered kicks vs snares: ~90 vs ~2. Snares carry some low end, kicks almost nothing else.
        if lowness > 6.0:
            notes.append(Note(times[f], times[f] + 0.1, KICK, _vel(low, f)))
    snare_env = mid + noise
    for f in _peaks(snare_env, thr, gap):
        body, crack = energy(f, 180, 1200), energy(f, 1500, 5000)
        sub = energy(f, 30, 120)
        air = energy(f, 7000, 16000)
        # Measured: snare air/crack ~0.6, hi-hat ~14. A hit dominated by air is a hat, not a snare.
        if crack > 0.3 * body and (body + crack) > 0.6 * sub and air < 2.0 * crack:
            notes.append(Note(times[f], times[f] + 0.1, SNARE, _vel(snare_env, f)))
    snare_frames = {int(round(n.start * sr / hop)) for n in notes if n.pitch == SNARE}
    for f in _peaks(high, thr, gap):
        if any(abs(f - s) <= 2 for s in snare_frames) and energy(f, 7000, 16000) < 1.2 * energy(f, 1500, 5000):
            continue  # the snare's own top end, or a hat under it: see _hats_under_snares
        # Open hats ring: compare energy 120 ms later with the attack.
        later = int(0.12 * sr / hop)
        ring = energy(f + later, 7000, 16000) / (energy(f, 7000, 16000) + 1e-9)
        pitch = OPEN_HAT if ring > 0.45 else CLOSED_HAT
        notes.append(Note(times[f], times[f] + 0.08, pitch, _vel(high, f, floor=40)))
    hats = [int(round(n.start * sr / hop)) for n in notes if n.pitch in (CLOSED_HAT, OPEN_HAT)]
    level = int(np.median([n.velocity for n in notes if n.pitch in (CLOSED_HAT, OPEN_HAT)] or [0]))
    for f in _hats_under_snares(S, freqs, sorted(snare_frames), hats, sr / hop):
        notes.append(Note(times[f], times[f] + 0.08, CLOSED_HAT, level))
    notes.sort(key=lambda n: (n.start, n.pitch))
    return notes


def _hats_under_snares(S: np.ndarray, freqs: np.ndarray, snares: list[int], hats: list[int],
                       fps: float) -> list[int]:
    """The snares that have a hi-hat struck with them. ``hats``: the frames of the hats heard on their own.

    A snare's noise is still ringing 50 ms on, when a closed hat has died away, so what is left then says
    how much of the top end is the snare's. Top end beyond that at the attack, about as strong as this
    song's hats, is a hat. Where a bright snare drowns any hat there may be, the snares are judged together, then the pattern decides: hats that
    keep an even pulse on both sides of the snare carry on through it."""
    alone = [h for h in hats if not any(abs(h - s) <= 2 for s in snares)]
    todo = [s for s in snares if not any(abs(h - s) <= 2 for h in hats)]
    if not todo or len(alone) < 4:
        return []
    top = (S[(freqs >= 7000) & (freqs < 16000)] ** 2).mean(axis=0)
    crack = (S[(freqs >= 1500) & (freqs < 5000)] ** 2).mean(axis=0)
    attack = int(0.035 * fps)
    later = int(0.07 * fps), int(0.115 * fps)
    whole = [s for s in snares if s + later[1] <= S.shape[1]]
    if not whole:
        return []
    own = float(np.median([top[s + later[0]:s + later[1]].mean() / (crack[s + later[0]:s + later[1]].mean() + 1e-12)
                           for s in whole]))
    hat = float(np.median([top[h:h + attack].mean() for h in alone]))

    def pulse(s: int) -> bool:
        before = min((s - h for h in alone if h < s), default=0)
        after = min((h - s for h in alone if h > s), default=0)
        if not before or not after or abs(before - after) > 0.03 * fps or before > 0.6 * fps:
            return False
        d = (before + after) / 2
        return all(any(abs(h - (s + k * d)) <= 0.03 * fps for h in hats) for k in (-2, 2))

    out, unsure = [], []
    for s in todo:
        mine = own * float(crack[s:s + attack].mean())
        extra = float(top[s:s + attack].mean()) - mine
        spread = 0.35 * mine  # how much a burst of noise varies from hit to hit
        if extra > max(0.5 * hat, spread):
            out.append(s)
        elif spread > 0.5 * hat:
            unsure.append((s, extra))
    if unsure:
        # One hit can't tell, but together they can: no top end to spare on average means no hats there.
        extras = np.array([x for _, x in unsure])
        if extras.mean() + extras.std() / np.sqrt(len(extras)) > 0.5 * hat:
            out += [s for s, _ in unsure if pulse(s)]
    return out


def _vel(env: np.ndarray, frame: int, floor: int = 50) -> int:
    peak = float(env[frame]) / (float(env.max()) + 1e-9)
    return int(np.clip(floor + (127 - floor) * peak ** 0.6, 1, 127))


def transcribe(path: str | Path, role: Role) -> list[Note]:
    if role.transcriber == "drums":
        return transcribe_drums(path)
    if role.transcriber in ("pitch", "lead"):
        # A lead line: stricter onsets give fewer split notes on a voice.
        if role.transcriber == "lead":
            return transcribe_pitched(path, role, onset_threshold=0.6, frame_threshold=0.35, min_note_ms=120)
        return transcribe_pitched(path, role)
    return []
