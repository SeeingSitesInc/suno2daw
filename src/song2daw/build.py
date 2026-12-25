"""Write a SoundCraft command script that builds the session, and run it with ``soundcraft-cli``.

The script (``session.steps``, one ``command-id JSON`` per line) is the record of how the session was
built: it can be read, edited and rerun with ``soundcraft-cli script session.steps --save song.scraft``.

Timeline: one bar of lead-in, then bar 2 beat 1 = the song's first downbeat. The original audio (the
mix and every stem) is placed so it lines up with the MIDI. It sits on muted reference tracks, apart
from the vocal stem, which stays audible because it is usually the part people keep.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .analyze import Analysis
from .roles import Role

REVERB_BUS = "Verb Bus"
LEAD_IN_BARS = 1


def lead_in_beats(a: Analysis) -> float:
    return float(LEAD_IN_BARS * a.beats_per_bar)


def audio_offset_seconds(a: Analysis) -> float:
    """Where the original audio starts so its first downbeat lands on bar 2."""
    return lead_in_beats(a) * 60.0 / a.tempos()[0][1] - a.first_downbeat


def session_tempos(a: Analysis) -> list[tuple[float, float]]:
    """(beat, BPM) on the session's timeline; the lead-in runs at the song's first tempo."""
    first, *rest = a.tempos()
    return [(0.0, first[1]), *((beat + lead_in_beats(a), bpm) for beat, bpm in rest)]


@dataclass
class Part:
    key: str  # role key, e.g. "bass" or "vocals:2"
    role: Role
    midi: Path | None  # cleaned MIDI, if transcribed
    stem: Path | None  # the separated audio stem
    track_name: str = ""
    notes: int = 0
    sfz: Path | None = None  # a sampled instrument (flat SFZ) to play the MIDI, instead of the synth
    instrument_name: str = ""  # what plays it, for the report and the brief
    volume_db: float | None = None  # set by level matching; None: the role's default

    def __post_init__(self) -> None:
        if not self.track_name:
            suffix = self.key.split(":")[1] if ":" in self.key else ""
            self.track_name = f"{self.role.name} {suffix}".strip()


@dataclass
class SessionPlan:
    analysis: Analysis
    parts: list[Part]
    mix: Path | None = None
    keep_vocal_audio: bool = True
    steps: list[tuple[str, dict]] = field(default_factory=list)

    def build_steps(self) -> list[tuple[str, dict]]:
        a = self.analysis
        s: list[tuple[str, dict]] = []
        add = lambda cmd, **p: s.append((cmd, p))  # noqa: E731
        tempos = session_tempos(a)
        add("event.tempo", bpm=round(tempos[0][1], 3))
        add("event.meter", numerator=a.beats_per_bar, denominator=4)
        for beat, bpm in tempos[1:]:
            bar, step = divmod(int(beat), a.beats_per_bar)
            add("event.tempo", bpm=round(bpm, 3), at=f"bars_beats:{bar + 1}|{step + 1}|000")
        add("event.add_key_change", key=a.key)
        add("markers.add", name="Song start", at=f"bars_beats:{LEAD_IN_BARS + 1}|1|000")

        if any(p.role.reverb_send_db is not None and p.midi for p in self.parts):
            add("mix.new_bus", name=REVERB_BUS)
            add("track.new", kind="aux", format="stereo", name="Verb")
            add("track.input", tracks=["Verb"], input=REVERB_BUS)
            add("mix.insert", track="Verb", plugin="plate_reverb")

        for p in self.parts:
            if not p.midi:
                continue
            r, name = p.role, p.track_name
            add("file.import_midi", path=str(p.midi.resolve()))
            if p.sfz is not None:
                add("mix.sampler_load_sfz", track=name, path=str(p.sfz.resolve()))
            else:
                add("mix.instrument", track=name, plugin=r.instrument, params=r.instrument_params)
            for plugin, params in r.inserts:
                add("mix.insert", track=name, plugin=plugin, params=params)
            if r.reverb_send_db is not None:
                add("mix.send", track=name, bus=REVERB_BUS, level_db=r.reverb_send_db)
            add("mix.volume", tracks=[name], db=r.volume_db if p.volume_db is None else p.volume_db)
            add("track.color", tracks=[name], color=r.color)

        offset = {"seconds": round(audio_offset_seconds(a), 6)}
        audio_tracks: list[tuple[Path, str, bool]] = []
        for p in self.parts:
            if p.stem is None:
                continue
            is_vocal = p.key.startswith("vocals")
            if is_vocal and self.keep_vocal_audio:
                audio_tracks.append((p.stem, "Vocals" + p.track_name[len("Vocal Melody"):], False))
            else:
                audio_tracks.append((p.stem, f"Ref {p.track_name}", True))
        if self.mix is not None:
            audio_tracks.append((self.mix, "Ref Original Mix", True))
        for path, name, muted in audio_tracks:
            # Onto a track made for it: importing on its own names the track after the file, and a stem
            # called "Bass.wav" would then share its name with the MIDI track "Bass".
            add("track.new", kind="audio", format="stereo", name=name)
            add("file.import_audio", path=str(path.resolve()), track=name, at=offset)
            if muted:
                add("mix.mute", tracks=[name], value=True)
        self.steps = s
        return s

    def write_script(self, path: str | Path) -> Path:
        path = Path(path)
        lines = [f"{cmd} {json.dumps(params, separators=(',', ':'))}" for cmd, params in self.build_steps()]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path


def match_levels(cli: str, session: Path, parts: list[Part], log=print) -> dict[str, float]:
    """Set each MIDI track's volume so it is as loud as the stem it was transcribed from.

    Each track is bounced alone (the session file is not changed) and compared with its stem's
    integrated loudness; the role's ``match_offset_db`` keeps a part under its stem (the vocal melody
    doubles the vocal, which stays audible). Returns the change per track, in dB.
    """
    import os
    import tempfile

    from .ears import analyse

    env = {**os.environ, "SOUNDCRAFT_NO_PREFS": "1"}
    changes: dict[str, float] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for p in parts:
            if not p.midi or p.stem is None:
                continue
            out = Path(tmp) / "solo.wav"
            proc = subprocess.run([cli, "run", "--in", str(session), "--cmd",
                                   "mix.solo=" + json.dumps({"tracks": [p.track_name], "value": True}),
                                   "--bounce", str(out)], capture_output=True, text=True, env=env)
            track = next((json.loads(ln)["lufs"] for ln in proc.stdout.splitlines()
                          if ln.startswith("{") and '"lufs"' in ln), None)
            if proc.returncode != 0 or track is None or track < -70:
                log(f"  {p.track_name}: could not measure its level; volume left as it is")
                continue
            stem = analyse(p.stem).lufs
            if stem < -70:
                continue
            delta = max(-24.0, min(18.0, stem + p.role.match_offset_db - track))
            base = p.role.volume_db if p.volume_db is None else p.volume_db
            p.volume_db = round(max(-40.0, min(12.0, base + delta)) * 2) / 2
            changes[p.track_name] = round(p.volume_db - base, 1)
    if changes:
        log("  levels matched to the stems: " + ", ".join(f"{k} {v:+.1f} dB" for k, v in changes.items()))
    return changes


def find_soundcraft_cli(explicit: str | None = None) -> str | None:
    from .session import find_cli
    try:
        return find_cli(explicit)
    except RuntimeError:
        return None


def run_script(cli: str, script: Path, save: Path, bounce: Path | None = None,
               stems_dir: Path | None = None) -> dict:
    """Run the steps with ``soundcraft-cli script``; returns the bounce report (peak, LUFS) if any."""
    cmd = [cli, "script", str(script), "--save", str(save)]
    if bounce is not None:
        bounce.parent.mkdir(parents=True, exist_ok=True)
        cmd += ["--bounce", str(bounce)]
    env = {**__import__("os").environ, "SOUNDCRAFT_NO_PREFS": "1"}
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"soundcraft-cli failed ({proc.returncode}):\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
    report: dict = {}
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.startswith("{") and '"lufs"' in line:
            report = json.loads(line)
    if stems_dir is not None:
        stems_dir.mkdir(parents=True, exist_ok=True)
        cmd2 = [cli, "run", "--in", str(save), "--cmd",
                "file.bounce_stems=" + json.dumps({"dir": str(stems_dir.resolve())})]
        proc2 = subprocess.run(cmd2, capture_output=True, text=True, env=env)
        if proc2.returncode != 0:
            raise RuntimeError(f"stem bounce failed:\n{proc2.stdout[-2000:]}\n{proc2.stderr[-2000:]}")
    return report
