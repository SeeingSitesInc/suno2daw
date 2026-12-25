"""The SFZ reader and the instrument renderer, on small instruments written here."""

from __future__ import annotations

import email.message
import json
import re
import urllib.error
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from song2daw import instruments as lib
from song2daw import sfz

SR = 22050


def tone(path: Path, freq: float, seconds: float = 1.0, amp: float = 0.5, stereo: bool = False) -> None:
    t = np.arange(int(SR * seconds)) / SR
    x = (amp * np.sin(2 * np.pi * freq * t)).astype("float32")
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.stack([x, x], 1) if stereo else x, SR)


def regions(sfz_text: str) -> list[dict]:
    return [dict(re.findall(r"(\w+)=(\S+)", line)) for line in sfz_text.splitlines() if line.startswith("<region>")]


def read_text(root: Path):
    return lambda p: (root / p).read_text()


def test_defaults_pick_the_sound_that_plays(tmp_path):
    (tmp_path / "inc").mkdir()
    (tmp_path / "inc" / "keys.txt").write_text("#define $KICK 36\n#define $LVL 20\n")
    (tmp_path / "kit.sfz").write_text("""
// a kit with two microphones, round robins, a pedal-controlled hat and a release trigger
#include "inc/keys.txt"
<control> default_path=s\\ set_cc4=0 set_hdcc$LVL=0.5 label_cc4=Pedal
<global> loop_mode=one_shot amplitude_oncc$LVL=200
<group> key=$KICK
<region> sample=kick_close.wav lorand=0 hirand=0.5
<region> sample=kick_close_rr2.wav lorand=0.5
<region> sample=kick_room.wav seq_position=1 volume=-6 pan=-100
<region> sample=kick_room_rr2.wav seq_position=2
<group> key=c3 hicc4=63   /* closed hat: pedal down at the default */
<region> sample=hat_closed.wav
<group> key=48 locc4=64
<region> sample=hat_open.wav
<region> sample=tail.wav trigger=release key=36
<region> sample=*sine key=70
""")
    inst = sfz.read("kit.sfz", read_text(tmp_path))
    by_sample = {z.sample: z for z in inst.zones}
    assert set(by_sample) == {"s/kick_close.wav", "s/kick_room.wav", "s/hat_closed.wav"}
    kick, room, hat = by_sample["s/kick_close.wav"], by_sample["s/kick_room.wav"], by_sample["s/hat_closed.wav"]
    assert (kick.lokey, kick.hikey, kick.center) == (36, 36, 36)
    assert hat.center == 48  # c3 = 48
    assert abs(kick.gain - 1.0) < 1e-6  # amplitude_oncc: half of 200 %
    assert abs(room.gain - 10 ** (-6 / 20)) < 1e-6 and room.pan == -1.0
    assert kick.loop_mode == "one_shot"
    assert inst.skipped == {"round robin": 2, "controller range": 1, "release or legato trigger": 1, "generator": 1}


def test_keyswitch_default_and_note_offsets(tmp_path):
    (tmp_path / "ks.sfz").write_text("""
<control> octave_offset=1 note_offset=-2
<global> sw_lokey=24 sw_hikey=25 sw_default=25
<region> sample=a.wav sw_last=24 lokey=60 hikey=72 pitch_keycenter=66
<region> sample=b.wav sw_last=25 lokey=60 hikey=72 pitch_keycenter=66 tune=-20 transpose=1
""")
    inst = sfz.read("ks.sfz", read_text(tmp_path))
    assert [z.sample for z in inst.zones] == ["b.wav"]
    z = inst.zones[0]
    assert (z.lokey, z.hikey, z.center, z.tune) == (70, 82, 76, 80.0)


