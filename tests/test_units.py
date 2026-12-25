"""Fast tests: no ML models, no SoundCraft."""

from __future__ import annotations

import json

import numpy as np
import pytest
import soundfile as sf

from song2daw import analyze as an
from song2daw.build import Part, SessionPlan, audio_offset_seconds, session_tempos
from song2daw.clean import (clean_part, key_snap, merge_fragments, monophonic, quantize, remove_overtones,
                            retime)
from song2daw.ears import analyse, compare
from song2daw.notes import BeatNote, Note, read_midi_seconds, write_midi
from song2daw.roles import ROLES, find_stems, role_for_stem
from song2daw.transcribe import CLOSED_HAT, KICK, SNARE, transcribe_drums

A = an.Analysis(bpm=120.0, first_downbeat=0.3, beats_per_bar=4, key="A minor", key_confidence=0.9, duration=10)


def test_midi_roundtrip(tmp_path):
    notes = [BeatNote(0, 1, 60, 100), BeatNote(1, 1.5, 64, 90), BeatNote(1, 2, 67, 80)]
    p = write_midi(tmp_path / "x.mid", notes, 120.0, name="Keys")
    back = read_midi_seconds(p)
    assert [(n.pitch, round(n.start, 3), round(n.end, 3)) for n in back] == [
        (60, 0.0, 0.5), (64, 0.5, 0.75), (67, 0.5, 1.0)]


def test_retime_places_first_downbeat_after_lead_in():
    bn = retime([Note(0.3, 0.8, 60), Note(0.8, 1.3, 62)], A, lead_in_beats=4)
    assert bn[0].start == pytest.approx(4.0) and bn[0].end == pytest.approx(5.0)
    assert bn[1].start == pytest.approx(5.0)
    assert audio_offset_seconds(A) == pytest.approx(4 * 0.5 - 0.3)


def test_quantize_and_strength():
    q = quantize([BeatNote(1.07, 1.43, 60)], 0.25)
    assert (q[0].start, q[0].end) == (1.0, 1.5)
    half = quantize([BeatNote(1.1, 1.5, 60)], 0.25, strength=0.5)
    assert half[0].start == pytest.approx(1.05)


def test_merge_fragments_keeps_restruck_chords_but_joins_quiet_tails():
    restrike = [BeatNote(0, 1.47, 60, 100), BeatNote(1.47, 2.4, 60, 98)]
    assert len(merge_fragments(restrike)) == 2
    tail = [BeatNote(0, 1.0, 60, 100), BeatNote(1.02, 2.0, 60, 50)]
    merged = merge_fragments(tail)
    assert len(merged) == 1 and merged[0].end == 2.0


def test_remove_overtones():
    notes = [BeatNote(0, 2, 45, 100), BeatNote(0, 1, 57, 60), BeatNote(0, 1, 52, 90)]
    kept = {n.pitch for n in remove_overtones(notes)}
    assert kept == {45, 52}  # the quiet octave goes, the fifth stays
    loud_octave = [BeatNote(0, 2, 33, 90), BeatNote(0.5, 1.2, 45, 95)]
    assert {n.pitch for n in remove_overtones(loud_octave, float("inf"))} == {33}


def test_monophonic_keeps_lowest_and_cuts_overlaps():
    notes = [BeatNote(0, 2, 40, 90), BeatNote(0, 2, 52, 90), BeatNote(1, 2, 43, 90)]
    out = monophonic(notes, keep_lowest=True)
    assert [(n.start, n.end, n.pitch) for n in out] == [(0, 1, 40), (1, 2, 43)]


def test_key_snap():
    out = key_snap([BeatNote(0, 1, 61), BeatNote(0, 1, 60), BeatNote(0, 1, 66)], "A minor")
    assert [n.pitch for n in out] == [60, 60, 65]


def test_clean_part_drums_fixed_length_and_dedupe():
    raw = [Note(0.30, 0.4, KICK, 100), Note(0.31, 0.4, KICK, 110), Note(0.56, 0.6, SNARE, 90)]
    out = clean_part(raw, ROLES["drums"], A, 4)
    assert [(n.start, n.pitch, n.velocity) for n in out] == [(4.0, KICK, 110), (4.5, SNARE, 90)]
    assert all(n.duration == pytest.approx(0.125) for n in out)


