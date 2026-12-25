"""Tempo, beat grid, downbeat and key of a song.

AI-generated songs are almost always at one fixed tempo, so the grid is a straight line fitted through the
tracked beats (outliers dropped). This gives a steadier grid than raw beat tracking. A band that speeds up
and slows down leaves that line behind; when the beats clearly do, the grid follows them bar by bar instead
(``tempo_map``). Pass ``bpm`` when the tracker has picked double or half time, and ``steady``
to keep one tempo whatever the beats do.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import librosa
import numpy as np
from scipy.ndimage import maximum_filter1d, median_filter

SR = 22050
NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
# Krumhansl-Kessler key profiles.
_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


@dataclass
class Analysis:
    bpm: float
    first_downbeat: float  # seconds: where bar 1 beat 1 falls in the original audio
    beats_per_bar: int
    key: str  # e.g. "A minor"
    key_confidence: float  # correlation of the best key profile, -1..1
    duration: float  # seconds
    # A song whose tempo moves: [beat, seconds] at each bar line, beats counted from the first downbeat.
    # Empty at one fixed tempo; ``bpm`` is then the tempo, and otherwise the song's average.
    tempo_map: list[list[float]] = field(default_factory=list)

    @property
    def seconds_per_beat(self) -> float:
        return 60.0 / self.bpm

    def beat_at(self, seconds: float) -> float:
        """Beats from the first downbeat to a moment of the original audio (negative before it)."""
        if not self.tempo_map:
            return (seconds - self.first_downbeat) / self.seconds_per_beat
        beats, times = zip(*self.tempo_map)
        i = min(max(int(np.searchsorted(times, seconds, side="right")) - 1, 0), len(times) - 2)
        return beats[i] + (seconds - times[i]) * (beats[i + 1] - beats[i]) / (times[i + 1] - times[i])

    def tempos(self) -> list[tuple[float, float]]:
        """(beat, BPM) where each tempo starts, beats counted from the first downbeat."""
        if not self.tempo_map:
            return [(0.0, self.bpm)]
        return [(b0, 60.0 * (b1 - b0) / (t1 - t0))
                for (b0, t0), (b1, t1) in zip(self.tempo_map, self.tempo_map[1:])]

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Analysis":
        return cls(**json.loads(Path(path).read_text(encoding="utf-8")))


def load_mono(path: str | Path, sr: int = SR) -> np.ndarray:
    y, _ = librosa.load(str(path), sr=sr, mono=True)
    return y


def fit_grid(beat_times: np.ndarray, period_hint: float | None = None) -> tuple[float, float]:
    """Least-squares line through beat times: returns (seconds per beat, time of beat index 0)."""
    if len(beat_times) < 4:
        raise ValueError("found too few beats to work out the tempo: give it with --bpm")
    period = period_hint or float(np.median(np.diff(beat_times)))
    # Count beat to beat: over a whole song a slightly wrong ``period`` would lose count of far-off beats.
    idx = np.concatenate([[0.0], np.cumsum(np.maximum(1, np.round(np.diff(beat_times) / period)))])
    keep = np.ones(len(beat_times), bool)
    for _ in range(3):
        a, b = np.polyfit(idx[keep], beat_times[keep], 1)
        resid = np.abs(beat_times - (a * idx + b))
        new_keep = resid < 0.15 * a
        if new_keep.sum() < 4 or (new_keep == keep).all():
            break
        keep = new_keep
        idx = np.round((beat_times - b) / a)
    return float(a), float(b)


DRIFT_BEATS = 0.12  # how far the beats must leave a straight grid before the grid follows them


def moving_beats(y: np.ndarray, sr: int, bpm: float) -> np.ndarray | None:
    """Beat times of a song whose tempo moves, smoothed over a couple of bars, or None when one fixed
    tempo fits (near ``bpm``): most songs, and any the tracker can't follow better than a straight line."""
    hop = 512
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    if len(env) < 8 * 60 / bpm * sr / hop:
        return None
    local = librosa.feature.tempo(onset_envelope=env, sr=sr, hop_length=hop, aggregate=None,
                                  start_bpm=bpm, std_bpm=0.25, ac_size=6.0)
    # A frame heard at double, half or two-thirds time says nothing about drift.
    local = np.where((local > bpm * 0.75) & (local < bpm / 0.75), local, bpm)
    local = median_filter(local, size=int(4 * sr / hop), mode="nearest")
    _, frames = librosa.beat.beat_track(onset_envelope=env, sr=sr, hop_length=hop, bpm=local, units="frames",
                                        tightness=200)
    times = librosa.frames_to_time(frames, sr=sr, hop_length=hop)
    if len(times) < 16:
        return None
    # Number the beats (the tracker may miss some), then smooth each over its neighbours.
    period = 60.0 / np.interp(times[:-1], librosa.times_like(local, sr=sr, hop_length=hop), local)
    idx = np.concatenate([[0], np.cumsum(np.maximum(1, np.round(np.diff(times) / period)))])
    every = np.arange(idx[-1] + 1)
    smooth = np.empty(len(every))
    for i, b in enumerate(every):
        w = np.exp(-0.5 * ((idx - b) / 3.0) ** 2)
        near = w > 0.01
        for _ in range(2):  # the second pass leaves out beats caught on an off-beat
            line = np.polyfit(idx[near] - b, times[near], 1, w=np.sqrt(w[near]))
            off = np.abs(times - np.polyval(line, idx - b))
            again = (w > 0.01) & (off < 0.2 * line[0])
            if again.sum() < 3:
                break
            near = again
        smooth[i] = line[1]
    if (np.diff(smooth) <= 0).any():
        return None
    slope, start = np.polyfit(every, smooth, 1)
    straight = slope * every + start
    if np.abs(smooth - straight).max() < DRIFT_BEATS * slope:
        return None
    # The moving grid has to land on the drums better than the straight one does.
    at = librosa.times_like(env, sr=sr, hop_length=hop)
    peaks = maximum_filter1d(env, 3)

    def fit(beats: np.ndarray) -> float:
        return float(np.interp(beats, at, peaks).mean())

    best_straight = max(fit(straight + slope * p) for p in np.linspace(-0.5, 0.5, 21))
    return smooth if fit(smooth) > 1.15 * best_straight else None