def test_render_mixes_microphones_thins_and_writes_a_flat_instrument(tmp_path):
    src = tmp_path / "src"
    for i, note in enumerate((48, 52, 55, 60, 64)):
        for layer, amp in ((1, 0.1), (2, 0.3), (3, 0.6)):
            tone(src / f"n{note}_v{layer}.wav", 220 * 2 ** ((note - 57) / 12), amp=amp, seconds=2.0)
    tone(src / "kick_a.wav", 60, 0.3, amp=0.4)
    tone(src / "kick_b.wav", 60, 0.3, amp=0.4, stereo=True)
    lines = ["<global> ampeg_release=0.4"]
    for note in (48, 52, 55, 60, 64):
        for layer, (lo, hi) in enumerate(((1, 40), (41, 90), (91, 127)), 1):
            lines.append(f"<region> sample=n{note}_v{layer}.wav lokey={note - 1} hikey={note + 1} "
                         f"pitch_keycenter={note} lovel={lo} hivel={hi}")
    (src / "keys.sfz").write_text("\n".join(lines) + "\n")
    (src / "kit.sfz").write_text("<group> key=36 loop_mode=one_shot\n<region> sample=kick_a.wav pan=-100\n"
                                 "<region> sample=kick_b.wav\n")

    full = lib.render(lib.LocalSource(src), "keys.sfz", tmp_path / "full", name="Keys", log=lambda m: None)
    assert full["zones"] == 15
    flat = regions((tmp_path / "full" / "instrument.sfz").read_text())
    assert min(int(r["lokey"]) for r in flat) == 0 and max(int(r["hikey"]) for r in flat) == 127  # stretched
    assert "ampeg_release=0.4" in (tmp_path / "full" / "instrument.sfz").read_text()
    # The loudest layer was the loudest recording, and every file is FLAC at the source rate.
    peaks = {}
    for r in flat:
        x, rate = sf.read(str(tmp_path / "full" / r["sample"]))
        assert rate == SR
        peaks.setdefault(r["pitch_keycenter"], []).append((int(r["hivel"]), float(np.abs(x).max())))
    for layers in peaks.values():
        assert [p for _, p in sorted(layers)] == sorted(p for _, p in layers)

    thin = lib.render(lib.LocalSource(src), "keys.sfz", tmp_path / "thin", name="Keys",
                      thin=lib.Thin(layers=2, seconds=0.5, spacing=5), log=lambda m: None)
    flat = regions((tmp_path / "thin" / "instrument.sfz").read_text())
    centers = sorted({int(r["pitch_keycenter"]) for r in flat})
    assert centers == [48, 55, 60]  # 52 and 64 are within 5 semitones of a kept note
    assert sorted({(r["lovel"], r["hivel"]) for r in flat}) == [("1", "40"), ("41", "127")]
    keys = sorted((int(r["lokey"]), int(r["hikey"])) for r in flat if r["lovel"] == "1")
    assert keys[0][0] == 0 and keys[-1][1] == 127 and all(a[1] + 1 == b[0] for a, b in zip(keys, keys[1:]))
    x, _ = sf.read(str(tmp_path / "thin" / flat[0]["sample"]))
    assert len(x) <= int(0.5 * SR)
    assert thin["bytes"] < full["bytes"]

    kit = lib.render(lib.LocalSource(src), "kit.sfz", tmp_path / "kit", name="Kit", stretch=False, log=lambda m: None)
    flat = regions((tmp_path / "kit" / "instrument.sfz").read_text())
    assert kit["zones"] == 1 and len(flat) == 1
    assert flat[0]["lokey"] == flat[0]["hikey"] == "36" and flat[0]["loop_mode"] == "one_shot"
    x, _ = sf.read(str(tmp_path / "kit" / flat[0]["sample"]))
    # Two microphones in one recording: the hard-left one adds only to the left channel.
    assert x.shape[1] == 2 and np.abs(x[:, 0]).max() > np.abs(x[:, 1]).max() * 1.5


def test_library_lookup_prefers_the_full_render(tmp_path, monkeypatch):
    def fake(root: Path, id_: str, starter: bool) -> None:
        (root / id_).mkdir(parents=True)
        (root / id_ / "instrument.sfz").write_text("<region> sample=x.flac\n")
        (root / id_ / "instrument.json").write_text(json.dumps({"name": id_, "sfz": "instrument.sfz",
                                                                "starter": starter}))
    monkeypatch.setenv("SONG2DAW_LIBRARY", str(tmp_path / "lib"))
    monkeypatch.setenv("SONG2DAW_STARTER", str(tmp_path / "starter"))
    fake(tmp_path / "starter", "growlybass", True)
    fake(tmp_path / "starter", "muldjord-kit", True)
    assert lib.choose("bass").starter and lib.choose("drums").id == "muldjord-kit"
    assert lib.choose("piano") is None
    fake(tmp_path / "lib", "growlybass", False)
    got = lib.choose("bass")
    assert not got.starter and got.path == tmp_path / "lib" / "growlybass" / "instrument.sfz"
    assert lib.choose("bass", "muldjord-kit").id == "muldjord-kit"
    rows = {r["id"]: r for r in lib.describe()}
    assert rows["growlybass"]["installed"] == "full" and rows["muldjord-kit"]["installed"] == "starter"
    assert rows["swagbass"]["installed"] is None


