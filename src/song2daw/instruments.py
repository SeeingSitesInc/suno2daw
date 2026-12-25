"""The instrument library: free sampled instruments, fetched and rendered into flat SFZ files.

Each catalog entry names an SFZ instrument in a public git repository, pinned to a commit. Getting
one downloads the instrument file, its includes and only the recordings that sound with the
controls at their defaults, then renders it (see :mod:`song2daw.sfz`): the regions that play
together (several microphones of one drum hit, say) are mixed into one recording, round robins
and keyswitched articulations other than the default are left out, and the result is written as a
flat SFZ with FLAC recordings. Any SFZ player reads it; WaveCraft's sampler loads it with
``mix.sampler_load_sfz``.

Two places hold instruments:

- the **library** (``song2daw instruments get``): full renders, in the user's data folder
  (``$SONG2DAW_LIBRARY`` to move it);
- the **starter set** shipped with the installers: the default instrument for each part, thinned
  (fewer velocity layers, shorter recordings) to keep the download small. It is found next to the
  bundled Python, or at ``$SONG2DAW_STARTER``.

A full render in the library wins over the starter copy of the same instrument.
"""

from __future__ import annotations

import atexit
import concurrent.futures as cf
import json
import os
import random
import re
import shutil
import struct
import sys
import tarfile
import threading
import time
import tempfile
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import sfz

FORMAT = 1  # instrument.json "format": bump when renders change shape
TARGET_RMS_DB = -20.0  # level of a rendered instrument's loudest layer (first second)


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    roles: tuple[str, ...]  # song2daw parts it suits: drums, bass, piano, guitar, other, vocals
    repo: str  # owner/name on GitHub
    commit: str
    sfz: str  # path of the instrument file in the repository
    license: str
    credit: str
    homepage: str
    # Starter-set render: how far to thin it (None: not in the starter set).
    starter: dict | None = None
    note: str = ""


_VSCO = ("sgossner/VSCO-2-CE", "6dd651d55dde97fd4028699be9d4481f26917891")
_VSCO_CREDIT = "Versilian Studios Chamber Orchestra 2 Community Edition, Versilian Studios LLC"


def _vsco(id_: str, name: str, file: str, roles: tuple[str, ...], starter: dict | None = None) -> Entry:
    return Entry(id_, name, roles, *_VSCO, file, "CC0-1.0", _VSCO_CREDIT,
                 "https://github.com/sgossner/VSCO-2-CE", starter)


