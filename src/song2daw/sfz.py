"""Read an SFZ instrument as it plays with its controls at their defaults.

Sample libraries use much more of SFZ than WaveCraft's sampler reads: controllers that mix
microphones, random and sequential round robins, keyswitches, hi-hat pedal ranges, ``#define``
variables and ``#include`` files. This module works out which regions sound, and how loud and
where, when every control sits at its default; :mod:`song2daw.instruments` then mixes those
regions into a flat instrument (one recording per key and velocity range) that any SFZ player,
WaveCraft's sampler included, plays the same way.

What is evaluated:

- ``#define $name value`` (substituted everywhere, opcode names included) and ``#include "file"``
  (relative to the instrument file's folder, as the players resolve it);
- ``<control>`` (``default_path``, ``set_ccN``, ``set_hdccN``, ``octave_offset``, ``note_offset``),
  ``<global>``, ``<master>``, ``<group>``, ``<region>`` with inheritance;
- conditions: ``trigger`` (attack only), ``seq_position`` (the first), ``lorand`` (the slot holding 0),
  ``locc``/``hicc``/``lohdcc``/``hihdcc`` against the default controller values, keyswitches (the
  default one), ``lobend``/``hibend``;
- level and position: ``volume``, ``amplitude``, ``amplitude_onccN``, ``volume_onccN``/``gain_onccN``,
  ``pan``, ``pan_onccN``;
- pitch: ``key``/``lokey``/``hikey``/``pitch_keycenter`` (numbers or note names), ``pitch_keytrack``,
  ``tune``/``pitch``/``transpose``; ``offset``/``end``; loops; the ``ampeg_*`` envelope.

Everything else (filters, LFOs, curves, crossfades, choke groups) is left out: a rendered instrument
is a faithful snapshot of the default sound, not an emulation of the player.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

MAX_INCLUDE_DEPTH = 16
MAX_REGIONS = 200_000

# Controller values a player starts with when the instrument sets none (SFZ 2 defaults).
DEFAULT_CC = {7: 100.0, 10: 64.0, 11: 127.0}

_NOTE = re.compile(r"^([a-gA-G])([#b]?)(-?\d+)$")
_SEMIS = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}


def note_number(text: str) -> int | None:
    """A MIDI note from ``60``, ``c4``, ``C#4`` or ``eb3`` (``c4`` = 60, as SFZ players read it)."""
    t = text.strip()
    try:
        return int(float(t))
    except ValueError:
        pass
    m = _NOTE.match(t)
    if not m:
        return None
    n = _SEMIS[m.group(1).lower()] + {"#": 1, "b": -1}.get(m.group(2), 0)
    return (int(m.group(3)) + 1) * 12 + n


@dataclass
class Zone:
    """One region as it sounds with the controls at their defaults."""

    sample: str  # path relative to the instrument file's folder, "/" separators
    lokey: int
    hikey: int
    center: int
    lovel: int
    hivel: int
    tune: float = 0.0  # cents
    gain: float = 1.0  # linear
    pan: float = 0.0  # -1 (left) .. 1 (right)
    offset: int = 0  # frames into the recording
    end: int | None = None  # last frame played, inclusive
    loop_mode: str = ""  # "" when the instrument does not say: the recording's own loop applies
    loop_start: int | None = None
    loop_end: int | None = None
    keytrack: float = 100.0
    envelope: dict = field(default_factory=dict)


@dataclass
class Instrument:
    zones: list[Zone]
    skipped: dict[str, int]


# -- text --------------------------------------------------------------------------------------

_DIRECTIVE = re.compile(r'#define\s+(\$\w+)\s+(\S+)|#include\s+"([^"]+)"')
_VAR = re.compile(r"\$\w+")
_HEADER = re.compile(r"<(\w+)>")
_OPCODE = re.compile(r"([A-Za-z0-9_]+)=")


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"(^|\s)//.*$", r"\1", text, flags=re.M)


