"""Split a mix into stems with Demucs (``htdemucs_6s``: drums, bass, vocals, guitar, piano, other).

Skip this step when you already have stems, for example from your generator's stem export: pass
``--stems DIR`` to ``song2daw run`` instead.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

DEFAULT_MODEL = "htdemucs_6s"


def separate(mix: str | Path, out_dir: str | Path, *, model: str = DEFAULT_MODEL, device: str | None = None,
             shifts: int = 1) -> Path:
    """Run Demucs on ``mix``; returns the folder holding ``drums.wav``, ``bass.wav``, ...

    Needs the optional extra (``pip install 'song2daw[separate]'``). The first run downloads the model
    weights (about 80 MB per model) from Meta's servers.
    """
    mix, out_dir = Path(mix), Path(out_dir)
    try:
        import demucs  # noqa: F401
    except ImportError as e:  # pragma: no cover - optional extra
        raise RuntimeError("stem separation needs Demucs: pip install 'song2daw[separate]'") from e
    cmd = [sys.executable, "-m", "demucs", "-n", model, "-o", str(out_dir), "--shifts", str(shifts), str(mix)]
    if device:
        cmd[3:3] = ["-d", device]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"demucs failed ({proc.returncode}):\n{proc.stderr[-3000:]}")
    stems = out_dir / model / mix.stem
    if not stems.is_dir():
        raise RuntimeError(f"demucs finished but {stems} is missing")
    return stems