def _band_onset_env(y: np.ndarray, sr: int, fmax: float) -> tuple[np.ndarray, np.ndarray]:
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=512))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    band = S[freqs <= fmax]
    flux = np.maximum(0.0, np.diff(np.log1p(band), axis=1)).sum(axis=0)
    flux = np.concatenate([[0.0], flux])
    times = librosa.frames_to_time(np.arange(len(flux)), sr=sr, hop_length=512)
    return flux, times


def find_downbeat(y_rhythm: np.ndarray, sr: int, period: float, t0: float, beats_per_bar: int,
                  y_harmony: np.ndarray | None = None, beats: np.ndarray | None = None) -> float:
    """Choose which beat of the bar is "1". Kicks land on the downbeat and chords tend to change there,
    so each candidate phase is scored on low-band onsets plus, if given, chroma change. ``beats``: the beat
    times of a song whose tempo moves, in place of the even grid of ``period`` and ``t0``."""
    env, times = _band_onset_env(y_rhythm, sr, fmax=150.0)
    duration = len(y_rhythm) / sr
    if beats is None:
        beats = np.arange(t0 - period * beats_per_bar, duration, period)
    beats = beats[beats >= 0]

    def at(curve: np.ndarray, curve_times: np.ndarray, ts: np.ndarray) -> np.ndarray:
        return np.interp(ts, curve_times, curve) if len(ts) else np.zeros(0)

    kick = at(env, times, beats)
    kick = kick / (kick.max() + 1e-9)
    change = np.zeros_like(kick)
    if y_harmony is not None:
        chroma = librosa.feature.chroma_cqt(y=y_harmony, sr=sr, hop_length=512)
        ctimes = librosa.frames_to_time(np.arange(chroma.shape[1]), sr=sr, hop_length=512)
        win = max(1, int(period * sr / 512))
        # Chroma just after each beat minus just before it.
        for i, t in enumerate(beats):
            f = int(np.searchsorted(ctimes, t))
            pre, post = chroma[:, max(0, f - win):f], chroma[:, f:f + win]
            if pre.size and post.size:
                change[i] = np.linalg.norm(post.mean(1) - pre.mean(1))
        change = change / (change.max() + 1e-9)
    score = kick + 0.7 * change
    phase_scores = [score[p::beats_per_bar].mean() if len(score[p::beats_per_bar]) else 0.0
                    for p in range(beats_per_bar)]
    best = int(np.argmax(phase_scores))
    return float(beats[best]) if len(beats) > best else float(t0)