CATALOG: tuple[Entry, ...] = (
    # -- the starter set: one per part --------------------------------------------------------
    Entry("muldjord-kit", "Muldjord Kit (rock drum kit)", ("drums",), "sfzinstruments/DrumGizmo.MuldjordKit",
          "fc165714974aa843125ce88597f341b31376e1d5", "DrumGizmo/MuldjordKit/Stereo/DrumGizmo MuldjordKit.sfz",
          "CC-BY-4.0", "MuldjordKit by Lars Muldjord (DrumGizmo); SFZ mapping by kinwie",
          "https://github.com/sfzinstruments/DrumGizmo.MuldjordKit",
          starter={"layers": 3, "seconds": 2.5}),
    Entry("growlybass", "Growlybass (electric bass)", ("bass",), "sfzinstruments/karoryfer.growlybass",
          "4f483268fc66b5a6d5781d421c0d11b8d08d3fc6", "growlybass_clean.sfz", "CC0-1.0", "Karoryfer Samples",
          "https://shop.karoryfer.com/pages/free-growlybass", starter={"layers": 2, "seconds": 3.0, "spacing": 3}),
    Entry("splendid-grand-piano", "Splendid Grand Piano", ("piano",), "sfzinstruments/SplendidGrandPiano",
          "1c595d827b7fd7f0be3134aaed0f90b3662a09cf", "Splendid Grand Piano.sfz", "Public domain",
          "AKAI; SFZ by kinwie and P. Eastman", "https://github.com/sfzinstruments/SplendidGrandPiano",
          starter={"layers": 2, "seconds": 5.0, "spacing": 3}),
    Entry("green-guitar", "Green electric guitar", ("guitar",), "sfzinstruments/karoryfer.black-and-green-guitars",
          "b3b3249d37dc977a1a297bd2dc053e6d9b6b805c", "Programs/04-green_twang.sfz", "CC0-1.0", "Karoryfer Samples",
          "https://karoryfer.com", starter={"layers": 2, "seconds": 3.0, "spacing": 3}),
    _vsco("violin-ensemble", "Violin section (sustain)", "ViolinEnsSusVib.sfz", ("other",),
          starter={"layers": 1, "seconds": 6.0}),
    Entry("ixox-flute", "Ixox Flute", ("vocals", "other"), "sfzinstruments/Ixox.Flute",
          "0cc54468bb0d2d9b32921958585caad65ba8df21", "Ixox Flute.sfz", "CC-BY-4.0",
          "Xavier Hosxe; SFZ by kinwie", "https://github.com/sfzinstruments/Ixox.Flute",
          starter={"layers": 1, "seconds": 4.0}),
    # -- more to download ---------------------------------------------------------------------
    Entry("drs-kit", "DRS Kit (drum kit)", ("drums",), "sfzinstruments/DrumGizmo.DRSKit",
          "b01448990a31f722542f1812e56159a97a6a2a82", "DrumGizmo/DRSKit/Stereo/DrumGizmo DRSKit.sfz",
          "CC-BY-4.0", "DRSKit by the DrumGizmo team; SFZ mapping by kinwie",
          "https://github.com/sfzinstruments/DrumGizmo.DRSKit"),
    Entry("swagbass", "Swagbass (electric bass)", ("bass",), "sfzinstruments/karoryfer.swagbass",
          "9d10fcae71af1975988ddecd5af1c95d372c7355", "swagbass_clean.sfz", "CC0-1.0", "Karoryfer Samples",
          "https://shop.karoryfer.com/pages/free-swagbass"),
    Entry("black-guitar", "Black electric guitar", ("guitar",), "sfzinstruments/karoryfer.black-and-green-guitars",
          "b3b3249d37dc977a1a297bd2dc053e6d9b6b805c", "Programs/07-black_twang.sfz", "CC0-1.0", "Karoryfer Samples",
          "https://karoryfer.com"),
    Entry("wurlitzer", "Wurlitzer EP200 (electric piano)", ("piano",), "sfzinstruments/GregSullivan.E-Pianos",
          "8c3e581acda3594b553948ff0222d4f84a698376", "Wurlitzer EP200/Wurlitzer EP200.sfz", "CC-BY-3.0",
          "Greg Sullivan", "https://github.com/sfzinstruments/GregSullivan.E-Pianos"),
    Entry("cp80", "Yamaha CP80 (electric grand)", ("piano",), "sfzinstruments/GregSullivan.E-Pianos",
          "8c3e581acda3594b553948ff0222d4f84a698376", "CP80/CP80.sfz", "CC-BY-3.0",
          "Greg Sullivan", "https://github.com/sfzinstruments/GregSullivan.E-Pianos"),
    Entry("pianet", "Hohner Pianet T (electric piano)", ("piano",), "sfzinstruments/GregSullivan.E-Pianos",
          "8c3e581acda3594b553948ff0222d4f84a698376", "Pianet T/Pianet T.sfz", "CC-BY-3.0",
          "Greg Sullivan", "https://github.com/sfzinstruments/GregSullivan.E-Pianos"),
    Entry("alto-sax", "Alto saxophone", ("vocals", "other"), "sfzinstruments/MTG.SoloSax",
          "b494d256549b3d088fdec176ce82867f8a1f58b2", "MTG Solo Saxophones/MTG Alto Sax.sfz", "CC-BY-4.0",
          "Music Technology Group, Universitat Pompeu Fabra", "https://github.com/sfzinstruments/MTG.SoloSax"),
    Entry("tenor-sax", "Tenor saxophone", ("vocals", "other"), "sfzinstruments/MTG.SoloSax",
          "b494d256549b3d088fdec176ce82867f8a1f58b2", "MTG Solo Saxophones/MTG Tenor Sax.sfz", "CC-BY-4.0",
          "Music Technology Group, Universitat Pompeu Fabra", "https://github.com/sfzinstruments/MTG.SoloSax"),
    _vsco("upright-piano", "Upright piano", "UprightPiano.sfz", ("piano",)),
    _vsco("organ", "Pipe organ", "OrganLoud.sfz", ("piano", "other")),
    _vsco("harp", "Concert harp", "Harp.sfz", ("guitar", "other")),
    _vsco("violin-ensemble-pizz", "Violin section (pizzicato)", "ViolinEnsPizz.sfz", ("other",)),
    _vsco("viola-ensemble", "Viola section (sustain)", "ViolaEnsSusVib.sfz", ("other",)),
    _vsco("cello-ensemble", "Cello section (sustain)", "CelloEnsSusVib.sfz", ("other", "bass")),
    _vsco("solo-violin", "Solo violin", "SViolinVib.sfz", ("vocals", "other")),
    _vsco("contrabass-pizz", "Upright bass (pizzicato)", "ContrabassPizz.sfz", ("bass",)),
    _vsco("flute", "Flute (vibrato)", "FluteSusVib.sfz", ("vocals", "other")),
    _vsco("oboe", "Oboe (vibrato)", "OboeSusVib.sfz", ("vocals", "other")),
    _vsco("clarinet", "Clarinet", "ClarinetSus.sfz", ("vocals", "other")),
    _vsco("bassoon", "Bassoon", "BassoonSus.sfz", ("bass", "other")),
    _vsco("trumpet", "Trumpet", "TrumpetSus.sfz", ("vocals", "other")),
    _vsco("french-horn", "French horn", "FHornSus.sfz", ("other",)),
    _vsco("trombone", "Trombone", "TromboneSus.sfz", ("other", "bass")),
    _vsco("tuba", "Tuba", "TubaSus.sfz", ("bass",)),
    _vsco("marimba", "Marimba", "Marimba.sfz", ("piano", "other")),
    _vsco("xylophone", "Xylophone", "Xylophone.sfz", ("other",)),
    _vsco("glockenspiel", "Glockenspiel", "Glockenspiel.sfz", ("other",)),
    _vsco("tubular-bells", "Tubular bells", "TubularBells.sfz", ("other",)),
    _vsco("timpani", "Timpani", "Timpani.sfz", ("drums",)),
    _vsco("orchestral-percussion", "Orchestral percussion (GM map)", "GM-StylePerc.sfz", ("drums",)),
)

