"""Bleed removal, stem gating and the pipeline's glue, without ML models or SoundCraft."""

from __future__ import annotations

import json

import numpy as np
import pytest
import soundfile as sf

from song2daw import pipeline
from song2daw.bleed import PitchEnergy, drop_weak, remove_bleed, stem_level_db
from song2daw.notes import Note

SR = 22050


def hz(m: int) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def tones(spec: list[tuple[float, float, int, float]], seconds: float = 4.0) -> np.ndarray:
    """spec: (start s, end s, midi pitch, amplitude)"""
    y = np.zeros(int(seconds * SR))
    for s, e, p, a in spec:
        t = np.arange(int((e - s) * SR)) / SR
        env = np.minimum(1.0, t / 0.005) * np.exp(-t * 2)
        i = int(s * SR)
        y[i:i + len(t)] += a * env * np.sin(2 * np.pi * hz(p) * t)
    return y


def write(path, y):
    sf.write(str(path), y, SR)
    return path


def test_bleed_copy_removed_but_real_doubling_kept(tmp_path):
    # Keys play A4 at 0.5 s and E5 at 1.5 s. The synth stem has a -30 dB copy of the A4 (bleed) and its own
    # C5 at 2.5 s, and doubles the E5 at full level.
    keys = write(tmp_path / "piano.wav", tones([(0.5, 1.2, 69, 0.5), (1.5, 2.2, 76, 0.5)]))
    synth = write(tmp_path / "other.wav", tones([(0.5, 1.2, 69, 0.016), (1.5, 2.2, 76, 0.5), (2.5, 3.2, 72, 0.5)]))
    parts = {"piano": [Note(0.5, 1.2, 69), Note(1.5, 2.2, 76)],
             "other": [Note(0.51, 1.2, 69), Note(1.5, 2.2, 76), Note(2.5, 3.2, 72)]}
    kept, dropped = remove_bleed(parts, {"piano": PitchEnergy(keys), "other": PitchEnergy(synth)})
    assert dropped == {"piano": 0, "other": 1}
    assert [n.pitch for n in kept["other"]] == [76, 72]
    assert [n.pitch for n in kept["piano"]] == [69, 76]


def test_drop_weak_removes_notes_without_energy(tmp_path):
    spec = [(0.2 + i * 0.4, 0.5 + i * 0.4, 60 + i, 0.5) for i in range(8)]
    stem = write(tmp_path / "s.wav", tones(spec))
    notes = [Note(s, e, p) for s, e, p, _ in spec] + [Note(1.0, 1.3, 90)]  # nothing plays at 90
    kept, n = drop_weak(notes, PitchEnergy(stem))
    assert n == 1 and all(k.pitch != 90 for k in kept)


def test_stem_level(tmp_path):
    loud = tones([(0, 3, 60, 0.5)])
    mix = write(tmp_path / "mix.wav", loud)
    quiet = write(tmp_path / "q.wav", loud * 0.01)
    assert stem_level_db(quiet, mix) == pytest.approx(-40.0, abs=0.1)


def test_pipeline_gates_silent_stems_and_writes_project(tmp_path, monkeypatch):
    stems = tmp_path / "stems"
    stems.mkdir()
    write(stems / "bass.wav", tones([(0.5 * i, 0.5 * i + 0.4, 33, 0.4) for i in range(16)], 8.0))
    write(stems / "piano.wav", tones([(1.0 * i, 1.0 * i + 0.8, 60 + i % 3, 0.3) for i in range(8)], 8.0))
    write(stems / "vocals.wav", tones([(1, 2, 70, 0.0005)], 8.0))  # an "instrumental": residue only
    rng = np.random.default_rng(1)
    clicks = np.zeros(8 * SR)
    for i in range(16):
        clicks[int(i * 0.5 * SR):int(i * 0.5 * SR) + 400] = rng.standard_normal(400) * 0.6
    write(stems / "drums.wav", clicks)

    seen = []

    def fake_transcribe(path, role):
        seen.append(path.stem)
        if role.transcriber == "drums":
            return [Note(0.5 * i, 0.5 * i + 0.1, 36, 100) for i in range(16)]
        if path.stem == "bass":
            return [Note(0.5 * i, 0.5 * i + 0.4, 33, 100) for i in range(16)]
        return [Note(1.0 * i, 1.0 * i + 0.8, 60 + i % 3, 90) for i in range(8)]

    monkeypatch.setattr(pipeline, "transcribe", fake_transcribe)
    out = tmp_path / "out"
    report = pipeline.run(pipeline.Options(out=out, stems=stems, bpm=120.0, soundcraft_cli=None,
                                           render=False, log=lambda m: None))
    assert "vocals" in report["skipped_stems"] and "vocals" not in seen
    assert {p["part"] for p in report["parts"]} == {"bass", "piano", "drums"}
    assert all(p["notes"] > 0 for p in report["parts"])
    for f in ("analysis.json", "session.steps", "CLAUDE.md", ".mcp.json", "producer-checklist.md",
              "midi/Bass.mid", "midi/raw/Keys.mid"):
        assert (out / f).exists(), f
    mcp = json.loads((out / ".mcp.json").read_text())["mcpServers"]["soundcraft"]
    assert mcp["args"][mcp["args"].index("--automation-write-root") + 1] == str(out.resolve())
    assert "120.00 BPM" in (out / "CLAUDE.md").read_text()
    steps = (out / "session.steps").read_text()
    assert "Vocals" not in steps and '"name":"Ref Bass"' in steps