def test_roles_from_filenames(tmp_path):
    assert role_for_stem("drums.wav") == "drums"
    assert role_for_stem("Song - Bass.wav") == "bass"
    assert role_for_stem("My Song (Lead Vocals).flac") == "vocals"
    assert role_for_stem("Keys.wav") == "piano"
    assert role_for_stem("readme.txt") is None
    for name in ("vocals.wav", "backing vocals.wav", "other.wav", "notes.txt"):
        (tmp_path / name).write_bytes(b"")
    found = find_stems(tmp_path)
    assert set(found) == {"vocals", "vocals:2", "other"}


def _stems(folder, *names):
    folder.mkdir()
    for name in names:
        (folder / name).write_bytes(b"")
    return {role: f.name for role, f in find_stems(folder).items()}


def test_words_in_the_song_title_do_not_name_the_part(tmp_path):
    names = [f"Bass Drop ({part}).wav" for part in ("Drums", "Keys", "Synth", "Vocals")]
    assert _stems(tmp_path / "title", "Bass Drop.wav", *names) == {
        "drums": "Bass Drop (Drums).wav", "piano": "Bass Drop (Keys).wav",
        "other": "Bass Drop (Synth).wav", "vocals": "Bass Drop (Vocals).wav"}
    # Shared words that are the part, not a title, still count.
    assert set(_stems(tmp_path / "two", "bass amp.wav", "bass di.wav")) == {"bass", "bass:2"}
    assert set(_stems(tmp_path / "one", "bass.wav")) == {"bass"}


def test_an_instrumental_is_a_part_only_without_its_own_instruments(tmp_path):
    assert set(_stems(tmp_path / "all", "drums.wav", "instrumental.wav", "vocals.wav")) == {"drums", "vocals"}
    assert set(_stems(tmp_path / "pair", "instrumental.wav", "vocals.wav")) == {"other", "vocals"}


def test_fit_grid_ignores_outliers():
    beats = 0.37 + 0.5 * np.arange(40)
    beats[10] += 0.2
    beats = np.delete(beats, 20)  # a missed beat
    period, t0 = an.fit_grid(beats)
    assert period == pytest.approx(0.5, abs=1e-3) and t0 == pytest.approx(0.37, abs=5e-3)


def _tone(freqs, seconds, sr=22050):
    t = np.arange(int(seconds * sr)) / sr
    return sum(np.sin(2 * np.pi * f * t) for f in freqs) / len(freqs)


def test_detect_key_a_minor():
    sr = 22050
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)  # noqa: E731
    prog = [[57, 60, 64], [53, 57, 60], [52, 55, 59, 64], [57, 60, 64]]  # Am F Em Am
    y = np.concatenate([_tone([hz(m) for m in ch] + [hz(ch[0] - 12)], 1.5, sr) for ch in prog * 3])
    key, conf = an.detect_key(y, sr)
    assert key in ("A minor", "C major") and conf > 0.5


def _drum_audio(sr=44100):
    """Kick on beats 1 and 3, snare on 2 and 4, closed hats on the off-beats, 120 BPM."""
    y = np.zeros(int(4.2 * sr))
    rng = np.random.default_rng(0)
    t = np.arange(int(0.3 * sr)) / sr
    kick = np.sin(2 * np.pi * (50 + 120 * np.exp(-t * 40)) * t) * np.exp(-t * 12)
    snare = (rng.standard_normal(len(t)) * 0.6 + np.sin(2 * np.pi * 200 * t)) * np.exp(-t * 25)
    th = np.arange(int(0.05 * sr)) / sr
    hat = np.diff(rng.standard_normal(len(th) + 1)) * np.exp(-th * 90) * 0.5
    expected = []
    for beat in range(8):
        at = int((0.1 + beat * 0.5) * sr)
        if beat % 2 == 0:
            y[at:at + len(kick)] += kick
            expected.append((round(0.1 + beat * 0.5, 2), KICK))
        else:
            y[at:at + len(snare)] += snare * 0.7
            expected.append((round(0.1 + beat * 0.5, 2), SNARE))
        h = at + int(0.25 * sr)
        y[h:h + len(hat)] += hat
        expected.append((round(0.35 + beat * 0.5, 2), CLOSED_HAT))
    return y, sorted(expected)


def test_transcribe_drums_synthetic(tmp_path):
    y, expected = _drum_audio()
    path = tmp_path / "drums.wav"
    sf.write(path, y / np.abs(y).max() * 0.9, 44100)
    got = transcribe_drums(path)
    hits = {(round(n.start, 2), n.pitch) for n in got}
    found = sum(any(abs(t - gt) <= 0.03 and p == gp for t, p in hits) for gt, gp in expected)
    assert found / len(expected) >= 0.9
    assert len(got) <= len(expected) + 2