BY_ID = {e.id: e for e in CATALOG}

# The instrument each part gets when the user picks none: the starter set.
DEFAULTS = {"drums": "muldjord-kit", "bass": "growlybass", "piano": "splendid-grand-piano",
            "guitar": "green-guitar", "other": "violin-ensemble", "vocals": "ixox-flute"}


# -- where instruments live -------------------------------------------------------------------


def env(name: str) -> str | None:
    """``$SONG2DAW_<name>``, or the ``$SUNO2DAW_<name>`` it was called before the rename."""
    return os.environ.get(f"SONG2DAW_{name}") or os.environ.get(f"SUNO2DAW_{name}") or None


def _data_root(app: str) -> Path:
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library/Application Support" / app
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", home / "AppData/Local")) / app
    return Path(os.environ.get("XDG_DATA_HOME", home / ".local/share")) / app


def library_dir() -> Path:
    if env("LIBRARY"):
        return Path(env("LIBRARY")).expanduser()
    new = _data_root("song2daw") / "instruments"
    old = _data_root("suno2daw") / "instruments"  # instruments installed before the rename
    return old if old.is_dir() and not new.exists() else new


def starter_dirs() -> list[Path]:
    """Where a bundled starter set may be: $SONG2DAW_STARTER, then next to the bundled Python."""
    out = []
    if env("STARTER"):
        out.append(Path(env("STARTER")).expanduser())
    prefix = Path(sys.prefix).resolve()
    out += [prefix.parent / "instruments", prefix / "instruments", prefix.parent.parent / "instruments"]
    return out


@dataclass
class Installed:
    id: str
    path: Path  # the flat .sfz
    meta: dict
    starter: bool


def _installed_in(folder: Path, id_: str) -> Installed | None:
    meta_path = folder / id_ / "instrument.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    sfz_path = folder / id_ / meta.get("sfz", f"{id_}.sfz")
    if not sfz_path.is_file():
        return None
    return Installed(id_, sfz_path, meta, bool(meta.get("starter")))


def find(id_: str) -> Installed | None:
    """The best installed copy of an instrument: the library's full render, else the starter copy."""
    found = _installed_in(library_dir(), id_)
    if found:
        return found
    for d in starter_dirs():
        found = _installed_in(d, id_)
        if found:
            return found
    return None


def installed() -> dict[str, Installed]:
    out: dict[str, Installed] = {}
    for d in [*reversed(starter_dirs()), library_dir()]:
        if not d.is_dir():
            continue
        for sub in sorted(d.iterdir()):
            got = _installed_in(d, sub.name)
            if got:
                out[sub.name] = got
    return out


def choose(part: str, override: str | None = None) -> Installed | None:
    """The instrument for a part (``drums``, ``bass``...): the override or the default, if installed."""
    want = override or DEFAULTS.get(part.split(":")[0])
    return find(want) if want else None


# -- fetching -----------------------------------------------------------------------------------


def raw_url(entry: Entry, path: str) -> str:
    return f"https://raw.githubusercontent.com/{entry.repo}/{entry.commit}/{urllib.parse.quote(path)}"


def archive_url(entry: Entry) -> str:
    """The whole repository, as one file, from the host GitHub serves clones from."""
    return f"https://codeload.github.com/{entry.repo}/tar.gz/{entry.commit}"