@pytest.fixture
def quick(monkeypatch):
    """run() with a stand-in transcriber and no SoundCraft."""
    notes = [Note(0.5 * i, 0.5 * i + 0.4, 40, 100) for i in range(16)]
    monkeypatch.setattr(pipeline, "transcribe", lambda path, role: notes)
    return lambda **kw: pipeline.run(pipeline.Options(bpm=120.0, render=False, instruments="synth",
                                                      log=lambda m: None, **kw))


def _stem_folder(folder, **pitches):
    folder.mkdir()
    for name, pitch in pitches.items():
        write(folder / f"{name}.wav", tones([(0.5 * i, 0.5 * i + 0.4, pitch, 0.3) for i in range(8)], 4.0))
    return folder


def test_running_into_a_folder_keeps_the_users_files(tmp_path, quick):
    stems = _stem_folder(tmp_path / "stems", bass=40, piano=64)
    out = tmp_path / "out"
    out.mkdir()
    song = write(out / "song.wav", tones([(0, 3, 60, 0.5)], 4.0))
    (out / "CLAUDE.md").write_text("# My notes")
    (out / ".mcp.json").write_text('{"mcpServers": {"mine": {"command": "x"}}}')
    before = song.read_bytes()
    for _ in range(2):
        quick(out=out, stems=stems, mix=song)
        assert song.read_bytes() == before
        assert (out / "CLAUDE.md").read_text() == "# My notes"
        assert "song-44k.wav" in (out / "song2daw-CLAUDE.md").read_text()
        assert set(json.loads((out / ".mcp.json").read_text())["mcpServers"]) == {"mine", "soundcraft"}


def test_a_second_run_drops_the_parts_it_leaves_out_and_keeps_the_mix(tmp_path, quick):
    stems = _stem_folder(tmp_path / "stems", bass=40, piano=64)
    out = tmp_path / "out"
    quick(out=out, stems=stems)
    whole = sf.read(str(out / "song.wav"))[0]
    (out / "daw-export" / "midi" / "My idea.mid").write_bytes(b"")
    quick(out=out, stems=stems, parts={"bass"})
    export = out / "daw-export"
    assert sorted(f.name for f in (export / "midi").iterdir()) == ["Bass.mid", "My idea.mid"]
    assert sorted(f.name for f in (export / "audio").iterdir()) == ["Original Song.wav", "Stem - Bass.wav"]
    assert np.array_equal(sf.read(str(out / "song.wav"))[0], whole)  # still every stem, not the bass alone


def test_compressed_stems_are_converted(tmp_path, quick):
    if "MP3" not in sf.available_formats():
        pytest.skip("libsndfile here can't write MP3")
    stems = _stem_folder(tmp_path / "stems", bass=40)
    y, sr = sf.read(str(stems / "bass.wav"))
    sf.write(str(stems / "piano.mp3"), y, sr, format="MP3")
    out = tmp_path / "out"
    report = quick(out=out, stems=stems)
    used = {p["part"]: p["stem"] for p in report["parts"]}
    assert used["bass"].endswith("bass.wav") and sf.info(used["piano"]).format == "WAV"


@pytest.mark.parametrize("fmt,ext", [("WAV", "wav"), ("FLAC", "flac"), ("OGG", "ogg"), ("AIFF", "aiff"),
                                     ("MP3", "mp3")])
def test_prepare_input_any_format_to_stereo_44k(tmp_path, fmt, ext):
    if fmt not in sf.available_formats():
        pytest.skip(f"libsndfile here can't write {fmt}")
    y = tones([(0, 2.5, 69, 0.5)], 3.0)  # mono, 22.05 kHz
    src = tmp_path / f"song.{ext}"
    sf.write(str(src), y, SR, format=fmt)
    out = pipeline.prepare_input(src, tmp_path / "song_norm.wav")
    info = sf.info(str(out))
    assert (info.samplerate, info.channels) == (44100, 2)
    assert info.duration == pytest.approx(3.0, abs=0.1)


def test_prepare_input_rejects_missing_and_garbage(tmp_path):
    with pytest.raises(FileNotFoundError):
        pipeline.prepare_input(tmp_path / "nope.mp3", tmp_path / "o.wav")
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not audio at all" * 100)
    with pytest.raises(ValueError):
        pipeline.prepare_input(bad, tmp_path / "o.wav")


def test_bundle_packs_session_and_audio(tmp_path):
    import json, zipfile
    from song2daw.session import bundle
    (tmp_path / "Audio Files").mkdir()
    (tmp_path / "Audio Files" / "Bass.wav").write_bytes(b"RIFFbass")
    outside = tmp_path / "elsewhere"; outside.mkdir()
    (outside / "Mix.wav").write_bytes(b"RIFFmix")
    sess = {"name": "song", "sources": [
        {"id": 1, "path": "Audio Files/Bass.wav"},
        {"id": 2, "path": str(outside / "Mix.wav")},
        {"id": 3, "path": "Audio Files/Bass.wav"},
    ]}
    (tmp_path / "song.scraft").write_text(json.dumps(sess))
    res = bundle(tmp_path / "song.scraft")
    assert res["audio_files"] == 2
    z = zipfile.ZipFile(res["bundle"])
    assert all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist())
    assert sorted(z.namelist()) == ["Audio Files/Bass.wav", "Audio Files/Mix.wav", "song.scraft"]
    inner = json.loads(z.read("song.scraft"))
    assert [s["path"] for s in inner["sources"]] == ["Audio Files/Bass.wav", "Audio Files/Mix.wav", "Audio Files/Bass.wav"]
    assert json.loads((tmp_path / "song.scraft").read_text()) == sess   # original untouched