def test_catalog_is_consistent():
    ids = [e.id for e in lib.CATALOG]
    assert len(ids) == len(set(ids))
    for part, id_ in lib.DEFAULTS.items():
        e = lib.BY_ID[id_]
        assert part in e.roles and e.starter, id_
    for e in lib.CATALOG:
        assert re.fullmatch(r"[0-9a-f]{40}", e.commit) and e.sfz.endswith(".sfz") and e.license


def test_old_env_names_still_work(monkeypatch, tmp_path):
    from song2daw import instruments as lib
    monkeypatch.delenv("SONG2DAW_LIBRARY", raising=False)
    monkeypatch.setenv("SUNO2DAW_LIBRARY", str(tmp_path / "old"))
    assert lib.library_dir() == tmp_path / "old"
    monkeypatch.setenv("SONG2DAW_LIBRARY", str(tmp_path / "new"))
    assert lib.library_dir() == tmp_path / "new"


@pytest.mark.parametrize("name,id_", [("___.sfz", None), ("tone.sfz", ".."), ("tone.sfz", "../other")])
def test_adding_an_instrument_cannot_replace_the_library(tmp_path, monkeypatch, name, id_):
    root = tmp_path / "data" / "instruments"
    (root / "kept").mkdir(parents=True)
    monkeypatch.setenv("SONG2DAW_LIBRARY", str(root))
    (tmp_path / name).write_text("<region> sample=a.wav")
    with pytest.raises(ValueError, match="can't name an instrument"):
        lib.add(tmp_path / name, id_, log=lambda m: None)
    assert (root / "kept").is_dir()


# -- downloading --------------------------------------------------------------------------------


def http_error(code: int, headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.invalid/x", code, "nope", email.message.Message(), None) if headers is None else urllib.error.HTTPError(
        "https://example.invalid/x", code, "nope", _headers(headers), None
    )


def _headers(pairs: dict[str, str]) -> email.message.Message:
    m = email.message.Message()
    for k, v in pairs.items():
        m[k] = v
    return m


def test_a_server_asking_us_to_wait_longer_is_obeyed_up_to_a_minute():
    # Longer than our own backoff: obeyed.
    assert lib.retry_after(http_error(503, {"Retry-After": "20"}), 0) == 20.0
    assert lib.retry_after(http_error(503, {"Retry-After": "600"}), 0) == 60.0
    # Shorter: ignored. This CDN sends "Retry-After: 0" with Backend.max_conn, which turned six
    # attempts into four seconds and ended a forty-minute build on one text file.
    assert 5.0 <= lib.retry_after(http_error(503, {"Retry-After": "0"}), 0) <= 7.5
    assert 10.0 <= lib.retry_after(http_error(503, {"Retry-After": "2"}), 1) <= 15.0
    # A date, or nonsense, is not a number of seconds: fall back to the usual wait.
    assert 5.0 <= lib.retry_after(http_error(503, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}), 0) <= 7.5


def test_a_saturated_backend_is_given_tens_of_seconds_not_one():
    # 503 Backend.max_conn is the far end asking for fewer connections; it does not clear in a
    # second, and the Linux installer died twice on a kit file while we asked again inside one.
    for attempt, low in enumerate([5.0, 10.0, 20.0, 40.0]):
        waits = {lib.retry_after(http_error(503), attempt) for _ in range(40)}
        assert all(low <= w <= min(low * 1.5, 60.0) for w in waits), (attempt, sorted(waits)[:3])
        assert len(waits) > 1, "every wait was identical, so nothing is spread out"
    # Six attempts of that is over two minutes of patience, and no single wait exceeds a minute.
    assert lib.retry_after(http_error(503), 5) == 60.0