def test_session_steps(tmp_path):
    bass_mid = write_midi(tmp_path / "Bass.mid", [BeatNote(4, 5, 33)], 120.0, name="Bass")
    stem = tmp_path / "vocals.wav"
    sf.write(stem, np.zeros(1000), 44100)
    parts = [Part("bass", ROLES["bass"], bass_mid, tmp_path / "bass.wav"),
             Part("vocals", ROLES["vocals"], None, stem)]
    script = SessionPlan(A, parts).write_script(tmp_path / "s.steps")
    lines = script.read_text().splitlines()
    cmds = [ln.split(" ", 1)[0] for ln in lines]
    assert cmds[:3] == ["event.tempo", "event.meter", "event.add_key_change"]
    assert "mix.new_bus" not in cmds  # bass sends nothing, and the vocal has no MIDI
    imp = [json.loads(ln.split(" ", 1)[1]) for ln in lines if ln.startswith("file.import_audio")]
    assert all(p["at"] == {"seconds": pytest.approx(1.7)} for p in imp)
    # Each file goes onto a track made for it, never onto one found by the file's name: "bass" is taken.
    tracks = [json.loads(ln.split(" ", 1)[1])["name"] for ln in lines if ln.startswith("track.new")]
    assert tracks == [p["track"] for p in imp] == ["Ref Bass", "Vocals"]
    mutes = [json.loads(ln.split(" ", 1)[1])["tracks"] for ln in lines if ln.startswith("mix.mute")]
    assert mutes == [["Ref Bass"]]  # the vocal stays audible


def test_lufs_calibration(tmp_path):
    sr = 48000
    t = np.arange(sr * 5) / sr
    sine = np.sin(2 * np.pi * 997 * t)
    sf.write(tmp_path / "mono.wav", sine, sr, subtype="FLOAT")
    # BS.1770: a full-scale 997 Hz sine in one channel measures -3.01 LUFS.
    assert analyse(tmp_path / "mono.wav").lufs == pytest.approx(-3.01, abs=0.05)
    sf.write(tmp_path / "quiet.wav", sine * 0.1, sr, subtype="FLOAT")
    res = compare(tmp_path / "quiet.wav", tmp_path / "mono.wav")
    assert res["lufs_diff"] == pytest.approx(-20.0, abs=0.05)
    assert any("quieter" in n for n in res["notes"])


def test_finish_message_points_at_what_to_open(tmp_path):
    from song2daw.cli import finish_message

    full = finish_message(tmp_path, {"session": "s", "preview": "p", "daw_export": "d"})
    assert "song.scraft" in full and "renders/preview.wav" in full and "daw-export/" in full
    assert f"cd {tmp_path} && claude" in full
    bare = finish_message(tmp_path, {"daw_export": "d"})
    assert "song.scraft" not in bare and "daw-export/" in bare


def test_unknown_parts_are_refused_before_separation(tmp_path):
    from song2daw.pipeline import Options, check_parts, run

    check_parts({"drums", "bass"})
    check_parts(None)
    with pytest.raises(ValueError, match="Choose from: drums,bass,piano,guitar,other,vocals"):
        check_parts({"drums", "drum"})
    # run() refuses before it looks for the song, so a missing file never gets that far.
    with pytest.raises(ValueError, match="unknown part in --parts: keys"):
        run(Options(out=tmp_path / "out", mix=tmp_path / "missing.mp3", parts={"keys"}))
    assert not (tmp_path / "out").exists()


def _band(bpms, sr=22050):
    """Kick and snare on the beats and hats between, one tempo per beat. Returns the beat times and audio."""
    rng = np.random.default_rng(1)
    beats = 0.6 + np.concatenate([[0.0], np.cumsum(60.0 / np.asarray(bpms, float))])
    y = np.zeros(int((beats[-1] + 1) * sr))
    t = np.arange(int(0.2 * sr)) / sr
    kick = np.sin(2 * np.pi * (50 + 90 * np.exp(-t * 40)) * t) * np.exp(-t * 14)
    snare = rng.standard_normal(len(t)) * np.exp(-t * 22) * 0.4
    hat = np.diff(rng.standard_normal(len(t) + 1)) * np.exp(-t * 80) * 0.2
    for i in range(len(beats) - 1):
        for at, sound in ((beats[i], snare if i % 2 else kick), ((beats[i] + beats[i + 1]) / 2, hat)):
            y[int(at * sr):int(at * sr) + len(t)] += sound
    return beats[:-1], y / np.abs(y).max() * 0.9


