"""Objective "ears" for an agent that cannot listen: loudness, tonal balance and stereo width of a render,
optionally compared with a reference (the original song).

Loudness follows ITU-R BS.1770-4 (K-weighting, 400 ms blocks, absolute and relative gates), so its
integrated LUFS should agree with SoundCraft's bounce report to within a few tenths of a dB.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import lfilter

BANDS = [("sub", 20, 60), ("bass", 60, 250), ("low_mid", 250, 800), ("mid", 800, 2500),
         ("presence", 2500, 6000), ("air", 6000, 16000)]


@dataclass
class Report:
    path: str
    seconds: float
    lufs: float
    peak_dbfs: float
    crest_db: float  # peak minus RMS: low = squashed, high = very dynamic
    stereo_width: float  # 0 = mono, ~1 = wide/decorrelated
    bands_db: dict  # energy per band relative to the total, dB

    def as_dict(self) -> dict:
        return asdict(self)


def _k_weight(x: np.ndarray, sr: int) -> np.ndarray:
    # BS.1770 pre-filter (high shelf) and RLB high-pass, bilinear-transformed for any rate.
    import math
    f0, G, Q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    K = math.tan(math.pi * f0 / sr)
    Vh = 10 ** (G / 20)
    Vb = Vh ** 0.4996667741545416
    a0 = 1 + K / Q + K * K
    b1 = [(Vh + Vb * K / Q + K * K) / a0, 2 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0]
    a1 = [1, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0]
    f0, Q = 38.13547087602444, 0.5003270373238773
    K = math.tan(math.pi * f0 / sr)
    a2 = [1, 2 * (K * K - 1) / (1 + K / Q + K * K), (1 - K / Q + K * K) / (1 + K / Q + K * K)]
    b2 = [1, -2, 1]
    return lfilter(b2, a2, lfilter(b1, a1, x, axis=0), axis=0)


def integrated_lufs(x: np.ndarray, sr: int) -> float:
    if x.ndim == 1:
        x = x[:, None]
    y = _k_weight(x, sr)
    block, step = int(0.4 * sr), int(0.1 * sr)
    if len(y) < block:
        return float("-inf")
    ms = np.array([np.mean(y[i:i + block] ** 2, axis=0).sum() for i in range(0, len(y) - block + 1, step)])
    loud = -0.691 + 10 * np.log10(ms + 1e-12)
    gated = ms[loud > -70]
    if not len(gated):
        return float("-inf")
    rel = -0.691 + 10 * np.log10(gated.mean()) - 10
    gated = gated[-0.691 + 10 * np.log10(gated + 1e-12) > rel]
    return float(-0.691 + 10 * np.log10(gated.mean())) if len(gated) else float("-inf")


def analyse(path: str | Path) -> Report:
    x, sr = sf.read(str(path), always_2d=True)
    x = x.astype(np.float64)
    mono = x.mean(axis=1)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    rms = float(np.sqrt(np.mean(mono ** 2))) if mono.size else 0.0
    width = 0.0
    if x.shape[1] >= 2:
        mid, side = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
        width = float(np.sqrt(np.mean(side ** 2)) / (np.sqrt(np.mean(mid ** 2)) + 1e-12))
    n = 1 << 15
    hop = n // 2
    spec = np.zeros(n // 2 + 1)
    win = np.hanning(n)
    for i in range(0, max(1, len(mono) - n), hop):
        seg = mono[i:i + n]
        if len(seg) < n:
            seg = np.pad(seg, (0, n - len(seg)))
        spec += np.abs(np.fft.rfft(seg * win)) ** 2
    freqs = np.fft.rfftfreq(n, 1 / sr)
    total = spec[(freqs >= 20) & (freqs < 16000)].sum() + 1e-20
    bands = {name: round(float(10 * np.log10(spec[(freqs >= lo) & (freqs < hi)].sum() / total + 1e-12)), 2)
             for name, lo, hi in BANDS}
    db = lambda v: float(20 * np.log10(v + 1e-12))  # noqa: E731
    return Report(str(path), round(len(x) / sr, 3), round(integrated_lufs(x, sr), 2), round(db(peak), 2),
                  round(db(peak) - db(rms), 2), round(width, 3), bands)


def compare(render: str | Path, reference: str | Path) -> dict:
    """Render vs reference, with plain-language notes an agent can act on."""
    a, b = analyse(render), analyse(reference)
    # Compare tonal shape with loudness removed (band values are already relative to each file's total).
    band_diff = {k: round(a.bands_db[k] - b.bands_db[k], 2) for k in a.bands_db}
    notes = []
    d_lufs = a.lufs - b.lufs
    if abs(d_lufs) > 1.0:
        notes.append(f"{'louder' if d_lufs > 0 else 'quieter'} than the reference by {abs(d_lufs):.1f} LU"
                     + ("; add gain or a maximizer on the master" if d_lufs < 0 else ""))
    for k, v in band_diff.items():
        if abs(v) >= 3.0:
            notes.append(f"{k} band {'+' if v > 0 else ''}{v:.1f} dB vs reference "
                         f"({'too much' if v > 0 else 'too little'})")
    if a.crest_db + 3 < b.crest_db:
        notes.append("more compressed than the reference")
    elif a.crest_db > b.crest_db + 3:
        notes.append("more dynamic (less compressed) than the reference")
    if b.stereo_width - a.stereo_width > 0.15:
        notes.append("narrower than the reference: pan parts apart or add stereo reverb/chorus")
    return {"render": a.as_dict(), "reference": b.as_dict(), "lufs_diff": round(d_lufs, 2),
            "band_diff_db": band_diff, "notes": notes or ["close to the reference on every measure"]}