def test_other_failures_keep_the_short_backoff():
    for attempt, low in enumerate([1.0, 2.0, 4.0, 8.0]):
        waits = {lib.retry_after(http_error(500), attempt) for _ in range(40)}
        assert all(low <= w < low * 1.5 for w in waits), (attempt, sorted(waits)[:3])
        assert len(waits) > 1, "every wait was identical, so nothing is spread out"
    # A plain OSError (a dropped connection) has no code at all.
    assert 1.0 <= lib.retry_after(OSError("connection reset"), 0) < 1.5


def test_a_busy_server_is_retried_after_a_wait_and_the_file_still_arrives(tmp_path, monkeypatch):
    calls, waited = [], []

    class Body:
        def __init__(self, data: bytes):
            self.data = data

        def read(self, n: int = -1) -> bytes:
            out, self.data = self.data[:n] if n and n > 0 else self.data, b"" if not n or n < 0 else self.data[n:]
            return out

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=None):
        calls.append(req.full_url)
        if len(calls) < 3:
            raise http_error(503, {"X-Note": "Backend.max_conn reached"})
        return Body(b"recording")

    monkeypatch.setattr(lib.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(lib.time, "sleep", lambda s: waited.append(s))
    # The shared hold has a test of its own; here we only care about this download's waits.
    monkeypatch.setattr(lib, "hold_everyone_back", lambda s: None)
    monkeypatch.setattr(lib, "wait_for_quiet", lambda: None)
    f = lib.Fetcher(lib.Entry(id="x", name="X", roles=("drums",), repo="o/r", commit="c", sfz="x.sfz", license="CC0", credit="nobody", homepage=""), tmp_path, log=lambda m: None)
    assert f.get("a/b.wav").read_bytes() == b"recording"
    assert len(calls) == 3, "it should have tried three times"
    # A 503 waits in tens of seconds now: 5 then 10, each with up to half as much again.
    assert [5.0 <= waited[0] < 7.5, 10.0 <= waited[1] < 15.0] == [True, True], waited
    assert not list(tmp_path.glob("**/*.part")), "the part file is renamed, not left behind"


def test_a_file_the_cdn_keeps_refusing_arrives_in_the_whole_repository(tmp_path, monkeypatch):
    # The real failure of 2026-12-25: one 3.5 KB text file refused six times over two and a half
    # minutes, from an address shared with every other build running that minute. Clones come from
    # another host without that limit, so the last resort is one request for the lot.
    import io
    import tarfile as tar

    archive = io.BytesIO()
    with tar.open(fileobj=archive, mode="w:gz") as t:
        for name, body in [("r-c/a/b.wav", b"recording"), ("r-c/unwanted.wav", b"not asked for"),
                           ("../escape.wav", b"climbing out")]:
            info = tar.TarInfo(name)
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
    whole = archive.getvalue()

    class Body(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    asked = []

    def urlopen(req, timeout=None):
        asked.append(req.full_url)
        if "codeload" in req.full_url:
            return Body(whole)
        raise http_error(503, {"X-Note": "Backend.max_conn reached"})

    monkeypatch.setattr(lib.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(lib.time, "sleep", lambda s: None)
    monkeypatch.setattr(lib, "hold_everyone_back", lambda s: None)
    monkeypatch.setattr(lib, "wait_for_quiet", lambda: None)
    said = []
    f = lib.Fetcher(lib.Entry(id="x", name="X", roles=("drums",), repo="o/r", commit="c", sfz="x.sfz", license="CC0", credit="nobody", homepage=""), tmp_path, log=said.append)
    assert f.get("a/b.wav").read_bytes() == b"recording"
    # Six attempts at the file itself first, and only then one request for the repository.
    assert len([u for u in asked if "raw.githubusercontent" in u]) == 6
    assert [u for u in asked if "codeload" in u] == ["https://codeload.github.com/o/r/tar.gz/c"]
    assert any("whole repository" in m for m in said)
    # A second refused file does not fetch the repository again.
    (tmp_path / "a" / "b.wav").unlink()
    f.get("a/b.wav")
    assert len([u for u in asked if "codeload" in u]) == 1
    # Only the file asked for is kept beside the cache, and nothing climbed out of the archive.
    assert not (tmp_path / "unwanted.wav").exists()
    assert not (tmp_path.parent / "escape.wav").exists()


def test_a_whole_repository_that_has_not_got_the_file_still_fails(tmp_path, monkeypatch):
    import io
    import tarfile as tar

    archive = io.BytesIO()
    with tar.open(fileobj=archive, mode="w:gz") as t:
        info = tar.TarInfo("r-c/something/else.wav")
        info.size = 4
        t.addfile(info, io.BytesIO(b"nope"))
    whole = archive.getvalue()

    class Body(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=None):
        if "codeload" in req.full_url:
            return Body(whole)
        raise http_error(503)

    monkeypatch.setattr(lib.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(lib.time, "sleep", lambda s: None)
    monkeypatch.setattr(lib, "hold_everyone_back", lambda s: None)
    monkeypatch.setattr(lib, "wait_for_quiet", lambda: None)
    f = lib.Fetcher(lib.Entry(id="x", name="X", roles=("drums",), repo="o/r", commit="c", sfz="x.sfz", license="CC0", credit="nobody", homepage=""), tmp_path, log=lambda m: None)
    with pytest.raises(RuntimeError, match="could not download"):
        f.get("a/b.wav")


def test_a_missing_file_fails_at_once_without_waiting(tmp_path, monkeypatch):
    waited = []
    monkeypatch.setattr(lib.urllib.request, "urlopen", lambda req, timeout=None: (_ for _ in ()).throw(http_error(404)))
    monkeypatch.setattr(lib.time, "sleep", lambda s: waited.append(s))
    f = lib.Fetcher(lib.Entry(id="x", name="X", roles=("drums",), repo="o/r", commit="c", sfz="x.sfz", license="CC0", credit="nobody", homepage=""), tmp_path, log=lambda m: None)
    with pytest.raises(RuntimeError, match="could not download"):
        f.get("a/missing.wav")
    assert waited == [], "a file that is not there will not appear if we wait"


def test_a_refused_connection_stops_every_download_not_just_the_one(monkeypatch):
    # Backend.max_conn is the far end saying this client has too many connections open, so the
    # thread that is refused holds the others back: waiting alone while the other downloads keep
    # going is what let the Linux installers die twice on 25 December.
    clock = [1000.0]
    monkeypatch.setattr(lib.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(lib.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(lib, "_quiet_until", 0.0)

    lib.hold_everyone_back(12.0)
    lib.wait_for_quiet()
    assert clock[0] >= 1012.0, "wait_for_quiet returned before the hold was over"

    # A hold already in force is never shortened by a smaller one.
    lib.hold_everyone_back(30.0)
    held_until = lib._quiet_until
    lib.hold_everyone_back(0.5)
    assert lib._quiet_until == held_until

    # With no hold in force nothing waits at all.
    monkeypatch.setattr(lib, "_quiet_until", 0.0)
    before = clock[0]
    lib.wait_for_quiet()
    assert clock[0] == before


def test_a_busy_server_holds_everyone_back_before_the_next_attempt(tmp_path, monkeypatch):
    held: list[float] = []
    calls: list[str] = []

    class Body:
        def __init__(self, data: bytes):
            self.data = data

        def read(self, n: int = -1) -> bytes:
            out, self.data = self.data[:n] if n and n > 0 else self.data, b"" if not n or n < 0 else self.data[n:]
            return out

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=None):
        calls.append(req.full_url)
        if len(calls) < 2:
            raise http_error(503)
        return Body(b"recording")

    monkeypatch.setattr(lib.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(lib.time, "sleep", lambda s: None)
    monkeypatch.setattr(lib, "hold_everyone_back", lambda s: held.append(s))
    monkeypatch.setattr(lib, "wait_for_quiet", lambda: None)
    f = lib.Fetcher(lib.Entry(id="x", name="X", roles=("drums",), repo="o/r", commit="c", sfz="x.sfz", license="CC0", credit="nobody", homepage=""), tmp_path, log=lambda m: None)
    assert f.get("a/b.wav").read_bytes() == b"recording"
    assert len(held) == 1 and 5.0 <= held[0] < 7.5, held