def test_the_grid_follows_a_band_that_speeds_up_and_only_then(tmp_path):
    beats, y = _band(np.linspace(100, 124, 80))
    sf.write(tmp_path / "band.wav", y, 22050)
    a = an.analyze(tmp_path / "band.wav", bpm=110)
    assert a.tempo_map and a.tempos()[0][1] < 106 < 118 < a.tempos()[-1][1]
    placed = np.array([a.beat_at(b) for b in beats])
    off = placed - np.arange(len(beats))
    assert np.abs(off - np.round(np.median(off))).max() < 0.15
    # Asked to stay steady, or given a steady song, it is one tempo.
    assert not an.analyze(tmp_path / "band.wav", bpm=110, steady=True).tempo_map
    _, y = _band(np.full(80, 110.0))
    sf.write(tmp_path / "steady.wav", y, 22050)
    steady = an.analyze(tmp_path / "steady.wav", bpm=112)
    assert not steady.tempo_map


def test_a_moving_tempo_reaches_the_session_and_the_midi(tmp_path):
    a = an.Analysis(bpm=110, first_downbeat=0.5, beats_per_bar=4, key="A minor", key_confidence=1.0, duration=9.0,
                    tempo_map=[[0.0, 0.5], [4.0, 2.9], [8.0, 4.9]])  # 100 BPM, then 120
    a.save(tmp_path / "a.json")
    assert an.Analysis.load(tmp_path / "a.json") == a
    assert [round(b, 6) for b in (a.beat_at(0.5), a.beat_at(2.9), a.beat_at(3.9), a.beat_at(0.2), a.beat_at(5.4))] == \
        [0, 4, 6, -0.5, 9]
    steps = [p for c, p in SessionPlan(a, []).build_steps() if c == "event.tempo"]
    assert steps == [{"bpm": 100.0}, {"bpm": 120.0, "at": "bars_beats:3|1|000"}]
    # A note heard at 3.9 s comes back at 3.9 s plus the lead-in, whatever the tempo did on the way.
    midi = write_midi(tmp_path / "x.mid", retime([Note(3.9, 4.4, 60)], a, 4), session_tempos(a))
    note, = read_midi_seconds(midi)
    assert note.start == pytest.approx(3.9 + audio_offset_seconds(a), abs=0.005)


def _snare_and_hats(hat_on_snare, sr=44100):
    from scipy.signal import butter, lfilter
    rng = np.random.default_rng(2)
    y = np.zeros(9 * sr)
    t = np.arange(int(0.3 * sr)) / sr
    tone = lambda lo, hi: lfilter(*butter(2, [lo / (sr / 2), hi / (sr / 2)], "band"), rng.standard_normal(len(t)))  # noqa: E731
    for i in range(32):
        at = int((0.1 + i * 0.25) * sr)
        if i % 4 == 2:
            y[at:at + len(t)] += (tone(500, 8000) + np.sin(2 * np.pi * 200 * t) * 0.6) * np.exp(-t * 20)
            if not hat_on_snare:
                continue
        y[at:at + len(t)] += tone(7000, 16000) * np.exp(-t * 70) * 0.6
    return y / np.abs(y).max() * 0.9


@pytest.mark.parametrize("hat_on_snare", [True, False])
def test_a_hat_struck_with_the_snare_is_heard(tmp_path, hat_on_snare):
    sf.write(tmp_path / "d.wav", _snare_and_hats(hat_on_snare), 44100)
    got = transcribe_drums(tmp_path / "d.wav")
    snares = [n.start for n in got if n.pitch == SNARE]
    assert len(snares) == 8
    under = sum(any(abs(n.start - s) < 0.03 for n in got if n.pitch == CLOSED_HAT) for s in snares)
    assert under >= 7 if hat_on_snare else under <= 1


def test_a_phantom_an_octave_down_is_dropped_and_a_real_octave_kept(tmp_path):
    from song2daw.bleed import PitchEnergy, drop_suboctaves
    sr = 22050
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)  # noqa: E731
    single = _tone([hz(64)], 1.0, sr) + 0.05 * _tone([hz(52)], 1.0, sr)
    octave = _tone([hz(64)], 1.0, sr) + 0.8 * _tone([hz(52)], 1.0, sr)
    sf.write(tmp_path / "k.wav", 0.4 * np.concatenate([single, octave]), sr)
    notes = [Note(0, 1, 64, 95), Note(0, 1, 52, 70), Note(1, 2, 64, 95), Note(1, 2, 52, 90)]
    kept, n = drop_suboctaves(notes, PitchEnergy(tmp_path / "k.wav"))
    assert n == 1 and notes[1] not in kept