def retry_after(err: OSError, attempt: int) -> float:
    """How long to wait before asking again, in seconds.

    A kit is thousands of small recordings fetched a few at a time, so the far end answers 503
    ``Backend.max_conn reached`` under the load we are making ourselves - as it did three times on
    2026-12-25. ``Backend.max_conn`` is the far end asking for fewer connections, and it does not
    clear in a second, so a 503 waits in tens of seconds - 5, 10, 20, 40 - while everything else
    keeps a short 1, 2, 4, 8. Each wait carries up to half as much again, so parallel downloads do
    not all come back at once, and none exceeds a minute.

    ``Retry-After`` is obeyed when the server sends a longer wait than that, and ignored when it
    sends a shorter one: the CDN's 503 for this carried ``Retry-After: 0``, which turned six
    attempts into four seconds and ended a forty-minute build on one 11 KB text file.
    """
    base = 5.0 if getattr(err, "code", None) == 503 else 1.0
    backoff = min(base * float(2**attempt) * (1.0 + random.random() / 2), 60.0)
    headers = getattr(err, "headers", None)
    asked = headers.get("Retry-After") if headers is not None else None
    try:
        if asked is not None:
            return min(max(float(asked), backoff), 60.0)
    except (TypeError, ValueError):
        pass
    return backoff


# -- not all at once ----------------------------------------------------------------------------
#
# "HTTP Error 503: Backend.max_conn reached" is not a rate limit that time cures: it is the far end
# saying this client has too many connections open. Waiting in one thread while the other seven keep
# downloading changes nothing, which is why a longer backoff alone still lost the Linux builds on
# 25 December. So the first thread to be refused stops all of them for a while.

_quiet_until = 0.0
_quiet_lock = threading.Lock()


def hold_everyone_back(seconds: float) -> None:
    """Stop every download for ``seconds``, because the far end asked for fewer connections."""
    global _quiet_until
    with _quiet_lock:
        _quiet_until = max(_quiet_until, time.monotonic() + seconds)


def wait_for_quiet() -> None:
    """Block while a hold is in force, so the connections really do go away."""
    while True:
        with _quiet_lock:
            left = _quiet_until - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(left, 2.0))


class Fetcher:
    """Reads repository files over HTTPS, caching them under ``cache``."""

    def __init__(self, entry: Entry, cache: Path, log: Callable[[str], None] = print):
        self.entry, self.cache, self.log = entry, cache, log
        self._unpacked: Path | None = None
        self._unpack_lock = threading.Lock()

    def whole_repo(self) -> Path:
        """Fetch the whole repository in one request, unpacked in a temporary directory.

        A kit is thousands of files, and GitHub's file host answers 503 ``Backend.max_conn
        reached`` when too many connections come from one place - on a hosted build runner that
        place is shared with everyone else building that minute, so waiting does not always clear
        it: on 2026-12-25 one 3.5 KB text file was refused six times over two and a half minutes
        and ended a forty-minute build. Clones come from a different host with no such limit, so
        when patience runs out we ask that one for everything at once. The copy is temporary and
        separate from the cache, so only the files actually wanted are kept and the installer the
        build is staging does not grow.
        """
        with self._unpack_lock:
            if self._unpacked is not None:
                return self._unpacked
            work = Path(tempfile.mkdtemp(prefix="song2daw-repo-"))
            atexit.register(shutil.rmtree, work, True)
            tar = work / "repo.tar.gz"
            self.log(f"  asking {self.entry.repo} for the whole repository in one request instead")
            req = urllib.request.Request(archive_url(self.entry), headers={"User-Agent": "song2daw"})
            for attempt in range(4):
                try:
                    with urllib.request.urlopen(req, timeout=600) as r, open(tar, "wb") as f:
                        shutil.copyfileobj(r, f, 1 << 20)
                    break
                except OSError as e:
                    if attempt == 3:
                        raise RuntimeError(f"could not download {self.entry.repo}: {e}") from e
                    wait = retry_after(e, attempt)
                    self.log(f"  the whole repository: {e}; waiting {wait:.0f}s")
                    time.sleep(wait)
            out = work / "files"
            with tarfile.open(tar, "r:gz") as f:
                for member in f:
                    if not member.isfile():
                        continue
                    # The archive holds one top directory, <repo>-<commit>; paths below it are the
                    # repository's own. Anything climbing out of it is not a file we asked for.
                    parts = Path(member.name).parts[1:]
                    if not parts or ".." in parts or Path(member.name).is_absolute():
                        continue
                    dest = out.joinpath(*parts)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    source = f.extractfile(member)
                    if source is None:
                        continue
                    with source, open(dest, "wb") as handle:
                        shutil.copyfileobj(source, handle, 1 << 20)
            tar.unlink()
            self._unpacked = out
            return out

    def local(self, path: str) -> Path:
        return self.cache / path

    def get(self, path: str) -> Path:
        dest = self.local(path)
        if dest.is_file():
            return dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(raw_url(self.entry, path), headers={"User-Agent": "song2daw"})
        tmp = dest.with_name(dest.name + ".part")
        # Six attempts, because a saturated backend can refuse four inside half a minute.
        for attempt in range(6):
            try:
                wait_for_quiet()
                with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
                break
            except OSError as e:
                if getattr(e, "code", None) == 404:
                    raise RuntimeError(f"could not download {path} from {self.entry.repo}: {e}") from e
                if attempt == 5:
                    source = self.whole_repo() / path
                    if not source.is_file():
                        raise RuntimeError(f"could not download {path} from {self.entry.repo}: {e}") from e
                    shutil.copyfile(source, tmp)
                    break
                wait = retry_after(e, attempt)
                if getattr(e, "code", None) == 503:
                    hold_everyone_back(wait)
                # Say so: a silent retry made a one-file failure look instant in the build log.
                self.log(f"  {path}: {e}; waiting {wait:.0f}s, then attempt {attempt + 2} of 6")
                time.sleep(wait)
        tmp.replace(dest)
        return dest

    def text(self, path: str) -> str:
        return self.get(path).read_bytes().decode("utf-8", "replace")

    def get_all(self, paths: list[str]) -> None:
        todo = [p for p in paths if not self.local(p).is_file()]
        if not todo:
            return
        self.log(f"  downloading {len(todo)} recordings")
        # Four at a time, not eight: the kits that failed were being fetched as fast as one client
        # is allowed to, and a refused connection costs far more than the extra minute.
        with cf.ThreadPoolExecutor(4) as pool:
            for _ in pool.map(self.get, todo):
                pass