def detect_key(y: np.ndarray, sr: int) -> tuple[str, float]:
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr).sum(axis=1)
    if chroma.sum() <= 0:
        return "C major", 0.0
    best = ("C major", -2.0)
    for tonic in range(12):
        rolled = np.roll(chroma, -tonic)
        for mode, prof in (("major", _MAJOR), ("minor", _MINOR)):
            r = float(np.corrcoef(rolled, prof)[0, 1])
            if r > best[1]:
                best = (f"{NOTE_NAMES[tonic]} {mode}", r)
    return best


def analyze(mix: str | Path, *, drums: str | Path | None = None, harmony: list[str | Path] | None = None,
            bpm: float | None = None, beats_per_bar: int = 4, steady: bool = False) -> Analysis:
    """Analyse a song. ``drums`` (a drum stem) steadies the beat grid; ``harmony`` (melodic stems)
    sharpens the key and downbeat estimates; both default to the mix."""
    y_mix = load_mono(mix)
    y_rhythm = load_mono(drums) if drums else y_mix
    if harmony:
        parts = [load_mono(p) for p in harmony]
        n = max(len(p) for p in parts)
        y_harm = np.sum([np.pad(p, (0, n - len(p))) for p in parts], axis=0)
    else:
        y_harm = y_mix
    duration = len(y_mix) / SR

    _, beat_frames = librosa.beat.beat_track(y=y_rhythm, sr=SR, units="frames", start_bpm=bpm or 120.0)
    beat_times = librosa.frames_to_time(beat_frames, sr=SR)
    if bpm:
        period = 60.0 / bpm
        # Keep the given tempo; take the phase from the tracked beats (median offset modulo the period).
        offsets = np.mod(beat_times, period) if len(beat_times) else np.array([0.0])
        ang = np.angle(np.mean(np.exp(2j * np.pi * offsets / period)))
        t0 = float((ang % (2 * np.pi)) / (2 * np.pi) * period)
    else:
        period, t0 = fit_grid(beat_times)
        bpm = 60.0 / period
    moving = None if steady else moving_beats(y_rhythm, SR, bpm)
    t0 = t0 % period
    downbeat = find_downbeat(y_rhythm, SR, period, t0, beats_per_bar, y_harm, moving)
    tempo_map = []
    if moving is not None:
        moving = moving[np.searchsorted(moving, downbeat - 1e-6):]
        bars = list(range(0, len(moving) - 1, beats_per_bar))
        tempo_map = [[float(i), round(float(moving[i]), 4)] for i in dict.fromkeys([*bars, len(moving) - 1])]
        period = (tempo_map[-1][1] - tempo_map[0][1]) / tempo_map[-1][0]
        bpm = 60.0 / period
    else:
        downbeat = downbeat % (period * beats_per_bar)
    key, conf = detect_key(y_harm, SR)
    return Analysis(bpm=round(float(bpm), 3), first_downbeat=round(downbeat, 4),
                    beats_per_bar=beats_per_bar, key=key, key_confidence=round(conf, 3),
                    duration=round(duration, 3), tempo_map=tempo_map)
