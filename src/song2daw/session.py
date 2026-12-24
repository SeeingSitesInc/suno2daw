"""Shell-only session editing, for agents (and people) without an MCP client.

Each call runs ``soundcraft-cli`` once on a saved session: open, run commands, save back. SoundCraft's
undo history lives in its process, so every edit first copies the session to
``.song2daw-backups/`` beside it, and ``undo`` restores the newest copy.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

MAC_APP_CLI = "/Applications/SoundCraft.app/Contents/MacOS/soundcraft-cli"


def find_cli(explicit: str | None = None) -> str:
    """soundcraft-cli: the given path, $SOUNDCRAFT_CLI, PATH, then the copy inside SoundCraft.app."""
    candidates = [explicit, os.environ.get("SOUNDCRAFT_CLI"), shutil.which("soundcraft-cli"),
                  "/opt/song2daw/bin/soundcraft-cli", str(Path.home() / ".song2daw/bin/soundcraft-cli"),
                  MAC_APP_CLI, str(Path.home() / "Applications/SoundCraft.app/Contents/MacOS/soundcraft-cli")]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    raise RuntimeError("soundcraft-cli not found: install SoundCraft, put soundcraft-cli on PATH, "
                       "or set SOUNDCRAFT_CLI")


def _run(cli: str, args: list[str]) -> subprocess.CompletedProcess:
    env = {**os.environ, "SOUNDCRAFT_NO_PREFS": "1"}
    proc = subprocess.run([cli, *args], capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise RuntimeError((proc.stdout + proc.stderr).strip()[-3000:] or f"soundcraft-cli exited {proc.returncode}")
    return proc


def inspect(session: str | Path, cli: str | None = None, *, full: bool = False) -> dict:
    """The session's state. Without ``full``: a compact summary sized for an agent's context."""
    proc = _run(find_cli(cli), ["run", "--in", str(session), "--inspect", "--compact"])
    line = next(ln for ln in reversed(proc.stdout.splitlines()) if ln.startswith("{"))
    data = json.loads(line)
    if full:
        return data
    tracks = []
    for t in data.get("tracks", []):
        tracks.append({
            "name": t["name"], "kind": t["kind"], "instrument": t.get("instrument"),
            "volume_db": t.get("volume_db"), "mute": t.get("mute"), "solo": t.get("solo"),
            "inserts": [i.get("plugin", i) if isinstance(i, dict) else i for i in t.get("inserts", [])],
            "sends": t.get("sends", []),
            "clips": [{"id": c["id"], "name": c["name"], "start": c.get("start_time", c.get("start")),
                       "notes": c.get("notes")} for c in t.get("clips", [])],
        })
    return {"name": data.get("name"), "tempo": data.get("tempo"), "meter": data.get("meter"),
            "markers": data.get("markers"), "sample_rate": data.get("sample_rate"), "tracks": tracks}


def notes(session: str | Path, track: str, cli: str | None = None) -> list[dict]:
    """Every note of a track's MIDI clips (ticks, 480 per quarter note)."""
    summary = inspect(session, cli)
    t = next((t for t in summary["tracks"] if t["name"] == track), None)
    if t is None:
        raise ValueError(f"no track named {track!r}; tracks: {[x['name'] for x in summary['tracks']]}")
    cmds = [f"midi.notes={json.dumps({'clip': c['id']})}" for c in t["clips"] if c.get("notes") is not None]
    if not cmds:
        return []
    args = ["run", "--in", str(session)]
    for c in cmds:
        args += ["--cmd", c]
    proc = _run(find_cli(cli), args)
    out = []
    for clip, line in zip([c for c in t["clips"] if c.get("notes") is not None],
                          [ln for ln in proc.stdout.splitlines() if ln.startswith("midi.notes:")]):
        out.append({"clip": clip["id"], "result": json.loads(line.split(":", 1)[1])})
    return out


