"""Shell editing with backups and undo, against a stand-in for soundcraft-cli (no SoundCraft needed)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from song2daw import session as ss

# Opens the session (JSON), appends each --cmd to its "log", saves it back; a command "fail" exits 1.
FAKE_CLI = """
import json, sys
args = sys.argv[1:]
path = args[args.index("--in") + 1]
cmds = [args[i + 1] for i, a in enumerate(args) if a == "--cmd"]
if "fail" in cmds:
    print("command failed: fail")
    sys.exit(1)
data = json.load(open(path))
data["log"] += cmds
json.dump(data, open(path, "w"))
for c in cmds:
    print(c + ": ok")
"""


@pytest.fixture
def cli(tmp_path):
    p = tmp_path / "fake-soundcraft-cli"
    p.write_text(f"#!{sys.executable}\n{FAKE_CLI}")
    p.chmod(0o755)
    return str(p)


@pytest.fixture
def song(tmp_path):
    s = tmp_path / "song.scraft"
    s.write_text(json.dumps({"log": []}))
    return s


def log(song: Path) -> list[str]:
    return json.loads(song.read_text())["log"]


def test_undo_walks_back_one_edit_at_a_time(cli, song):
    for cmd in ["a", "b", "c"]:
        ss.edit(song, [cmd], cli)
    assert log(song) == ["a", "b", "c"]
    ss.undo(song)
    assert log(song) == ["a", "b"]
    ss.undo(song)
    assert log(song) == ["a"]
    ss.undo(song)
    assert log(song) == []
    with pytest.raises(RuntimeError, match="nothing to undo"):
        ss.undo(song)


def test_undo_restores_the_newest_backup_when_edits_share_a_second(cli, song, monkeypatch):
    # Within one second, and with the clock stepping backwards, as after an NTP correction.
    ticks = iter(range(5_000_000_900, 5_000_000_000, -100))
    monkeypatch.setattr(ss.time, "time_ns", lambda: next(ticks))
    monkeypatch.setattr(ss.time, "monotonic_ns", lambda: next(ticks))
    for cmd in ["a", "b", "c"]:
        ss.edit(song, [cmd], cli)
    ss.undo(song)
    assert log(song) == ["a", "b"]
    ss.undo(song)
    assert log(song) == ["a"]


def test_a_failed_edit_changes_nothing_and_adds_no_undo_step(cli, song):
    ss.edit(song, ["a"], cli)
    with pytest.raises(RuntimeError, match="command failed"):
        ss.edit(song, ["b", "fail"], cli)
    assert log(song) == ["a"]
    ss.undo(song)
    assert log(song) == []


def test_undo_finds_backups_made_before_the_rename(tmp_path):
    from song2daw import session as sess
    s = tmp_path / "song.scraft"
    s.write_text("{}")
    old = tmp_path / ".suno2daw-backups"
    old.mkdir()
    (old / "song-20260101-000000-000000000.scraft").write_text("{}")
    assert [p.parent.name for p in sess._backups(s)] == [".suno2daw-backups"]
    new = sess.backup(s)
    assert sess._backups(s)[-1] == new


def test_undo_leaves_other_sessions_in_the_folder_alone(tmp_path):
    song, other, odd = (tmp_path / f"{n}.scraft" for n in ("song", "song-v2", "song [final]"))
    for s in (song, other, odd):
        s.write_text(f"{s.stem} before")
        ss.backup(s)
        s.write_text(f"{s.stem} after")
    ss.undo(song)
    assert song.read_text() == "song before"
    with pytest.raises(RuntimeError, match="nothing to undo"):
        ss.undo(song)
    ss.undo(odd)
    assert odd.read_text() == "song [final] before"
    assert other.read_text() == "song-v2 after"
