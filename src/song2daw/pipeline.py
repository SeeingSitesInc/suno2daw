"""The whole run: song -> stems -> analysis -> MIDI -> SoundCraft session -> Claude Code project folder."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from string import Template

import numpy as np
import soundfile as sf

from . import analyze as an
from .bleed import PitchEnergy, drop_weak, remove_bleed, stem_level_db
from .build import (Part, SessionPlan, audio_offset_seconds, find_soundcraft_cli, lead_in_beats, match_levels,
                    run_script)
from .clean import clean_part, retime
from .notes import DRUM_CHANNEL, write_midi
from .roles import ROLES, find_stems, role_of
from .transcribe import transcribe


@dataclass
class Options:
    out: Path
    mix: Path | None = None
    stems: Path | None = None
    bpm: float | None = None
    snap_to_key: bool = False
    quantize_strength: float = 1.0
    parts: set[str] | None = None  # only these roles (e.g. {"drums", "bass"})
    keep_vocal_audio: bool = True
    soundcraft_cli: str | None = None
    render: bool = True
    demucs_model: str = "htdemucs_6s"
    stem_gate_db: float = -30.0  # skip stems this far below the mix
    remove_bleed: bool = True
    match_levels: bool = True  # set each part's volume from its stem's loudness (needs the CLI)
    # Sampled instruments: "auto" (when the CLI can load them), "library" (always) or "synth" (never).
    instruments: str = "auto"
    instrument_for: dict[str, str] = field(default_factory=dict)  # part -> catalog id ("bass": "swagbass")
    log: callable = print
    extra: dict = field(default_factory=dict)


def _sum_stems(stems: dict[str, Path], dest: Path) -> Path:
    data, sr = [], None
    for p in stems.values():
        x, r = sf.read(str(p), always_2d=True)
        if sr is None:
            sr = r
        if r != sr:
            raise ValueError(f"stems have different sample rates ({p})")
        data.append(x[:, :2] if x.shape[1] >= 2 else np.repeat(x, 2, axis=1))
    n = max(len(x) for x in data)
    mix = np.sum([np.pad(x, ((0, n - len(x)), (0, 0))) for x in data], axis=0)
    peak = np.max(np.abs(mix)) or 1.0
    sf.write(str(dest), mix / max(1.0, peak), sr)
    return dest


def _decode_with_ffmpeg(src: Path, sr: int):
    """Decode with ffmpeg (the bundled imageio-ffmpeg binary, else one on PATH). None if there's none
    or it fails. Covers M4A/AAC/Opus on Linux and Windows, where librosa has no decoder for them."""
    import shutil
    import subprocess
    import tempfile
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - not installed, or no binary for this platform
        exe = shutil.which("ffmpeg")
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "decoded.wav"
        proc = subprocess.run([exe, "-nostdin", "-v", "error", "-i", str(src), "-vn", "-ac", "2", "-ar", str(sr),
                               "-c:a", "pcm_f32le", str(wav)], capture_output=True)
        if proc.returncode != 0 or not wav.is_file():
            return None
        y, _ = sf.read(str(wav), always_2d=True)
    return y.T


def prepare_input(src: Path, dest: Path, sr: int = 44100) -> Path:
    """Decode any audio file librosa can read (WAV, AIFF, FLAC, MP3, OGG, and M4A/AAC/Opus through
    ffmpeg or Core Audio) into a 44.1 kHz stereo WAV. Every later step, and SoundCraft, reads that one file."""
    import librosa
    if not src.is_file():
        raise FileNotFoundError(f"no such audio file: {src}")
    import warnings
    try:
        with warnings.catch_warnings():  # librosa warns when it falls back to audioread for M4A/AAC
            warnings.simplefilter("ignore")
            y, _ = librosa.load(str(src), sr=sr, mono=False)
    except Exception as e:  # noqa: BLE001 - decoder errors come in many types
        y = _decode_with_ffmpeg(src, sr)
        if y is None:
            raise ValueError(f"can't decode {src.name}: {e}. Convert it to WAV first, or install ffmpeg "
                             f"(pip install imageio-ffmpeg, or brew/apt install ffmpeg) for formats like "
                             f"M4A/AAC/Opus") from e
    if y.ndim == 1:
        y = np.stack([y, y])
    y = y[:2]
    if y.shape[-1] < sr:
        raise ValueError(f"{src.name} is shorter than one second")
    peak = float(np.max(np.abs(y))) or 1.0
    sf.write(str(dest), (y / max(1.0, peak)).T, sr, subtype="PCM_24")
    return dest


def check_parts(parts: set[str] | None) -> None:
    """Refuse unknown part names before anything slow (like separation) starts."""
    unknown = sorted(set(parts or ()) - set(ROLES))
    if unknown:
        raise ValueError(f"unknown part{'s' if len(unknown) > 1 else ''} in --parts: {', '.join(unknown)}. "
                         f"Choose from: {','.join(ROLES)}")


def run(opt: Options) -> dict:
    check_parts(opt.parts)
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    log = opt.log

    # 1. Stems.
    if opt.stems:
        stem_dir = opt.stems.resolve()
        log(f"using stems in {stem_dir}")
    else:
        if not opt.mix:
            raise ValueError("give a song file, or --stems with a folder of stems")
        from .separate import separate
        song = prepare_input(Path(opt.mix), out / "song.wav")
        opt.mix = song
        log(f"separating {song.name} with Demucs ({opt.demucs_model}); this takes a few minutes on CPU")
        stem_dir = separate(song, out / "separated", model=opt.demucs_model)
    stems = find_stems(stem_dir)
    if opt.parts:
        stems = {k: v for k, v in stems.items() if k.split(":")[0] in opt.parts}
    if not stems:
        raise ValueError(f"no stems recognised in {stem_dir} (names should say drums, bass, vocals, ...)")
    log("stems: " + ", ".join(f"{k}={v.name}" for k, v in stems.items()))
    if opt.mix and opt.stems:
        opt.mix = prepare_input(Path(opt.mix), out / "song.wav")
    mix = opt.mix.resolve() if opt.mix else _sum_stems(stems, out / "song.wav")

    # 2. Analysis.
    drums = next((p for k, p in stems.items() if k.startswith("drums")), None)
    harmony = [p for k, p in stems.items() if k.split(":")[0] in ("bass", "piano", "guitar", "other")]
    a = an.analyze(mix, drums=drums, harmony=harmony or None, bpm=opt.bpm)
    a.save(out / "analysis.json")
    log(f"tempo {a.bpm:.2f} BPM, key {a.key} (confidence {a.key_confidence:.2f}), "
        f"first downbeat at {a.first_downbeat:.3f}s")

    # 3. Skip stems that hold only residue (the vocal stem of an instrumental, say).
    levels = {k: stem_level_db(p, mix) for k, p in stems.items()}
    gated = {k for k, db in levels.items() if db < opt.stem_gate_db}
    for k in sorted(gated):
        log(f"  skipping {k}: {levels[k]:.1f} dB below the mix (gate {opt.stem_gate_db:.0f} dB)")
    stems = {k: p for k, p in stems.items() if k not in gated}

    # 4. Transcribe every part, then remove bleed between stems, then clean each part.
    lead = lead_in_beats(a)
    parts = [Part(key, role_of(key), None, stem) for key, stem in stems.items()]
    raw: dict[str, list] = {}
    for part in parts:
        if part.role.transcriber != "none":
            raw[part.key] = transcribe(part.stem, part.role)
    pitched = {k: v for k, v in raw.items() if role_of(k).transcriber != "drums"}
    if opt.remove_bleed and pitched:
        energies = {k: PitchEnergy(stems[k]) for k in pitched}
        if len(pitched) > 1:
            pitched, dropped = remove_bleed(pitched, energies)
            if any(dropped.values()):
                log("  bleed removed: " + ", ".join(f"{k} -{n}" for k, n in dropped.items() if n))
        for k in pitched:
            pitched[k], n_weak = drop_weak(pitched[k], energies[k])
            if n_weak:
                log(f"  {k}: dropped {n_weak} notes with no energy at their pitch")
        raw.update(pitched)
    for part in parts:
        if part.key not in raw:
            continue
        role, notes = part.role, raw[part.key]
        ch = DRUM_CHANNEL if role.transcriber == "drums" else 0
        write_midi(out / "midi" / "raw" / f"{part.track_name}.mid", retime(notes, a, lead), a.bpm,
                   name=part.track_name, channel=ch)
        cleaned = clean_part(notes, role, a, lead, snap_to_key=opt.snap_to_key, strength=opt.quantize_strength)
        part.midi = write_midi(out / "midi" / f"{part.track_name}.mid", cleaned, a.bpm,
                               name=part.track_name, channel=ch)
        part.notes = len(cleaned)
        log(f"  {part.track_name}: {len(notes)} raw notes -> {len(cleaned)} after cleanup")

    # 5. Instruments, then the session.
    cli = find_soundcraft_cli(opt.soundcraft_cli)
    assign_instruments(parts, opt, cli)
    plan = SessionPlan(a, parts, mix=mix, keep_vocal_audio=opt.keep_vocal_audio)
    script = plan.write_script(out / "session.steps")
    report = {
        "analysis": json.loads((out / "analysis.json").read_text()),
        "audio_offset_seconds": round(audio_offset_seconds(a), 4),
        "skipped_stems": {k: round(levels[k], 1) for k in sorted(gated)},
        "parts": [{"part": p.key, "track": p.track_name, "stem": str(p.stem), "notes": p.notes,
                   "midi": str(p.midi) if p.midi else None,
                   "instrument": (p.instrument_name or p.role.instrument) if p.midi else None} for p in parts],
        "script": str(script),
    }
    if cli and opt.render:
        log("building the SoundCraft session and rendering a preview")
        if opt.match_levels:
            run_script(cli, script, out / "song.scraft")
            if match_levels(cli, out / "song.scraft", parts, log):
                script = plan.write_script(out / "session.steps")
        bounce = run_script(cli, script, out / "song.scraft", out / "renders" / "preview.wav")
        report["levels_db"] = {p.track_name: p.volume_db for p in parts if p.volume_db is not None}
        report["session"] = str(out / "song.scraft")
        report["preview"] = bounce
    elif not cli:
        log("soundcraft-cli not found: wrote session.steps; build it later with "
            "`soundcraft-cli script session.steps --save song.scraft`")
    report["daw_export"] = str(write_daw_export(out, a, parts, mix))
    write_project_files(out, a, parts, cli)
    (out / "report.json").write_text(json.dumps(report, indent=2))
    return report


def write_daw_export(out: Path, a: an.Analysis, parts: list[Part], mix: Path) -> Path:
    """``daw-export/``: everything lined up to start at bar 1, for any other DAW (Ableton, Logic, FL, ...).

    The MIDI files already start at bar 1 (an empty lead-in bar, then the song). The audio (the original
    song and each stem) gets the same lead-in as silence, so dropping every file at 1.1.1 lines it all up.
    """
    dest = out / "daw-export"
    (dest / "midi").mkdir(parents=True, exist_ok=True)
    (dest / "audio").mkdir(parents=True, exist_ok=True)
    pad = audio_offset_seconds(a)

    def padded(src: Path, name: str) -> None:
        x, sr = sf.read(str(src), always_2d=True)
        silence = np.zeros((int(round(pad * sr)), x.shape[1]), dtype=x.dtype)
        sf.write(str(dest / "audio" / f"{name}.wav"), np.concatenate([silence, x]), sr, subtype="PCM_24")

    padded(mix, "Original Song")
    for p in parts:
        if p.stem is not None:
            padded(p.stem, f"Stem - {p.track_name}")
        if p.midi is not None:
            shutil.copy(p.midi, dest / "midi" / p.midi.name)
    (dest / "README.txt").write_text(
        f"Set your DAW to {a.bpm:.2f} BPM, {a.beats_per_bar}/4, then drop every file in midi/ and audio/ at bar 1\n"
        f"(1.1.1). Bar 1 is an empty lead-in; the song's first downbeat is bar 2. Everything lines up.\n"
        f"Key: {a.key}. MIDI drums use General MIDI notes (36 kick, 38 snare, 42/46 hats).\n")
    return dest


def cli_has(cli: str | None, command: str) -> bool:
    """Whether this soundcraft-cli knows ``command`` (WaveCraft adds mix.sampler_load_sfz)."""
    if not cli:
        return False
    import subprocess
    try:
        out = subprocess.run([cli, "commands"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return command in out


def assign_instruments(parts: list[Part], opt: Options, cli: str | None) -> None:
    """Give each transcribed part a sampled instrument from the library, where one is installed."""
    from . import instruments as lib
    unknown = [p for p in opt.instrument_for if p not in lib.DEFAULTS]
    if unknown:
        raise ValueError(f"--instrument: no part {unknown[0]!r} (parts: {', '.join(lib.DEFAULTS)})")
    for part, id_ in opt.instrument_for.items():
        if id_ not in lib.BY_ID and lib.find(id_) is None:
            raise ValueError(f"--instrument {part}={id_}: no such instrument (see `song2daw instruments list`)")
    if opt.instruments == "synth":
        return
    if opt.instruments == "auto" and cli and not cli_has(cli, "mix.sampler_load_sfz"):
        opt.log("  this soundcraft-cli cannot load sampled instruments (WaveCraft can): using synths")
        return
    for p in parts:
        if not p.midi:
            continue
        part = p.key.split(":")[0]
        want = opt.instrument_for.get(part)
        got = lib.choose(part, want)
        if got is None:
            if want or opt.instruments == "library":
                opt.log(f"  {p.track_name}: {want or lib.DEFAULTS.get(part)} is not installed "
                        f"(`song2daw instruments get {want or lib.DEFAULTS.get(part)}`): using the synth")
            continue
        p.sfz = got.path
        p.instrument_name = got.meta.get("name", got.id) + (" (starter)" if got.starter else "")
        opt.log(f"  {p.track_name}: {p.instrument_name}")


def write_project_files(out: Path, a: an.Analysis, parts: list[Part], cli: str | None) -> None:
    """CLAUDE.md (the producer brief) and .mcp.json (SoundCraft's MCP server, confined to this folder)."""
    (out / "renders").mkdir(exist_ok=True)
    tracks = "\n".join(
        f"| {p.track_name} | {(p.instrument_name or p.role.instrument) if p.midi else 'audio'} | {p.notes if p.midi else '-'} | "
        f"{p.stem.name if p.stem else '-'} |" for p in parts)
    values = dict(bpm=f"{a.bpm:.2f}", key=a.key, key_conf=f"{a.key_confidence:.2f}",
                  beats_per_bar=a.beats_per_bar, offset=f"{audio_offset_seconds(a):.3f}",
                  duration=f"{a.duration:.1f}", tracks=tracks)
    for name in ("CLAUDE.md", "AGENTS.md"):
        tpl = Template(resources.files("song2daw").joinpath(f"templates/{name}").read_text())
        (out / name).write_text(tpl.substitute(values))
    # The agent may read the project and the instrument library (to swap instruments), write only the project.
    from . import instruments as lib
    reads = [str(out)] + [str(d) for d in [lib.library_dir(), *lib.starter_dirs()] if d.is_dir()]
    args = ["mcp"]
    for r in dict.fromkeys(reads):
        args += ["--automation-read-root", r]
    server = {"command": cli or "soundcraft-cli",
              "args": [*args, "--automation-write-root", str(out)],
              "env": {"SOUNDCRAFT_NO_PREFS": "1"}}
    (out / ".mcp.json").write_text(json.dumps({"mcpServers": {"soundcraft": server}}, indent=2) + "\n")
    shutil.copy(resources.files("song2daw").joinpath("templates/producer-checklist.md"),
                out / "producer-checklist.md")