def expand(name: str, read: Callable[[str], str]) -> str:
    """The instrument's text with every ``#include`` inlined and every ``#define`` substituted."""
    defines: dict[str, str] = {}
    out: list[str] = []

    def sub(s: str) -> str:
        return _VAR.sub(lambda m: defines.get(m.group(0), m.group(0)), s)

    def walk(text: str, depth: int) -> None:
        if depth > MAX_INCLUDE_DEPTH:
            raise ValueError("#include nested too deeply")
        for line in _strip_comments(text.replace("\r\n", "\n").replace("\r", "\n")).split("\n"):
            pos = 0
            for m in _DIRECTIVE.finditer(line):
                out.append(sub(line[pos:m.start()]))
                if m.group(1):
                    defines[m.group(1)] = sub(m.group(2))
                else:
                    walk(read(sub(m.group(3)).replace("\\", "/")), depth + 1)
                    out.append("\n")
                pos = m.end()
            out.append(sub(line[pos:]) + "\n")

    walk(read(name), 0)
    return "".join(out)


def _sections(text: str):
    """(header, {opcode: value}) in file order; values run to the next opcode or header."""
    for line in text.split("\n"):
        pieces = _HEADER.split(line)
        # pieces: [text, header, text, header, text...]
        for i, piece in enumerate(pieces):
            if i % 2 == 1:
                yield piece.lower(), None
                continue
            found = list(_OPCODE.finditer(piece))
            for j, m in enumerate(found):
                stop = found[j + 1].start() if j + 1 < len(found) else len(piece)
                yield None, (m.group(1), piece[m.end():stop].strip())


# -- evaluation ---------------------------------------------------------------------------------


def _num(v: str | None, default: float | None = None) -> float | None:
    if v is None:
        return default
    try:
        return float(v)
    except ValueError:
        return default


def read(name: str, read_text: Callable[[str], str]) -> Instrument:
    """Parse ``name`` (opened with ``read_text``, as are its includes) and evaluate its regions."""
    text = expand(name, read_text)
    control: dict[str, str] = {}
    levels: dict[str, dict[str, str]] = {"global": {}, "master": {}, "group": {}}
    current: dict[str, str] | None = None
    raw: list[tuple[dict, dict]] = []  # (opcodes, control snapshot)
    order = ["global", "master", "group"]
    header = None
    for h, op in _sections(text):
        if h is not None:
            if current is not None and header == "region":
                raw.append((current, dict(control)))
            header = h
            current = None
            if h == "control":
                current = control
            elif h in levels:
                for lower in order[order.index(h):]:
                    levels[lower] = {}
                current = levels[h]
            elif h == "region":
                current = {**levels["global"], **levels["master"], **levels["group"]}
            else:  # <curve>, <effect>, <midi>, <sample>: not part of the sound we render
                current = {}
            continue
        if current is None:
            continue
        k, v = op
        current[k.lower()] = v
        if len(raw) > MAX_REGIONS:
            raise ValueError("too many regions")
    if current is not None and header == "region":
        raw.append((current, dict(control)))

    # Controller defaults: <control> set_ccN / set_hdccN, then what <global> sets.
    cc = dict(DEFAULT_CC)
    for k, v in control.items():
        m = re.fullmatch(r"set_(hd)?cc(\d+)", k)
        if m and _num(v) is not None:
            cc[int(m.group(2))] = _num(v) * (127.0 if m.group(1) else 1.0)

    skipped: dict[str, int] = {}

    def skip(why: str) -> None:
        skipped[why] = skipped.get(why, 0) + 1

    # Keyswitches: the default (sw_default), else the lowest switch the instrument uses.
    switches = sorted({n for r, c in raw for n in [note_number(r.get("sw_last", ""))] if n is not None})
    sw_default = note_number(control.get("sw_default", "") or levels["global"].get("sw_default", "") or "")
    if sw_default is None and switches:
        sw_default = switches[0]

    zones: list[Zone] = []
    for r, ctl in raw:
        z = _zone(r, ctl, cc, sw_default, skip)
        if z is not None:
            zones.append(z)
    return Instrument(zones, skipped)


