"""Slow end-to-end test: the synthetic benchmark must keep its scores.

Runs only with SoundCraft and Basic Pitch available:
    SOUNDCRAFT_CLI=/path/to/soundcraft-cli pytest tests/test_benchmark.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CLI = os.environ.get("SOUNDCRAFT_CLI")
pytest.importorskip("basic_pitch")
pytestmark = pytest.mark.skipif(not CLI, reason="set SOUNDCRAFT_CLI to run the benchmark")

# Floors a little under the scores at release (see README), so noise doesn't fail the run.
MIN_F1 = {"Drums": 0.85, "Bass": 0.65, "Keys": 0.9, "Synth": 0.9, "Vocal": 0.9}


def test_synthetic_benchmark(tmp_path):
    bench = Path(__file__).resolve().parents[1] / "bench" / "synthetic.py"
    proc = subprocess.run([sys.executable, str(bench), "--soundcraft", CLI, "--work", str(tmp_path), "--json"],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr[-3000:]
    res = json.loads(proc.stdout[proc.stdout.index("{"):])
    assert res["tempo"]["detected"] == pytest.approx(104.0, abs=0.1)
    assert res["first_downbeat"]["detected"] == pytest.approx(0.73, abs=0.04)
    for part, floor in MIN_F1.items():
        assert res["parts"][part]["clean"]["f1"] >= floor, (part, res["parts"][part])
    assert (tmp_path / "project" / "song.scraft").exists()
    assert (tmp_path / "project" / "renders" / "preview.wav").exists()


# Full pipeline from one mixed file, Demucs included. Needs Demucs and its model download (~80 MB):
#     SONG2DAW_FROM_MIX=1 SOUNDCRAFT_CLI=... pytest tests/test_benchmark.py
@pytest.mark.skipif(not os.environ.get("SONG2DAW_FROM_MIX"), reason="set SONG2DAW_FROM_MIX=1 (needs Demucs)")
def test_synthetic_benchmark_from_mix(tmp_path):
    pytest.importorskip("demucs")
    bench = Path(__file__).resolve().parents[1] / "bench" / "synthetic.py"
    proc = subprocess.run([sys.executable, str(bench), "--soundcraft", CLI, "--work", str(tmp_path), "--from-mix",
                           "--json"], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr[-3000:]
    res = json.loads(proc.stdout[proc.stdout.index("{"):])
    assert res["tempo"]["detected"] == pytest.approx(104.0, abs=0.1)
    assert res["parts"]["Drums"]["clean"]["f1"] >= 0.85
    assert res["parts"]["Bass"]["clean"]["f1"] >= 0.6
    assert res["song_pitched"]["f1"] >= 0.62  # all pitched parts pooled (~0.72 at release; Demucs varies a little)
    assert "vocals" in res["skipped_stems"]  # the benchmark song has no voice