def _backups(session: Path) -> list[Path]:
    """This session's backups, oldest first (their names sort in the order they were made)."""
    # The date and time must follow the session's own name: "song-v2" has backups in the same folder.
    mine = re.compile(re.escape(session.stem) + r"-\d{8}-\d{6}(-\d+)*\.scraft")
    found = []
    for name in (".song2daw-backups", ".suno2daw-backups"):  # the second from before the rename
        folder = session.parent / name
        if folder.is_dir():
            found += [f for f in folder.iterdir() if mine.fullmatch(f.name)]
    return sorted(found, key=lambda p: p.name)


def backup(session: str | Path) -> Path:
    """Copy the session to ``.song2daw-backups/``, under a name that sorts after every earlier backup,
    so ``undo`` always restores the newest one, even for edits made within the same second."""
    session = Path(session)
    folder = session.parent / ".song2daw-backups"
    folder.mkdir(exist_ok=True)
    ns = time.time_ns()
    name = f"{session.stem}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(ns // 10**9))}-{ns % 10**9:09d}"
    earlier = _backups(session)
    if earlier and f"{name}.scraft" <= earlier[-1].name:
        # The clock went back, or stood still: number this one just after the newest backup.
        head, _, digits = earlier[-1].stem.rpartition("-")
        name = f"{head}-{int(digits) + 1:0{len(digits)}d}" if digits.isdigit() else f"{earlier[-1].stem}-1"
    dest = folder / f"{name}.scraft"
    shutil.copy2(session, dest)
    return dest


def edit(session: str | Path, commands: list[str], cli: str | None = None, *,
         bounce: str | Path | None = None) -> dict:
    """Run ``id={json}`` commands on the session and save it in place (after a backup). All or nothing:
    if any command fails, the session file is left untouched."""
    session = Path(session)
    saved = backup(session)
    args = ["run", "--in", str(session), "--in-place", "--save", str(session)]
    for c in commands:
        args += ["--cmd", c]
    if bounce:
        Path(bounce).parent.mkdir(parents=True, exist_ok=True)
        args += ["--bounce", str(bounce)]
    try:
        proc = _run(find_cli(cli), args)
    except RuntimeError:
        saved.unlink(missing_ok=True)  # nothing changed, so this backup is not an undo step
        raise
    results = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return {"session": str(session), "backup": str(saved), "results": results}


def undo(session: str | Path) -> Path:
    """Restore the newest backup (and remove it, so repeated undo walks further back)."""
    session = Path(session)
    backups = _backups(session)
    if not backups:
        raise RuntimeError("nothing to undo: no backups beside this session")
    newest = backups[-1]
    shutil.copy2(newest, session)
    newest.unlink()
    return newest


def bundle(session: str | Path, out: str | Path | None = None) -> dict:
    """Pack a session and its audio into one `.scraftz` file, the format SoundCraft's browser
    version opens (File > Open Session...) and saves.

    A bundle is a zip with stored (uncompressed) entries: the `.scraft` at the top level and each
    audio file at the relative path the session names, normally `Audio Files/<name>.wav`. Sources
    with absolute paths are copied in under `Audio Files/` and the session is rewritten to match.
    """
    import zipfile

    session = Path(session)
    data = json.loads(session.read_text(encoding="utf-8"))
    base = session.parent
    out = Path(out) if out else session.with_suffix(".scraftz")
    used: dict[str, Path] = {}
    missing: list[str] = []
    for src in data.get("sources", []):
        p = Path(src["path"])
        disk = p if p.is_absolute() else base / p
        if not disk.is_file():
            missing.append(src["path"])
            continue
        inner = p.as_posix() if not p.is_absolute() and ".." not in p.parts else f"Audio Files/{p.name}"
        stem, n = inner, 1
        while inner in used and used[inner] != disk.resolve():
            inner = f"{Path(stem).with_suffix('').as_posix()}_{n:02d}{p.suffix}"
            n += 1
        used[inner] = disk.resolve()
        src["path"] = inner
    if missing:
        raise FileNotFoundError(f"audio the session uses is missing: {', '.join(missing)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr(session.name, json.dumps(data, indent=1))
        for inner, disk in used.items():
            z.write(disk, inner)
    return {"bundle": str(out), "audio_files": len(used), "bytes": out.stat().st_size}