class LocalSource:
    """An SFZ instrument already on disk (``song2daw instruments add``)."""

    def __init__(self, root: Path):
        self.cache = root

    def local(self, path: str) -> Path:
        return self.cache / path

    def text(self, path: str) -> str:
        return self.local(path).read_bytes().decode("utf-8", "replace")

    def get_all(self, paths: list[str]) -> None:
        missing = [p for p in paths if not self.local(p).is_file()]
        if missing:
            raise RuntimeError(f"{len(missing)} recordings are missing, first: {missing[0]}")


# -- rendering ----------------------------------------------------------------------------------


def _wav_loop(path: Path) -> tuple[int, int] | None:
    """The first sustain loop in a WAV file's ``smpl`` chunk, as (start, end) frames."""
    if path.suffix.lower() != ".wav":
        return None
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                return None
            while True:
                hdr = f.read(8)
                if len(hdr) < 8:
                    return None
                cid, size = hdr[:4], struct.unpack("<I", hdr[4:])[0]
                if cid == b"smpl":
                    data = f.read(size)
                    if len(data) < 36 or struct.unpack("<I", data[28:32])[0] < 1 or len(data) < 60:
                        return None
                    start, end = struct.unpack("<II", data[44:52])
                    return (start, end) if end > start else None
                f.seek(size + (size & 1), 1)
    except OSError:
        return None


@dataclass
class Thin:
    layers: int | None = None  # keep at most this many velocity layers per key range
    seconds: float | None = None  # cut recordings (that do not loop) after this long
    spacing: int | None = None  # keep sampled notes at least this many semitones apart


def _pick_layers(groups: list[tuple], n: int) -> list[tuple]:
    """Keep ``n`` velocity layers of one key range, spread evenly, ranges widened to meet."""
    groups = sorted(groups, key=lambda g: g[0][3])  # by lovel
    if n >= len(groups):
        keep = groups
    else:
        idx = sorted({round(i * (len(groups) - 1) / max(n - 1, 1)) for i in range(n)}) if n > 1 else [len(groups) - 1]
        if n == 1:
            # one layer: the loudest-but-one if there are several (a full but not harsh sound)
            idx = [max(0, len(groups) - 2) if len(groups) > 2 else len(groups) - 1]
        keep = [groups[i] for i in idx]
    out = []
    for i, (k, zones) in enumerate(keep):
        lo = 1 if i == 0 else out[-1][0][4] + 1
        hi = 127 if i == len(keep) - 1 else k[4]
        out.append(((k[0], k[1], k[2], lo, hi, *k[5:]), zones))
    return out