def _zone(r: dict, ctl: dict, cc: dict, sw_default, skip) -> Zone | None:
    sample = r.get("sample")
    if not sample:
        skip("no sample")
        return None
    if sample.startswith("*"):
        skip("generator")
        return None
    if r.get("trigger", "attack").lower() not in ("attack", "first"):
        skip("release or legato trigger")
        return None
    if (_num(r.get("seq_position"), 1) or 1) > 1:
        skip("round robin")
        return None
    if (_num(r.get("lorand"), 0) or 0) > 0:
        skip("round robin")
        return None
    if any(k in r for k in ("on_locc", "on_hicc", "start_locc", "start_hicc", "sw_previous")) or any(
            k.startswith(("on_locc", "on_hicc", "start_locc", "start_hicc")) for k in r):
        skip("controller trigger")
        return None
    sw = note_number(r.get("sw_last", "")) if "sw_last" in r else None
    if sw is not None and sw != sw_default:
        skip("keyswitch")
        return None
    for k, v in r.items():
        m = re.fullmatch(r"(lo|hi)(hd)?cc(\d+)", k)
        if not m:
            continue
        val = cc.get(int(m.group(3)), 0.0) / (127.0 if m.group(2) else 1.0)
        lim = _num(v)
        if lim is None:
            continue
        if (m.group(1) == "lo" and val < lim) or (m.group(1) == "hi" and val > lim):
            skip("controller range")
            return None
    if not (_num(r.get("lobend"), -8192) <= 0 <= _num(r.get("hibend"), 8192)):
        skip("pitch bend range")
        return None

    shift = int(_num(ctl.get("octave_offset"), 0) * 12 + _num(ctl.get("note_offset"), 0))

    def key(name: str) -> int | None:
        n = note_number(r[name]) if name in r else None
        return None if n is None else n + shift

    lokey, hikey, center = key("lokey"), key("hikey"), key("pitch_keycenter")
    if "key" in r and key("key") is not None:
        k = key("key")
        lokey = k if lokey is None else lokey
        hikey = k if hikey is None else hikey
        center = k if center is None else center
    lokey = 0 if lokey is None else lokey
    hikey = 127 if hikey is None else hikey
    center = 60 if center is None else center
    lovel, hivel = int(_num(r.get("lovel"), 1)), int(_num(r.get("hivel"), 127))
    lokey, hikey = max(lokey, 0), min(hikey, 127)
    lovel, hivel = max(lovel, 1), min(hivel, 127)
    if lokey > hikey or lovel > hivel:
        skip("empty range")
        return None
    end = _num(r.get("end"))
    if end is not None and end <= 0:
        skip("disabled (end)")
        return None

    db = _num(r.get("volume"), 0.0) or 0.0
    amp = (_num(r.get("amplitude"), 100.0) or 0.0) / 100.0
    pan = _num(r.get("pan"), 0.0) or 0.0
    for k, v in r.items():
        m = re.fullmatch(r"(amplitude|volume|gain|pan)_(?:on)?cc(\d+)", k)
        if not m or _num(v) is None:
            continue
        x = cc.get(int(m.group(2)), 0.0) / 127.0
        if (_num(r.get(f"{m.group(1)}_curvecc{m.group(2)}")) or 0) == 1:  # curve 1: bipolar, -1..1
            x = 2.0 * x - 1.0
        if m.group(1) == "amplitude":
            amp *= x * _num(v) / 100.0
        elif m.group(1) == "pan":
            pan += x * _num(v)
        else:
            db += x * _num(v)
    gain = amp * 10 ** (db / 20.0)
    if gain <= 0:
        skip("silent")
        return None

    mode = (r.get("loop_mode") or r.get("loopmode") or "").lower()
    ls, le = _num(r.get("loop_start", r.get("loopstart"))), _num(r.get("loop_end", r.get("loopend")))
    path = (ctl.get("default_path", "") + sample).replace("\\", "/")
    env = {k: _num(r[k]) for k in ("ampeg_attack", "ampeg_hold", "ampeg_decay", "ampeg_sustain", "ampeg_release")
           if k in r and _num(r[k]) is not None}
    return Zone(
        sample=path, lokey=lokey, hikey=hikey, center=center, lovel=lovel, hivel=hivel,
        tune=(_num(r.get("tune"), 0) or 0) + (_num(r.get("pitch"), 0) or 0) + 100 * (_num(r.get("transpose"), 0) or 0),
        gain=gain, pan=max(-1.0, min(1.0, pan / 100.0)), offset=int(_num(r.get("offset"), 0) or 0),
        end=None if end is None else int(end), loop_mode=mode,
        loop_start=None if ls is None else int(ls), loop_end=None if le is None else int(le),
        keytrack=_num(r.get("pitch_keytrack"), 100.0), envelope=env,
    )