def _pick_keys(columns: dict[tuple, list], spacing: int) -> dict[tuple, list]:
    """Keep sampled notes at least ``spacing`` semitones apart; the rest's keys go to the nearest kept."""
    ordered = sorted(columns, key=lambda c: c[2])
    kept: list[tuple] = []
    for c in ordered:
        if not kept or c[2] - kept[-1][2] >= spacing:
            kept.append(c)
    out: dict[tuple, list] = {}
    for i, c in enumerate(kept):
        lo = ordered[0][0] if i == 0 else (kept[i - 1][2] + c[2]) // 2 + 1
        hi = ordered[-1][1] if i == len(kept) - 1 else (c[2] + kept[i + 1][2]) // 2
        out[(lo, hi, c[2])] = columns[c]
    return out


def render(source, sfz_path: str, out: Path, *, name: str, thin: Thin | None = None, stretch: bool = True,
           log: Callable[[str], None] = print, meta: dict | None = None) -> dict:
    """Render ``sfz_path`` (read through ``source``) into ``out``: a flat SFZ plus FLAC recordings."""
    import numpy as np
    import soundfile as sf

    thin = thin or Thin()
    base = str(Path(sfz_path).parent).replace("\\", "/")
    base = "" if base == "." else base + "/"

    def norm(p: str) -> str:
        parts: list[str] = []
        for seg in (base + p).split("/"):
            if seg in ("", "."):
                continue
            if seg == "..":
                if parts:
                    parts.pop()
                continue
            parts.append(seg)
        return "/".join(parts)

    inst = sfz.read(Path(sfz_path).name, lambda p: source.text(norm(p)))
    if not inst.zones:
        raise RuntimeError(f"{sfz_path}: no region sounds with the default controls ({inst.skipped})")

    # Regions that start together on the same keys and velocities sound as one: group them.
    groups: dict[tuple, list[sfz.Zone]] = {}
    for z in inst.zones:
        k = (z.lokey, z.hikey, z.center, z.lovel, z.hivel, round(z.tune, 2), z.keytrack == 0)
        groups.setdefault(k, []).append(z)

    # Thin: velocity layers per key range, then sampled notes.
    by_keys: dict[tuple, list] = {}
    for k, zs in groups.items():
        by_keys.setdefault((k[0], k[1], k[2]), []).append((k, zs))
    if thin.layers:
        by_keys = {c: _pick_layers(v, thin.layers) for c, v in by_keys.items()}
    if thin.spacing and len(by_keys) > 1 and not any(k[6] for v in by_keys.values() for k, _ in v):
        # Only for pitched instruments whose layers all share the key ranges.
        picked = _pick_keys(by_keys, thin.spacing)
        by_keys = {c: [((c[0], c[1], c[2], *k[3:]), zs) for k, zs in v] for c, v in picked.items()}
    final = [kz for v in by_keys.values() for kz in v]
    if stretch and final and not any(k[6] for k, _ in final):
        # Notes beyond the sampled range play the nearest recording, transposed, not silence.
        lo, hi = min(k[0] for k, _ in final), max(k[1] for k, _ in final)
        final = [((0 if k[0] == lo else k[0], 127 if k[1] == hi else k[1], *k[2:]), zs) for k, zs in final]

    needed = sorted({norm(z.sample) for _, zs in final for z in zs})
    log(f"  {len(inst.zones)} regions sound by default; rendering {len(final)} zones from {len(needed)} recordings")
    source.get_all(needed)

    out.mkdir(parents=True, exist_ok=True)
    (out / "samples").mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="render-", dir=out))
    rendered: list[tuple[tuple, str, dict]] = []
    peak, rate = 0.0, None
    levels: list[float] = []  # RMS of the first second of each top-velocity zone
    cache: dict[str, tuple] = {}
    try:
        for n, (k, zs) in enumerate(sorted(final, key=lambda kz: (kz[0][2], kz[0][3]))):
            mix = None
            loop = None
            for z in zs:
                path = norm(z.sample)
                if path not in cache:
                    if len(cache) > 64:
                        cache.clear()
                    data, sr = sf.read(str(source.local(path)), dtype="float32", always_2d=True)
                    cache[path] = (data, sr, _wav_loop(source.local(path)))
                data, sr, file_loop = cache[path]
                if rate is None:
                    rate = sr
                seg = data[z.offset: (z.end + 1) if z.end is not None else None]
                if sr != rate:
                    from scipy.signal import resample_poly
                    from math import gcd
                    g = gcd(int(sr), int(rate))
                    seg = resample_poly(seg, int(rate) // g, int(sr) // g, axis=0).astype("float32")
                st = np.repeat(seg[:, :1], 2, axis=1) if seg.shape[1] == 1 else seg[:, :2].copy()
                # Pan as a balance law: -1 keeps only left, 1 only right.
                st[:, 0] *= z.gain * min(1.0, 1.0 - z.pan)
                st[:, 1] *= z.gain * min(1.0, 1.0 + z.pan)
                if mix is None:
                    mix = st
                else:
                    if len(st) > len(mix):
                        mix = np.pad(mix, ((0, len(st) - len(mix)), (0, 0)))
                    mix[: len(st)] += st
                if len(zs) == 1:
                    # No loop_mode: the recording's own loop, if it has one (as players do).
                    ls, le, mode = z.loop_start, z.loop_end, z.loop_mode
                    if (ls is None or le is None) and file_loop and mode in ("", "loop_continuous", "loop_sustain"):
                        ls, le = file_loop
                        mode = mode or "loop_continuous"
                    if mode in ("loop_continuous", "loop_sustain") and ls is not None and le is not None and le > ls:
                        # In frames of the rendered file, which may have been resampled.
                        loop = (*(round(max(0, x - z.offset) * rate / sr) for x in (ls, le)), mode)
            if mix is None:
                continue
            # Cut: the loop's end, else the time limit; then trailing silence.
            stop = full = len(mix)
            if loop:
                stop = min(stop, loop[1] + 1)
            elif thin.seconds:
                stop = min(stop, int(thin.seconds * rate))
            loud = np.nonzero(np.max(np.abs(mix[:stop]), axis=1) > 10 ** (-72 / 20))[0]
            if not loop:
                stop = min(stop, (int(loud[-1]) + 1) if len(loud) else 1)
            mix = mix[:stop]
            if not loop and stop < full and len(mix) > 64:
                fade = min(len(mix) // 4, int(0.05 * rate))
                mix[-fade:] *= np.linspace(1.0, 0.0, fade, dtype="float32")[:, None]
            peak = max(peak, float(np.max(np.abs(mix))) if len(mix) else 0.0)
            if k[4] == 127 and len(mix):
                levels.append(float(np.sqrt(np.mean(mix[: int(rate)] ** 2))))
            name_ = f"k{k[2]:03d}_v{k[4]:03d}_{n:04d}.flac"
            np.save(tmp / (name_ + ".npy"), mix)
            one_shot = all(z.loop_mode == "one_shot" for z in zs)
            env = zs[0].envelope
            rendered.append((k, name_, {"loop": loop, "one_shot": one_shot, "env": env}))
        if not rendered:
            raise RuntimeError(f"{sfz_path}: nothing to render")
        # One gain for the whole instrument (its own dynamics stay): the loudest layer at about
        # -20 dBFS RMS, so instruments sit at similar levels, without letting a peak pass -1 dBFS.
        scale = (10 ** (-1 / 20)) / peak if peak > 0 else 1.0
        if levels and float(np.median(levels)) > 0:
            scale = min(scale, 10 ** (TARGET_RMS_DB / 20) / float(np.median(levels)))
        old = out / "samples"
        for _, name_, _ in rendered:
            mix = np.load(tmp / (name_ + ".npy")) * scale
            sf.write(str(old / name_), np.clip(mix, -1, 1), int(rate), format="FLAC", subtype="PCM_16")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    env = next((r[2]["env"] for r in rendered if r[2]["env"]), {})
    lines = [f"// {name}: rendered by song2daw (controls at their defaults)",
             "// " + (meta or {}).get("credit", ""), "<global>"]
    lines += [f"{k}={v:g}" for k, v in env.items()]
    for k, file, info in rendered:
        keys = range(k[0], k[1] + 1) if k[6] and k[1] > k[0] else [None]
        for key in keys:
            lo, hi, center = (k[0], k[1], k[2]) if key is None else (key, key, key)
            op = [f"sample=samples/{file}", f"lokey={lo}", f"hikey={hi}", f"pitch_keycenter={center}",
                  f"lovel={k[3]}", f"hivel={k[4]}"]
            if k[5]:
                op.append(f"tune={k[5]:g}")
            if info["loop"]:
                op += [f"loop_mode={info['loop'][2]}", f"loop_start={info['loop'][0]}", f"loop_end={info['loop'][1]}"]
            elif info["one_shot"]:
                op.append("loop_mode=one_shot")
            lines.append("<region> " + " ".join(op))
    sfz_name = "instrument.sfz"
    (out / sfz_name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    size = sum(f.stat().st_size for f in (out / "samples").iterdir())
    info = {"format": FORMAT, "name": name, "sfz": sfz_name, "zones": len(rendered), "recordings": len(needed),
            "bytes": size, "sample_rate": rate, "skipped": inst.skipped,
            "thin": {k: v for k, v in asdict(thin).items() if v is not None}, **(meta or {})}
    (out / "instrument.json").write_text(json.dumps(info, indent=2) + "\n")
    return info


def entry_meta(e: Entry) -> dict:
    return {"id": e.id, "license": e.license, "credit": e.credit, "homepage": e.homepage,
            "source": f"https://github.com/{e.repo}/tree/{e.commit}", "roles": list(e.roles)}


def get(id_: str, *, dest: Path | None = None, starter: bool = False, keep_cache: bool = False,
        log: Callable[[str], None] = print) -> dict:
    """Download and render one catalog instrument into the library (or ``dest``)."""
    e = BY_ID.get(id_)
    if e is None:
        raise KeyError(f"no instrument {id_!r}: see `song2daw instruments list`")
    root = dest or library_dir()
    out = root / e.id
    cache = root / ".cache" / e.repo.replace("/", "__") / e.commit
    thin = Thin(**e.starter) if starter and e.starter else Thin()
    log(f"{e.name} ({e.license})")
    work = root / f".{e.id}.new"
    shutil.rmtree(work, ignore_errors=True)
    meta = {**entry_meta(e), "starter": bool(starter)}
    info = render(Fetcher(e, cache, log), e.sfz, work, name=e.name, thin=thin, stretch="drums" not in e.roles,
                  log=log, meta=meta)
    shutil.rmtree(out, ignore_errors=True)
    work.replace(out)
    if not keep_cache:
        shutil.rmtree(cache, ignore_errors=True)
    _write_credits(root)
    log(f"  {info['zones']} zones, {info['bytes'] / 1e6:.1f} MB -> {out}")
    return info


def add(sfz_file: Path, id_: str | None = None, *, name: str | None = None, dest: Path | None = None,
        log: Callable[[str], None] = print) -> dict:
    """Render an SFZ instrument you already have into the library, under ``id_``."""
    sfz_file = Path(sfz_file).resolve()
    id_ = id_ or "".join(ch if ch.isalnum() else "-" for ch in sfz_file.stem.lower()).strip("-")
    if not re.fullmatch(r"\w[\w.-]*", id_):  # it becomes a folder name, and that folder is replaced
        raise ValueError(f"{id_!r} can't name an instrument: use letters, digits and dashes (--id my-bass)")
    root = dest or library_dir()
    work = root / f".{id_}.new"
    shutil.rmtree(work, ignore_errors=True)
    meta = {"id": id_, "license": "see the original", "credit": str(sfz_file), "homepage": "", "source": str(sfz_file),
            "roles": [], "starter": False}
    info = render(LocalSource(sfz_file.parent), sfz_file.name, work, name=name or sfz_file.stem, log=log, meta=meta)
    shutil.rmtree(root / id_, ignore_errors=True)
    work.replace(root / id_)
    _write_credits(root)
    return info


def build_starter(dest: Path, *, log: Callable[[str], None] = print) -> list[dict]:
    """Render the starter set into ``dest`` (the installers ship it as ``instruments/``)."""
    dest.mkdir(parents=True, exist_ok=True)
    return [get(e.id, dest=dest, starter=True, log=log) for e in CATALOG if e.starter]


def _write_credits(root: Path) -> None:
    lines = ["# Instruments", "",
             "Rendered by song2daw from these free sample libraries. Keep this file with music",
             "you distribute that uses a CC-BY instrument: the license asks for the credit.", ""]
    for sub in sorted(root.iterdir()) if root.is_dir() else []:
        got = _installed_in(root, sub.name)
        if got:
            m = got.meta
            lines.append(f"- **{m.get('name', sub.name)}** — {m.get('credit', '')}. License: {m.get('license', '?')}. "
                         f"Source: {m.get('source', '')}")
    (root / "CREDITS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def remove(id_: str) -> bool:
    out = library_dir() / id_
    if not (out / "instrument.json").is_file():
        return False
    shutil.rmtree(out)
    _write_credits(library_dir())
    return True


def describe() -> list[dict]:
    have = installed()
    rows = []
    for e in CATALOG:
        got = have.get(e.id)
        rows.append({"id": e.id, "name": e.name, "parts": list(e.roles), "license": e.license,
                     "default_for": [p for p, i in DEFAULTS.items() if i == e.id],
                     "installed": None if not got else ("starter" if got.starter else "full"),
                     "path": str(got.path) if got else None})
    for id_, got in have.items():
        if id_ not in BY_ID:
            rows.append({"id": id_, "name": got.meta.get("name", id_), "parts": [], "license": got.meta.get("license"),
                         "default_for": [], "installed": "added", "path": str(got.path)})
    return rows
